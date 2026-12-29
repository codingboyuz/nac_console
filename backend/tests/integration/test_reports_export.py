"""Reports, and copies of backups on a real (local) SFTP server."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import asyncssh
import pytest
from pydantic import SecretStr

from app.core.rbac import Role
from app.models.backup import Backup, BackupTrigger
from app.models.device import Device, DeviceGroup
from app.models.monitoring import Alert
from app.models.network_state import Interface
from app.repositories.uow import UnitOfWork
from app.services.backup_service import backup_aad
from app.services.report_service import covered

API = "/api/v1"
NOW = datetime.now(UTC)


def test_overlapping_outages_count_once() -> None:
    def at(minute: int) -> datetime:
        return NOW + timedelta(minutes=minute)

    spans = [(at(0), at(10)), (at(5), at(8)), (at(9), at(20)), (at(30), at(31))]
    assert covered(spans) == 21 * 60
    assert covered([]) == 0


@pytest.fixture
async def lab(app: Any) -> dict[str, Any]:
    services = app.state.services
    backup_id = uuid.uuid4()
    async with UnitOfWork(app.state.db) as uow:
        group = DeviceGroup(name="floor-1")
        uow.session.add(group)
        await uow.session.flush()
        made = [
            Device(
                hostname=name,
                mgmt_ip=ip,
                family="S",
                platform="huawei_vrp",
                protocol="ssh",
                port=22,
                group_id=group.id if name == "SW-1" else None,
                created_at=NOW - timedelta(days=60),
            )
            for name, ip in (("SW-1", "192.0.2.1"), ("../SW 2", "192.0.2.2"))
        ]
        uow.session.add_all(made)
        await uow.session.flush()
        uow.session.add_all(
            Interface(device_id=made[0].id, name=n, admin_up=admin, oper_up=up)
            for n, admin, up in (
                ("GigabitEthernet0/0/1", True, True),
                ("GigabitEthernet0/0/2", True, False),
                ("GigabitEthernet0/0/3", False, False),
                ("Vlanif10", True, True),
            )
        )
        uow.session.add(
            Alert(
                alert_type="device_offline",
                dedupe_key="x",
                device_id=made[0].id,
                state="RESOLVED",
                severity="critical",
                message="down",
                first_seen=NOW - timedelta(hours=3),
                resolved_at=NOW - timedelta(hours=1),
            )
        )
        uow.session.add(
            Backup(
                id=backup_id,
                device_id=made[1].id,
                trigger=BackupTrigger.MANUAL,
                content="password ***",
                content_ciphertext=services.vault.encrypt(b"password real", backup_aad(backup_id)),
                sha256="0" * 64,
            )
        )
        await uow.commit()
        return {"group": group.id, "devices": [d.id for d in made]}


async def test_reports(client: Any, lab: dict[str, Any], auth_headers: Any) -> None:
    admin = await auth_headers(Role.ADMIN)

    async def rows(kind: str, headers: Any = admin, **params: str) -> list[list[Any]]:
        resp = await client.get(f"{API}/reports/{kind}", headers=headers, params=params)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert all(len(r) == len(body["columns"]) for r in body["rows"])
        found: list[list[Any]] = body["rows"]
        return found

    assert ["SW-1", 3, 1, 1, 1, 33] in await rows("ports")
    day = (NOW - timedelta(days=1)).isoformat()
    first = (await rows("outages", start=day, end=NOW.isoformat()))[0]
    assert (first[0], first[1], first[2]) == ("SW-1", 1, 120)
    assert first[3] == pytest.approx(91.67, abs=0.05)
    assert {r[0]: r[3] for r in await rows("backups")} == {"SW-1": 0, "../SW 2": 1}
    for kind in ("inventory", "endpoints", "changes"):
        await rows(kind)

    reader = await auth_headers(Role.READ_ONLY)
    await rows("inventory", reader)
    for kind, status in (("changes", 403), ("nothing", 404)):
        assert (await client.get(f"{API}/reports/{kind}", headers=reader)).status_code == status
    wrong = {"start": NOW.isoformat(), "end": day}
    resp = await client.get(f"{API}/reports/ports", headers=admin, params=wrong)
    assert resp.status_code == 422


async def test_reports_stay_inside_the_scope(
    app: Any, client: Any, lab: dict[str, Any], user_factory: Any, login: Any
) -> None:
    user = await user_factory(Role.AUDITOR)
    async with UnitOfWork(app.state.db) as uow:
        row = await uow.session.get(type(user), user.id)
        assert row is not None
        row.group_scope = [str(lab["group"])]
        await uow.commit()
    headers = {"Authorization": f"Bearer {(await login(user.username))['access_token']}"}
    for kind in ("inventory", "ports", "outages", "backups"):
        body = (await client.get(f"{API}/reports/{kind}", headers=headers)).json()
        assert [r[0] for r in body["rows"]] == ["SW-1"], kind


class _Server(asyncssh.SSHServer):
    def begin_auth(self, username: str) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return (username, password) == ("nac", "sftp-pass")


@pytest.fixture
async def target(tmp_path: Path) -> AsyncIterator[tuple[Path, int, str]]:
    key = asyncssh.generate_private_key("ssh-ed25519")
    root = tmp_path / "remote"
    root.mkdir()

    def sftp(channel: Any) -> asyncssh.SFTPServer:
        return asyncssh.SFTPServer(channel, chroot=str(root))

    server = await asyncssh.create_server(
        _Server, "127.0.0.1", 0, server_host_keys=[key], sftp_factory=sftp
    )
    yield root, server.sockets[0].getsockname()[1], key.get_fingerprint()
    server.close()


async def test_backups_are_copied_once(
    client: Any, settings: Any, lab: dict[str, Any], target: Any, auth_headers: Any
) -> None:
    root, port, key = target
    admin = await auth_headers(Role.ADMIN)
    off = (await client.get(f"{API}/backups/storage", headers=admin)).json()
    assert off["enabled"] is False
    settings.backup_sftp_host = "127.0.0.1"
    settings.backup_sftp_port = port
    settings.backup_sftp_username = "nac"
    settings.backup_sftp_password = SecretStr("sftp-pass")

    async def run() -> dict[str, Any]:
        resp = await client.post(f"{API}/backups/storage/copy", headers=admin)
        assert resp.status_code == 200, resp.text
        assert "sftp-pass" not in resp.text
        body: dict[str, Any] = resp.json()
        return body

    # An unknown server gets neither the password nor a file, but its key is shown.
    refused = await run()
    assert (refused["ok"], refused["waiting"]) == (False, 1)
    assert key in refused["error"]
    settings.backup_sftp_fingerprint = key
    settings.backup_sftp_password = SecretStr("old")
    assert "refused" in (await run())["error"]

    settings.backup_sftp_password = SecretStr("sftp-pass")
    copied = await run()
    assert (copied["ok"], copied["waiting"], copied["error"]) == (True, 0, None)
    (file,) = [p for p in root.rglob("*") if p.is_file()]
    assert file.read_text() == "password ***"
    # The name of the switch cannot leave the folder.
    assert file.relative_to(root).parts[:2] == (
        "nac-backups",
        f"SW_2-{str(lab['devices'][1])[:8]}",
    )
    file.unlink()
    await run()
    assert not [p for p in root.rglob("*") if p.is_file()]  # copied once, not again


async def test_full_copies_hold_the_passwords(
    app: Any, settings: Any, lab: dict[str, Any], target: Any
) -> None:
    root, port, key = target
    settings.backup_sftp_host, settings.backup_sftp_port = "127.0.0.1", port
    settings.backup_sftp_username, settings.backup_sftp_fingerprint = "nac", key
    settings.backup_sftp_password = SecretStr("sftp-pass")
    settings.backup_export_secrets = True
    state = await app.state.services.backup_export.run()
    assert (state.ok, state.copied) == (True, 1)
    (file,) = [p for p in root.rglob("*") if p.is_file()]
    assert file.read_text() == "password real"


async def test_target_away_is_an_error_not_a_crash(
    app: Any, settings: Any, lab: dict[str, Any]
) -> None:
    settings.backup_sftp_host, settings.backup_sftp_port = "127.0.0.1", 1
    state = await app.state.services.backup_export.run()
    assert (state.ok, state.copied) == (False, 0)
