"""Devices appear, are added to NAC and get their VLAN, against an emulated Cisco switch (SSH)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.rbac import Role
from app.domain.devices import DeviceStatus
from app.models.device import Device
from app.models.nac import NacCandidate
from app.models.network_state import Interface, MacEntry
from app.repositories.uow import UnitOfWork
from app.schemas.auth import UserCreate
from tests.conftest import TEST_PASSWORD
from tests.e2e.mock_huawei import MockHuaweiSSH
from tests.e2e.nac_lab import PluggableSwitch

pytestmark = pytest.mark.e2e
PC1 = "50:00:00:0a:3a:7f"
PC2 = "50:00:00:0b:10:02"
PC3 = "50:00:00:0c:77:03"
API = "/api/v1"


@pytest.fixture
def lab() -> Iterator[tuple[MockHuaweiSSH, PluggableSwitch]]:
    switch = PluggableSwitch()
    with MockHuaweiSSH(switch.emulator) as server:
        yield server, switch


class Console:
    """The switch registered in the program, and shortcuts for what an operator does."""

    def __init__(self, app: Any, client: AsyncClient, headers: dict[str, str]) -> None:
        self.app, self.client, self.headers = app, client, headers
        self.services = app.state.services
        self.device_id = ""

    async def register(self, server: MockHuaweiSSH, switch: PluggableSwitch) -> None:
        from pydantic import SecretStr

        await self.services.users.create(
            UserCreate(
                username="svc-scheduler",
                password=SecretStr(TEST_PASSWORD),
                role=Role.NETWORK_ADMIN,
            ),
            service_account=True,
        )
        cred = await self.client.post(
            f"{API}/credentials",
            json={
                "name": "lab",
                "kind": "cli",
                "username": server.username,
                "password": server.password,
                "super_password": switch.state.enable_secret,
            },
            headers=self.headers,
        )
        dev = await self.client.post(
            f"{API}/devices",
            json={
                "hostname": "SW-EDGE",
                "mgmt_ip": "127.0.0.1",
                "port": server.port,
                "platform": "cisco_ios",
                "credential_id": cred.json()["id"],
                "requires_super": True,
                "timeout": 10,
            },
            headers=self.headers,
        )
        assert dev.status_code == 201, dev.text
        self.device_id = dev.json()["id"]

    async def sync(self) -> None:
        self.services.nac_sync._addresses_at.clear()
        assert await self.services.nac_sync.sync(uuid.UUID(self.device_id))

    async def enable(self, **settings: Any) -> None:
        resp = await self.client.put(
            f"{API}/nac/switches/{self.device_id}",
            json={"enabled": True, "identify": False, **settings},
            headers=self.headers,
        )
        assert resp.status_code == 204, resp.text

    async def add(self, *macs: str, vlan: int = 10, **extra: Any) -> dict[str, Any]:
        resp = await self.client.post(
            f"{API}/nac/devices",
            json={"macs": list(macs), "vlan": vlan, **extra},
            headers=self.headers,
        )
        assert resp.status_code == 200, resp.text
        body: dict[str, Any] = resp.json()
        return body

    async def get(self, path: str) -> Any:
        resp = await self.client.get(f"{API}{path}", headers=self.headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    async def waiting(self, q: str = "") -> set[str]:
        return {c["mac"] for c in (await self.get(f"/nac/candidates?q={q}"))["items"]}

    async def member(self, mac: str) -> dict[str, Any]:
        rows = (await self.get(f"/nac/devices?q={mac}"))["items"]
        assert len(rows) == 1, rows
        row: dict[str, Any] = rows[0]
        return row


@pytest.fixture
async def console(app: Any, client: AsyncClient, auth_headers: Any, lab: Any) -> Console:
    server, switch = lab
    made = Console(app, client, await auth_headers(Role.NETWORK_ADMIN))
    await made.register(server, switch)
    return made


async def test_device_is_listed_until_it_is_added_or_unplugged(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.arp = {"192.0.2.77": PC1}
    switch.plug(0, PC1)
    switch.plug(1, PC2)
    await console.sync()
    assert await console.waiting() == {PC1, PC2}  # nothing behind the trunk
    assert await console.waiting("3a7f") == {PC1}
    assert await console.waiting("5000*") == {PC1, PC2}
    assert await console.waiting("*1002") == {PC2}
    assert await console.waiting("192.0.2.77") == {PC1}
    row = (await console.get("/nac/candidates?q=3a7f"))["items"][0]
    assert (row["interface"], row["vlan"], row["ip"]) == ("GigabitEthernet0/0", 1, "192.0.2.77")

    switch.unplug(1)
    await console.sync()
    assert await console.waiting() == {PC1}

    await console.add(PC1, vlan=10, description="Buxgalteriya")
    assert await console.waiting() == set()
    member = await console.member(PC1)
    assert (member["assigned_vlan"], member["connected"], member["ip"]) == (10, True, "192.0.2.77")
    await console.sync()
    assert await console.waiting() == set()  # does not come back
    assert switch.vlan(0) == 1  # NAC is off on this switch: nothing is configured


async def test_silent_device_stays_listed_while_its_link_is_up(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    await console.sync()
    switch.silent.add(PC1)  # aged out of the MAC table
    await console.sync()
    assert await console.waiting() == {PC1}
    switch.plug(0, PC1, PC2)  # another device took its place
    await console.sync()
    assert await console.waiting() == {PC2}


async def test_added_device_gets_its_vlan_on_whichever_port(console: Console, lab: Any) -> None:
    _, switch = lab
    await console.enable()
    switch.plug(0, PC1)
    await console.sync()
    assert switch.vlan(0) == 1  # unknown devices are left alone without an isolation VLAN
    await console.add(PC1, vlan=30)
    switch.state.received.clear()
    await console.sync()
    assert switch.vlan(0) == 30
    assert 30 in switch.state.vlans  # it did not exist yet
    sent = switch.state.received
    # The link goes down and up again, so that the PC asks for a new address.
    assert sent.index("switchport access vlan 30") < sent.index("shutdown")
    assert sent.index("shutdown") < sent.index("no shutdown")
    member = await console.member(PC1)
    assert (member["enforce_state"], member["vlan"]) == ("ok", 30)
    assert switch.state.saved == 0

    switch.state.received.clear()
    await console.sync()
    assert "configure terminal" not in switch.state.received  # once is enough

    switch.unplug(0)
    switch.plug(4, PC1)
    await console.sync()
    assert switch.vlan(4) == 30
    assert (await console.member(PC1))["interface"] == "GigabitEthernet0/4"
    audit = await console.get("/logs/audit?operation=change:nac.port_vlan")
    assert audit["total"] == 2
    assert audit["items"][0]["username"] == "svc-scheduler"


async def test_unknown_devices_are_isolated_only_when_they_arrive_later(
    console: Console, lab: Any, app: Any
) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    await console.sync()
    await console.enable(isolation_vlan=999)
    switch.plug(1, PC2)
    await console.sync()
    assert (switch.vlan(0), switch.vlan(1)) == (1, 999)
    states = {c["mac"]: c["enforce_state"] for c in (await console.get("/nac/candidates"))["items"]}
    assert states == {PC1: "was_connected_before", PC2: "ok"}
    # Added: out of isolation. Blocked: into it.
    await console.add(PC1, PC2, vlan=10)
    await console.sync()
    assert (switch.vlan(0), switch.vlan(1)) == (10, 10)
    resp = await console.client.post(f"{API}/nac/endpoints/{PC2}/block", headers=console.headers)
    assert resp.status_code == 200
    await console.sync()
    assert (switch.vlan(0), switch.vlan(1)) == (10, 999)
    assert await console.waiting() == set()  # a blocked device is no newcomer
    assert (await console.add(PC2, vlan=10))["blocked"] == [PC2]


async def test_ports_nac_must_not_touch(console: Console, lab: Any, app: Any) -> None:
    _, switch = lab
    server_mac = "50:00:00:0d:00:05"
    switch.arp = {"10.0.0.5": server_mac}  # CONTROLLER_IPS of the test settings
    switch.plug(0, PC1)
    switch.plug(1, PC1[:-2] + "aa", PC2)  # a hub with two devices
    switch.plug(2, PC3)
    switch.plug(3, server_mac)
    switch.state.interfaces[switch.names[4]] = ["authentication port-control auto", "mab"]
    switch.plug(4, "50:00:00:0e:00:06")
    await console.sync()
    await console.enable(excluded_ports=[switch.names[2]])
    await console.add(PC1, vlan=10)
    await console.add(PC2, PC3, server_mac, "50:00:00:0e:00:06", vlan=30)
    await console.sync()
    assert [switch.vlan(n) for n in range(5)] == [10, 1, 1, 1, 1]
    states = {m["mac"]: m["enforce_state"] for m in (await console.get("/nac/devices"))["items"]}
    assert states == {
        PC1: "ok",
        PC2: "several_devices",
        PC3: "excluded_port",
        server_mac: "controller_port",
        "50:00:00:0e:00:06": "radius_port",
    }


async def test_failed_move_is_reported_and_not_repeated_at_once(
    console: Console, lab: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.exceptions import DeviceError

    _, switch = lab
    await console.enable()
    switch.plug(0, PC1)
    await console.sync()
    await console.add(PC1, vlan=10)
    calls = 0

    async def broken(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        raise DeviceError("the switch said no")

    changes = console.services.nac_enforcer._changes
    with monkeypatch.context() as patch:
        patch.setattr(changes, "apply", broken)
        await console.sync()
        await console.sync()
    assert calls == 1
    member = await console.member(PC1)
    assert member["enforce_state"] == "error"
    assert "the switch said no" in member["enforce_message"]
    resp = await console.client.post(
        f"{API}/nac/switches/{console.device_id}/sync", headers=console.headers
    )
    assert resp.status_code == 202
    await console.sync()  # "check now" does not wait
    assert switch.vlan(0) == 10
    assert (await console.member(PC1))["enforce_state"] == "ok"


async def test_flapping_device_does_not_keep_the_switch_busy(console: Console, lab: Any) -> None:
    _, switch = lab
    await console.enable(bounce_port=False)
    switch.plug(0, PC1)
    await console.sync()
    for n in range(7):
        await console.add(PC1, vlan=10 + n % 2)
        await console.sync()
    assert (await console.member(PC1))["enforce_state"] == "too_many_moves"


async def test_automatic_rule_and_removal(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    await console.sync()
    resp = await console.client.post(
        f"{API}/nac/rules",
        json={"name": "Lab PC", "mac_pattern": "5000*", "vlan": 10, "endpoint_group": "lab"},
        headers=console.headers,
    )
    assert resp.status_code == 201, resp.text
    assert await console.waiting() == set()  # the one that waited is covered too
    switch.plug(1, PC2)
    switch.plug(2, "52:00:00:00:00:09")
    await console.sync()
    assert await console.waiting() == {"52:00:00:00:00:09"}
    assert (await console.member(PC2))["endpoint_group"] == "lab"
    rule = (await console.get("/nac/rules"))[0]
    await console.client.delete(f"{API}/nac/rules/{rule['id']}", headers=console.headers)
    gone = await console.client.delete(f"{API}/nac/devices/{PC2}", headers=console.headers)
    assert gone.status_code == 204
    assert await console.waiting("1002") == {PC2}  # still plugged in: a new device again
    for bad in ({"mac_pattern": "*"}, {}, {"mac_pattern": "xyz"}, {"mac_pattern": "5"}):
        resp = await console.client.post(
            f"{API}/nac/rules", json={"name": "all", "vlan": 10, **bad}, headers=console.headers
        )
        assert resp.status_code == 422, bad


async def test_port_down_event_removes_the_device_at_once(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    await console.sync()
    async with UnitOfWork(console.services.db) as uow:
        from sqlalchemy import update

        await uow.session.execute(
            update(Interface).where(Interface.name == switch.names[0]).values(oper_up=False)
        )
        await uow.commit()
    await console.services.events.emit(
        "interfaces_changed", device_id=console.device_id, interfaces=[switch.names[0]]
    )
    assert await console.waiting() == set()


async def test_switch_ports_view_and_groups(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    switch.plug(2, PC2)
    await console.services.nac_devices.remember(PC2, vendor_class="MSFT 5.0", hostname="PC-02")
    await console.sync()
    await console.add(PC1, vlan=10)
    resp = await console.client.post(
        f"{API}/switch-groups",
        json={"name": "1-qavat", "device_ids": [console.device_id]},
        headers=console.headers,
    )
    assert resp.status_code == 201, resp.text
    group = resp.json()
    rows = await console.get(f"/switch-ports?group_id={group['id']}")
    ports = {p["name"]: p for p in rows[0]["ports"]}
    known, windows = ports[switch.names[0]], ports[switch.names[2]]
    assert known["devices"][0]["in_nac"] is True
    assert (known["oper_up"], known["vlan"]) == (True, 1)
    assert windows["devices"][0]["os"] == "Windows"
    assert windows["devices"][0]["hostname"] == "PC-02"
    assert windows["devices"][0]["in_nac"] is False
    assert ports[switch.names[5]]["devices"] == []
    assert ports["GigabitEthernet1/3"]["link_type"] == "trunk"
    assert ports["GigabitEthernet1/3"]["mac_count"] == 1
    again = await console.client.post(
        f"{API}/switch-groups", json={"name": "1-qavat"}, headers=console.headers
    )
    assert again.status_code == 409
    resp = await console.client.put(
        f"{API}/switch-groups/{group['id']}",
        json={"name": "2-qavat", "device_ids": []},
        headers=console.headers,
    )
    assert resp.json()["device_ids"] == []
    assert await console.get(f"/switch-ports?group_id={group['id']}") == []
    resp = await console.client.delete(
        f"{API}/switch-groups/{group['id']}", headers=console.headers
    )
    assert resp.status_code == 204


async def test_device_is_placed_on_the_closest_switch(app: Any) -> None:
    """Both switches see the PC: the one it hangs on directly, and the one behind the link."""
    service, db = app.state.services.nac_devices, app.state.services.db
    async with UnitOfWork(db) as uow:
        near, far = (
            Device(hostname=n, mgmt_ip=ip, protocol="ssh", port=22, status=DeviceStatus.ONLINE)
            for n, ip in (("NEAR", "192.0.2.1"), ("FAR", "192.0.2.2"))
        )
        uow.session.add_all([near, far])
        await uow.session.flush()
        link_near, link_far = "52:54:00:00:00:01", "52:54:00:00:00:02"
        for device, mac in ((near, link_near), (far, link_far)):
            for port in ("GigabitEthernet0/1", "GigabitEthernet0/2"):
                uow.session.add(
                    Interface(
                        device_id=device.id,
                        name=port,
                        admin_up=True,
                        oper_up=True,
                        mac=mac if port.endswith("2") else None,
                        is_uplink=False,
                    )
                )
        for device, mac, port in (
            (near, PC1, "GigabitEthernet0/1"),
            (near, link_far, "GigabitEthernet0/2"),
            (far, PC1, "GigabitEthernet0/2"),
            (far, link_near, "GigabitEthernet0/2"),
        ):
            uow.session.add(
                MacEntry(device_id=device.id, mac=mac, vlan=1, interface=port, entry_type="dynamic")
            )
        await uow.commit()
    for device in (far, near, far):
        await service.observe(device)
    async with UnitOfWork(db) as uow:
        from sqlalchemy import select

        rows = list(await uow.session.scalars(select(NacCandidate)))
    assert [(r.mac, r.device_id, r.interface) for r in rows] == [
        (PC1, near.id, "GigabitEthernet0/1")
    ]


async def test_neighbours_make_a_map(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.cdp = (
        "-------------------------\nDevice ID: R1\nEntry address(es):\n  IP address: 192.0.2.1\n"
        "Platform: Cisco 7206VXR,  Capabilities: Router\n"
        "Interface: GigabitEthernet1/3,  Port ID (outgoing port): FastEthernet0/0\n"
    )
    switch.plug(0, PC1)
    await console.sync()
    found = await console.get("/topology")
    nodes = {n["name"]: n for n in found["nodes"]}
    assert (nodes["SW-EDGE"]["managed"], nodes["SW-EDGE"]["endpoints"]) == (True, 1)
    assert (nodes["R1"]["managed"], nodes["R1"]["model"]) == (False, "Cisco 7206VXR")
    (link,) = found["links"]
    assert (link["a_port"], link["b_port"], link["up"]) == (
        "GigabitEthernet1/3",
        "FastEthernet0/0",
        True,
    )
    switch.cdp = ""
    resp = await console.client.post(f"{API}/topology/refresh", headers=console.headers)
    assert resp.status_code == 202
    await console.sync()
    assert (await console.get("/topology"))["links"] == []


async def test_loop_reads_due_and_kicked_switches(console: Console, lab: Any) -> None:
    import asyncio

    _, switch = lab
    sync = console.services.nac_sync

    async def settle() -> None:
        await asyncio.gather(*list(sync._running.values()))

    switch.plug(0, PC1)
    await console.services.nac_devices.kick([uuid.UUID(console.device_id)])
    await sync.round()
    await settle()
    assert await console.waiting() == {PC1}
    switch.plug(1, PC2)
    await sync.round()  # not due yet
    await settle()
    assert await console.waiting() == {PC1}
    await console.enable()  # asks for a reading by itself
    await sync.round()
    await settle()
    assert await console.waiting() == {PC1, PC2}
    row = next(iter(await console.get("/nac/switches")))
    assert (row["enabled"], row["candidates"], row["last_error"]) == (True, 2, None)
    assert row["last_sync"] is not None


async def test_radius_answers_with_the_same_vlan(console: Console, app: Any) -> None:
    from app.domain.identity import RequestContext
    from app.services.nac_service import RadiusRequest

    await console.add(PC1, vlan=30)
    request = RadiusRequest(PC1, PC1, "127.0.0.1", "GigabitEthernet0/0", "mab")
    decision = await console.services.nac.authorize(request, RequestContext.system())
    assert (decision.result, decision.vlan) == ("accept", 30)
    assert decision.reply["Tunnel-Private-Group-Id"] == "30"


async def test_permissions_and_input(console: Console, auth_headers: Any) -> None:
    reader = await auth_headers(Role.READ_ONLY)
    operator = await auth_headers(Role.OPERATOR)
    url = f"{API}/nac/devices"
    body = {"macs": [PC1], "vlan": 10}
    assert (await console.client.post(url, json=body, headers=reader)).status_code == 403
    assert (await console.client.get(url, headers=reader)).status_code == 200
    assert (await console.client.post(url, json=body, headers=operator)).status_code == 200
    settings = {"enabled": True}
    path = f"{API}/nac/switches/{console.device_id}"
    assert (await console.client.put(path, json=settings, headers=operator)).status_code == 403
    for bad in (
        {"macs": ["nope"], "vlan": 10},
        {"macs": ["ff:ff:ff:ff:ff:ff"], "vlan": 10},
        {"macs": [PC1], "vlan": 0},
        {"macs": [], "vlan": 10},
    ):
        resp = await console.client.post(url, json=bad, headers=console.headers)
        assert resp.status_code == 422, bad
    search = await console.client.get(f"{API}/nac/candidates?q=*zz*", headers=console.headers)
    assert search.status_code == 422


async def test_old_quiet_device_is_forgotten(console: Console, lab: Any) -> None:
    _, switch = lab
    switch.plug(0, PC1)
    await console.sync()
    async with UnitOfWork(console.services.db) as uow:
        from sqlalchemy import select

        row = await uow.session.scalar(select(NacCandidate))
        assert row is not None
        row.last_seen -= timedelta(hours=25)
        await uow.commit()
    switch.silent.add(PC1)
    await console.sync()
    assert await console.waiting() == set()
