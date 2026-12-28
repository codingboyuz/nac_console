"""Reachability watch, SNMP trap listener, live WebSocket."""

from __future__ import annotations

import asyncio
import socket
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from httpx_ws import aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from sqlalchemy import select

from app.core.events import ALERTS_CHANNEL
from app.core.rbac import Role
from app.domain.devices import DeviceStatus
from app.models.device import Device
from app.models.network_state import Interface
from app.network import reachability
from app.network.reachability import PortState
from app.repositories.uow import UnitOfWork
from app.services import watch_service
from app.services.watch_service import WatchService
from tests.conftest import make_settings
from tests.e2e.snmp_simulator import SnmpSimulator, huawei_switch_mib

HOST = "192.0.2.1"


class Net:
    """What the switch answers right now."""

    def __init__(self) -> None:
        self.alive = True
        self.port = PortState.OPEN
        self.pings = 0
        self.connects = 0

    async def answers(self, host: str, port: int, wait: float) -> bool:
        self.pings += 1
        return self.alive

    async def tcp_state(self, host: str, port: int, wait: float) -> PortState:
        self.connects += 1
        return self.port


@pytest.fixture
def net() -> Net:
    return Net()


@pytest.fixture
def watch(app: Any, net: Net, settings: Any) -> WatchService:
    s = app.state.services
    return WatchService(
        settings,
        s.db,
        s.redis,
        s.connector,
        s.monitoring,
        answers=net.answers,
        tcp_state=net.tcp_state,
    )


async def _add(app: Any, status: DeviceStatus = DeviceStatus.ONLINE, **extra: Any) -> uuid.UUID:
    values = {"hostname": "SW-01", "mgmt_ip": HOST, "protocol": "ssh", "port": 22, **extra}
    async with UnitOfWork(app.state.services.db) as uow:
        row = Device(status=status, **values)
        uow.session.add(row)
        await uow.commit()
        return row.id


async def _until(ready: Callable[[], bool]) -> None:
    while not ready():  # noqa: ASYNC110 - polls state owned by the service
        await asyncio.sleep(0.01)


async def _status(app: Any, device_id: uuid.UUID) -> DeviceStatus:
    async with UnitOfWork(app.state.services.db) as uow:
        row = await uow.session.get(Device, device_id)
        assert row is not None
        return row.status


async def _firing(client: AsyncClient, headers: dict[str, str]) -> list[str]:
    page = (await client.get("/api/v1/alerts?state=FIRING", headers=headers)).json()
    return [a["alert_type"] for a in page["items"]]


