"""TACACS+ with an independent client library, the way a switch would use the server."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from tacacs_plus.client import TACACSClient
from tacacs_plus.flags import (
    TAC_PLUS_ACCT_FLAG_STOP,
    TAC_PLUS_AUTHEN_TYPE_ASCII,
    TAC_PLUS_AUTHEN_TYPE_PAP,
)

from app.core import totp
from app.core.rbac import Role
from app.models.audit import AuditLog
from app.models.device import Device, DeviceGroup
from app.models.user import User
from app.repositories.uow import UnitOfWork
from app.services.tacacs_service import TacacsServer, may_run
from tests.conftest import TEST_PASSWORD

KEY = "shared-key-for-tests"


@pytest.fixture
async def server(app: Any, settings: Any) -> AsyncIterator[TacacsServer]:
    settings.tacacs_secret = SecretStr(KEY)
    services = app.state.services
    made = TacacsServer(settings, app.state.db, services.auth, services.audit)
    await made.start("127.0.0.1", 0)
    yield made
    await made.stop()


@pytest.fixture
async def switch(app: Any) -> Device:
    async with UnitOfWork(app.state.db) as uow:
        group = DeviceGroup(name="floor-1")
        uow.session.add(group)
        await uow.session.flush()
        row = Device(
            hostname="SW-1",
            mgmt_ip="127.0.0.1",
            family="S",
            platform="cisco_ios",
            protocol="ssh",
            port=22,
            group_id=group.id,
        )
        uow.session.add(row)
        await uow.commit()
        return row


class Switch:
    def __init__(self, server: TacacsServer, key: str = KEY) -> None:
        self._client = TACACSClient("127.0.0.1", server.port, key, timeout=10)

    async def login(self, user: str, password: str, kind: int = TAC_PLUS_AUTHEN_TYPE_ASCII) -> bool:
        reply = await asyncio.to_thread(
            self._client.authenticate, user, password, authen_type=kind, rem_addr="192.0.2.9"
        )
        return bool(reply.valid)

    async def allowed(self, user: str, *args: bytes) -> tuple[bool, list[bytes]]:
        reply = await asyncio.to_thread(self._client.authorize, user, arguments=list(args))
        return bool(reply.valid), list(reply.arguments)

    async def typed(self, user: str, *args: bytes) -> bool:
        reply = await asyncio.to_thread(
            self._client.account, user, TAC_PLUS_ACCT_FLAG_STOP, arguments=list(args)
        )
        return bool(reply.valid)


SHELL = (b"service=shell", b"cmd=")


def _command(first: str, *rest: str) -> tuple[bytes, ...]:
    args = [f"cmd-arg={r}".encode() for r in (*rest, "<cr>")]
    return (b"service=shell", f"cmd={first}".encode(), *args)


async def test_administrator(server: Any, switch: Device, user_factory: Any, app: Any) -> None:
    name = (await user_factory(Role.NETWORK_ADMIN)).username
    cli = Switch(server)
    assert await cli.login(name, TEST_PASSWORD)
    assert await cli.login(name, TEST_PASSWORD, TAC_PLUS_AUTHEN_TYPE_PAP)
    assert not await cli.login(name, "wrong")
    assert await cli.allowed(name, *SHELL) == (True, [b"priv-lvl=15"])
    assert (await cli.allowed(name, *_command("configure", "terminal")))[0]
    assert await cli.typed(name, *_command("username", "bob", "secret", "hunter2222"))
    async with UnitOfWork(app.state.db) as uow:
        rows = list(
            await uow.session.scalars(
                select(AuditLog)
                .where(AuditLog.operation.like("tacacs.%"))
                .order_by(AuditLog.timestamp)
            )
        )
    assert [(r.operation, r.success) for r in rows] == [
        ("tacacs.login", True),
        ("tacacs.login", True),
        ("tacacs.login", False),
        ("tacacs.command", True),
    ]
    assert rows[0].source_ip == "192.0.2.9"
    assert {r.device_id for r in rows} == {switch.id}
    assert "username bob" in (rows[3].result_summary or "")
    assert "hunter2222" not in str([r.result_summary for r in rows])


async def test_reader_may_only_look(server: Any, switch: Device, user_factory: Any) -> None:
    name = (await user_factory(Role.OPERATOR)).username
    cli = Switch(server)
    assert await cli.allowed(name, *SHELL) == (True, [b"priv-lvl=1"])
    assert (await cli.allowed(name, *_command("show", "interfaces", "status")))[0]
    assert not (await cli.allowed(name, *_command("configure", "terminal")))[0]
    assert not (await cli.allowed("nobody", *SHELL))[0]


@pytest.mark.parametrize(
    ("command", "allowed"),
    [
        ("show vlan brief", True),
        ("display interface brief", True),
        ("show interfaces | include up", True),
        ("ping 192.0.2.1", True),
        ("show running-config", False),
        ("display current-configuration", False),
        ("show configuration", False),
        ("show interfaces | redirect tftp://192.0.2.1/x", False),
        ("show version ; reload", False),
        ("showdown", False),
        ("enable", False),
        ("reload", False),
        ("", False),
    ],
)
def test_read_only_commands(command: str, allowed: bool) -> None:
    assert may_run(Role.OPERATOR, command) is allowed
    assert may_run(Role.ADMIN, command) is True


async def test_scope_disabled_and_second_step(
    server: Any, switch: Device, user_factory: Any, app: Any
) -> None:
    user = await user_factory(Role.ADMIN)
    cli = Switch(server)
    secret = totp.new_secret()

    async def change(**values: Any) -> None:
        async with UnitOfWork(app.state.db) as uow:
            row = await uow.session.get(User, user.id)
            assert row is not None
            for key, value in values.items():
                setattr(row, key, value)
            await uow.commit()

    await change(group_scope=["00000000-0000-0000-0000-000000000001"])
    assert not await cli.login(user.username, TEST_PASSWORD)
    assert not (await cli.allowed(user.username, *SHELL))[0]
    vault = app.state.services.vault
    await change(group_scope=[], totp_secret=vault.encrypt(secret.encode(), f"totp:{user.id}"))
    assert not await cli.login(user.username, TEST_PASSWORD)
    code = totp.code_at(secret, int(time.time() // 30))
    assert await cli.login(user.username, TEST_PASSWORD + code)
    assert not await cli.login(user.username, TEST_PASSWORD + code)  # used
    await change(totp_secret=None, is_active=False)
    assert not await cli.login(user.username, TEST_PASSWORD)
    assert not (await cli.allowed(user.username, *SHELL))[0]


async def test_wrong_key_and_unknown_switch(
    server: Any, app: Any, user_factory: Any, switch: Device
) -> None:
    name = (await user_factory(Role.ADMIN)).username
    with pytest.raises(Exception):  # noqa: B017, PT011 - the library has no type of its own
        await Switch(server, "another-key").login(name, TEST_PASSWORD)
    async with UnitOfWork(app.state.db) as uow:
        row = await uow.session.get(Device, switch.id)
        assert row is not None
        row.mgmt_ip = "192.0.2.77"
        await uow.commit()
    with pytest.raises(Exception):  # noqa: B017, PT011
        await Switch(server).login(name, TEST_PASSWORD)
