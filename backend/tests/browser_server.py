"""The real API with fictional switches, for the console's browser tests (frontend/e2e).

    uv run python -m tests.browser_server        # port 8100, throwaway SQLite file

TEST_DATABASE_URL selects another (empty) database. The switches are the in-process CLI emulator;
the ``/test`` routes let a browser test pull a cable or cut a switch off. Never use it in production.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from fakeredis import FakeAsyncRedis
from fastapi import FastAPI, Response
from pydantic import BaseModel, SecretStr
from sqlalchemy import select

from app.core.database import Database
from app.core.rbac import Role
from app.domain.devices import DeviceStatus
from app.main import create_app
from app.models.device import Device
from app.models.monitoring import Alert
from app.models.nac import Endpoint, EndpointSource, EndpointStatus
from app.models.network_state import ArpEntry, Interface, MacEntry, Neighbor
from app.network.reachability import Answer, PortState
from app.repositories.uow import UnitOfWork
from app.schemas.auth import UserCreate
from app.schemas.devices import CredentialCreate
from tests.conftest import make_settings, run_alembic
from tests.fakes import FakeLab, install

PORT = int(os.environ.get("BROWSER_TEST_API_PORT", "8100"))
PASSWORD = "Test!Passw0rd1"  # the same in frontend/e2e/support.ts
PORTS = 24
# One switch per test that changes something, so tests do not disturb each other.
SWITCHES = {
    "SW-CORE-01": "192.0.2.10",
    "SW-LIVE-01": "192.0.2.11",
    "SW-VLAN-01": "192.0.2.12",
    "SW-NAC-01": "192.0.2.13",
}


class SwitchState(BaseModel):
    reachable: bool


class PortUp(BaseModel):
    up: bool


class Plugged(BaseModel):
    mac: str
    ip: str | None = None
    hostname: str | None = None
    vendor_class: str | None = None


async def seed(app: FastAPI) -> None:
    services = app.state.services
    for name, role in (
        ("admin", Role.ADMIN),
        ("auditor", Role.AUDITOR),
        ("leaver", Role.ADMIN),
        ("twostep", Role.ADMIN),
    ):
        await services.users.create(
            UserCreate(username=name, password=SecretStr(PASSWORD), role=role)
        )
    credential = await services.credentials.create(
        CredentialCreate(
            name="switch-ssh", kind="cli", username="nac", password=SecretStr(PASSWORD)
        )
    )
    async with UnitOfWork(app.state.db) as uow:
        for hostname, ip in SWITCHES.items():
            device = Device(
                hostname=hostname,
                mgmt_ip=ip,
                vendor="Huawei",
                family="S",
                model="S5735-L24T4S",
                protocol="ssh",
                port=22,
                status=DeviceStatus.ONLINE,
                credential_id=credential.id,
                uplink_interfaces=[f"GigabitEthernet0/0/{PORTS}"],
            )
            uow.session.add(device)
            await uow.session.flush()
            uow.session.add_all(
                Interface(
                    device_id=device.id,
                    name=f"GigabitEthernet0/0/{n}",
                    admin_up=True,
                    oper_up=n % 2 == 0,
                    link_type="access",
                    pvid=1,
                    is_uplink=n == PORTS,
                )
                for n in range(1, PORTS + 1)
            )
            if hostname == "SW-CORE-01":
                uow.session.add(
                    Alert(
                        alert_type="high_cpu",
                        dedupe_key=f"high_cpu:{device.id}:-",
                        device_id=device.id,
                        state="FIRING",
                        severity="warning",
                        message="Huawei SW-CORE-01: high cpu (91.0)",
                    )
                )
                uow.session.add(
                    Endpoint(
                        mac="02:00:5e:10:00:01",
                        hostname="printer-01",
                        switch_id=device.id,
                        interface="GigabitEthernet0/0/2",
                        vlan=1,
                        status=EndpointStatus.QUARANTINED,
                        source=EndpointSource.MAB,
                    )
                )
        ids = {
            d.hostname: d.id for d in await uow.session.scalars(select(Device).order_by(Device.id))
        }
        uplink = f"GigabitEthernet0/0/{PORTS}"
        for hostname, port in (("SW-LIVE-01", 2), ("SW-VLAN-01", 4), ("SW-NAC-01", 6)):
            uow.session.add(
                Neighbor(
                    device_id=ids[hostname],
                    protocol="lldp",
                    interface=uplink,
                    name="SW-CORE-01",
                    remote_port=f"GigabitEthernet0/0/{port}",
                )
            )
        uow.session.add(
            Neighbor(
                device_id=ids["SW-CORE-01"],
                protocol="cdp",
                interface=uplink,
                name="R1-EDGE",
                remote_port="GigabitEthernet0/0",
                mgmt_ip="192.0.2.1",
                platform="Cisco ISR4331",
            )
        )
        await uow.commit()


def add_controls(app: FastAPI, lab: FakeLab) -> None:
    @app.get("/test/ready", include_in_schema=False)
    async def ready() -> Response:
        return Response(status_code=200 if getattr(app.state, "seeded", False) else 503)

    @app.put("/test/switches/{hostname}", include_in_schema=False)
    async def switch(hostname: str, body: SwitchState) -> None:
        """Seen by the real reachability watch, which then reports the outage or recovery."""
        (lab.down.discard if body.reachable else lab.down.add)(SWITCHES[hostname])

    @app.put("/test/switches/{hostname}/ports/{number}", include_in_schema=False)
    async def port(hostname: str, number: int, body: PortUp) -> None:
        """What an SNMP poll does after a linkUp / linkDown trap."""
        async with UnitOfWork(app.state.db) as uow:
            row = await uow.session.scalar(
                select(Interface)
                .join(Device, Device.id == Interface.device_id)
                .where(
                    Device.hostname == hostname, Interface.name == f"GigabitEthernet0/0/{number}"
                )
            )
            assert row is not None
            row.oper_up = body.up
            device_id, name = str(row.device_id), row.name
            await uow.commit()
        await app.state.services.events.emit(
            "interfaces_changed", device_id=device_id, interfaces=[name]
        )

    @app.post("/test/switches/{hostname}/ports/{number}/devices", include_in_schema=False)
    async def plug(hostname: str, number: int, body: Plugged) -> None:
        """A device was connected: what the next reading of the switch finds."""
        services, name = app.state.services, f"GigabitEthernet0/0/{number}"
        now = datetime.now(UTC)
        async with UnitOfWork(app.state.db) as uow:
            s = uow.session
            device = await s.scalar(select(Device).where(Device.hostname == hostname))
            assert device is not None
            interface = await s.scalar(
                select(Interface).where(Interface.device_id == device.id, Interface.name == name)
            )
            assert interface is not None
            interface.oper_up = True
            s.add(
                MacEntry(
                    device_id=device.id,
                    mac=body.mac,
                    vlan=1,
                    interface=name,
                    entry_type="dynamic",
                    first_seen=now,
                    last_seen=now,
                )
            )
            if body.ip:
                s.add(ArpEntry(device_id=device.id, ip=body.ip, mac=body.mac, entry_type="dynamic"))
            await uow.commit()
        await services.nac_devices.remember(
            body.mac, hostname=body.hostname, vendor_class=body.vendor_class
        )
        await services.nac_devices.observe(device)


async def serve(url: str) -> None:
    settings = make_settings(
        url,
        device_watch_enabled=True,
        device_watch_interval_seconds=0.5,
        snmp_trap_port=0,
        # The whole suite comes from one address.
        rate_limit_default="100000/minute",
        rate_limit_auth="1000/minute",
        rate_limit_execute="1000/minute",
    )
    db = Database(url)
    app = create_app(settings, db=db, redis=FakeAsyncRedis(decode_responses=True))
    lab = FakeLab()
    add_controls(app, lab)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    running = asyncio.create_task(server.serve())
    while not server.started:
        if running.done():
            return await running
        await asyncio.sleep(0.05)

    async def answers(host: str, port: int, wait: float) -> Answer:
        return Answer.NONE if host in lab.down else Answer.ECHO

    async def tcp_state(host: str, port: int, wait: float) -> PortState:
        return PortState.SILENT if host in lab.down else PortState.OPEN

    install(app, lab)
    for hostname, ip in SWITCHES.items():
        switch = lab.add(ip)
        switch.hostname = hostname
        # A switch without routing protocols answers with nothing.
        for command in ("display ospf brief", "display ospf peer brief", "display bgp peer"):
            switch.outputs[command] = ""
    watch: Any = app.state.services.watch
    watch._answers, watch._tcp_state = answers, tcp_state
    await seed(app)
    app.state.seeded = True
    try:
        await running
    finally:
        await db.dispose()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="nac-browser-", ignore_cleanup_errors=True) as folder:
        url = os.environ.get("TEST_DATABASE_URL")
        url = url or f"sqlite+aiosqlite:///{(Path(folder) / 'test.db').as_posix()}"
        run_alembic(url, "upgrade", "head")
        asyncio.run(serve(url))


if __name__ == "__main__":
    main()