async def test_outage_needs_three_silent_rounds_and_recovery_an_open_port(
    app: Any, client: AsyncClient, auth_headers: Any, watch: WatchService, net: Net
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    dev = await _add(app)
    net.alive = False
    await watch.check_all()
    await watch.check_all()
    net.alive = True  # a short glitch starts the count again
    await watch.check_all()
    net.alive = False
    await watch.check_all()
    await watch.check_all()
    assert await _status(app, dev) is DeviceStatus.ONLINE
    assert await _firing(client, headers) == []

    await watch.check_all()
    assert await _status(app, dev) is DeviceStatus.UNREACHABLE
    assert await _firing(client, headers) == ["device_offline"]

    net.alive, net.port = True, PortState.REFUSED  # booting: answers, but SSH is not up yet
    await watch.check_all()
    assert await _status(app, dev) is DeviceStatus.UNREACHABLE
    net.port = PortState.OPEN
    await watch.check_all()
    assert await _status(app, dev) is DeviceStatus.ONLINE
    assert await _firing(client, headers) == []
    await app.state.services.alerts.drain()


@pytest.mark.parametrize(
    ("status", "protocol"),
    [
        (DeviceStatus.MAINTENANCE, "ssh"),
        (DeviceStatus.AUTH_FAILED, "ssh"),
        (DeviceStatus.UNKNOWN, "ssh"),
        (DeviceStatus.ONLINE, "snmp"),
        (DeviceStatus.ONLINE, "api"),
    ],
)
async def test_devices_left_to_the_regular_polls(
    app: Any, watch: WatchService, net: Net, status: DeviceStatus, protocol: str
) -> None:
    dev = await _add(app, status, protocol=protocol)
    net.alive = False
    for _ in range(4):
        await watch.check_all()
    assert (net.pings, net.connects) == (0, 0)
    assert await _status(app, dev) is status


async def test_silence_while_the_server_was_stalled_does_not_count(
    app: Any, watch: WatchService, net: Net, monkeypatch: pytest.MonkeyPatch
) -> None:
    dev = await _add(app)
    net.alive = False
    clock = iter(range(0, 1000, 60))
    monkeypatch.setattr(watch_service.time, "monotonic", lambda: float(next(clock)))
    for _ in range(4):
        await watch._check(watch_service.Target(dev, HOST, 22, DeviceStatus.ONLINE, False, True))
    monkeypatch.undo()
    assert await _status(app, dev) is DeviceStatus.ONLINE


async def test_switch_that_ignores_pings_is_asked_less_often(
    app: Any, watch: WatchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def port_only(host: str, port: int, wait: float) -> reachability.Answer:
        asked.append(host)
        return reachability.Answer.PORT

    monkeypatch.setattr(watch, "_answers", port_only)
    dev = await _add(app)
    for _ in range(20):
        await watch.check_all()
    assert len(asked) == watch_service.PORT_ONLY_ROUNDS
    watch._not_before[dev] = 0.0  # the pause is over
    await watch.check_all()
    assert len(asked) == watch_service.PORT_ONLY_ROUNDS + 1
    assert await _status(app, dev) is DeviceStatus.ONLINE


async def test_only_one_instance_watches(app: Any, watch: WatchService, settings: Any) -> None:
    s = app.state.services
    other = WatchService(settings, s.db, s.redis, s.connector, s.monitoring)
    assert await watch._is_leader()
    assert not await other._is_leader()
    assert await watch._is_leader()
    await s.redis.delete(watch_service.LEADER_KEY)
    assert await other._is_leader()


async def test_trap_reads_the_ports_at_once(
    app: Any, client: AsyncClient, auth_headers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real UDP datagram -> SNMP poll of the simulator -> stored port state and alert."""
    monkeypatch.setattr(watch_service, "TRAP_MIN_GAP", 0.0)
    headers = await auth_headers(Role.NETWORK_ADMIN)
    s = app.state.services
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        trap_port = free.getsockname()[1]
    settings = make_settings(
        s.settings.database_url, device_watch_enabled=True, snmp_trap_port=trap_port
    )
    net = Net()
    watch = WatchService(
        settings,
        s.db,
        s.redis,
        s.connector,
        s.monitoring,
        answers=net.answers,
        tcp_state=net.tcp_state,
    )
    with SnmpSimulator(huawei_switch_mib(0)) as sim:
        cred = await client.post(
            "/api/v1/credentials",
            json={"name": "snmp", "kind": "snmp_v2c", "community": sim.community},
            headers=headers,
        )
        dev = await _add(
            app,
            mgmt_ip="127.0.0.1",
            snmp_port=sim.port,
            snmp_credential_id=uuid.UUID(cred.json()["id"]),
        )
        async with UnitOfWork(s.db) as uow:
            uow.session.add(
                Interface(device_id=dev, name="GigabitEthernet0/0/2", admin_up=True, oper_up=True)
            )
            await uow.commit()
        await watch.start()
        try:
            async with asyncio.timeout(20):
                await _until(lambda: "127.0.0.1" in watch._by_host)
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                    sender.sendto(b"not snmp", ("127.0.0.1", trap_port))
                    await asyncio.sleep(0.2)
                    assert not watch._polls
                    sender.sendto(b"\x30\x03\x02\x01\x01", ("127.0.0.1", trap_port))
                await _until(lambda: bool(watch._polls))
                await _until(lambda: not watch._polls)
        finally:
            await watch.stop()
    async with UnitOfWork(s.db) as uow:
        row = (await uow.session.scalars(select(Interface))).one()
    assert row.oper_up is False
    assert "interface_down" in await _firing(client, headers)
    assert await s.redis.get(watch_service.LEADER_KEY) is None
    await s.alerts.drain()


async def test_unknown_sender_is_ignored(watch: WatchService) -> None:
    watch.on_trap("198.51.100.9")
    assert not watch._polls


async def test_real_probes() -> None:
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    assert await reachability.tcp_state("127.0.0.1", port, 2) is PortState.OPEN
    assert await reachability.answers("127.0.0.1", port, 2)
    server.close()
    await server.wait_closed()
    assert await reachability.tcp_state("127.0.0.1", port, 5) is PortState.REFUSED
    assert await reachability.answers("127.0.0.1", port, 5)  # refused is an answer too
    assert await reachability.ping("::1", 1) is False


async def test_silent_host(monkeypatch: pytest.MonkeyPatch) -> None:
    async def silent(host: str, port: int, wait: float) -> PortState:
        return PortState.SILENT

    async def slow_ping(host: str, wait: float) -> bool:
        await asyncio.sleep(0.4)
        return host == HOST

    monkeypatch.setattr(reachability, "tcp_state", silent)
    monkeypatch.setattr(reachability, "ping", slow_ping)
    assert await reachability.answers(HOST, 22, 1)  # a late echo still counts
    assert not await reachability.answers("192.0.2.2", 22, 1)


async def test_live_socket_filters_by_permission_and_field(
    app: Any, client: AsyncClient, auth_headers: Any
) -> None:
    headers = await auth_headers(Role.OPERATOR)
    ticket = (await client.post("/api/v1/auth/ws-ticket", headers=headers)).json()["ticket"]
    events = app.state.services.events
    async with (
        AsyncClient(transport=ASGIWebSocketTransport(app), base_url="http://testserver") as http,
        aconnect_ws(f"/api/v1/ws/live?ticket={ticket}", http) as ws,
    ):
        await asyncio.sleep(0.3)
        await events.emit("config_changed", device_id="d1", user="someone", operation="x")
        await events.emit("internal_only", secret="x")
        await events.publish(ALERTS_CHANNEL, {"type": "alert", "alert_id": "a1"})
        first = await asyncio.wait_for(ws.receive_json(), 10)
        second = await asyncio.wait_for(ws.receive_json(), 10)
    first.pop("timestamp")
    assert first == {"type": "config_changed", "device_id": "d1"}
    assert second == {"type": "alert", "alert_id": "a1"}


def test_live_filter_without_permissions() -> None:
    from app.api.v1.ws import live_filter

    class Nobody:
        def can(self, _: object) -> bool:
            return False

    pick = live_filter(Nobody())  # type: ignore[arg-type]
    assert pick({"type": "alert"}) is None
    assert pick({"type": "domain_event", "name": "device_online", "payload": {}}) is None
