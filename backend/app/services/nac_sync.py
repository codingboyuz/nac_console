"""Keeps the NAC device lists current: reads the switches in turn, then applies the port VLANs.

Runs inside the API process (one instance at a time, guarded by a Redis lock) next to the
reachability watch. A switch is read at its interval, and at once after ``NacDeviceService.kick``.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.database import Database
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.domain.devices import DeviceProtocol, DeviceStatus
from app.models.device import Device
from app.models.nac import NacSwitch
from app.models.network_state import Interface
from app.network.dhcp_probe import DhcpListener, DhcpRequest
from app.network.identify import identify
from app.network.platforms import Q, adapter_of
from app.network.ports import DeviceDriver
from app.repositories.uow import UnitOfWork
from app.services.collection_service import CollectionService
from app.services.monitoring_service import MonitoringService
from app.services.nac_devices import KICKED, NacDeviceService
from app.services.nac_enforcer import NacEnforcer
from app.services.topology_service import TopologyService

log = get_logger(__name__)
LEADER_KEY = "nac:sync:leader"
LEADER_TTL = 15
_BUSY = "nac:sync:busy:{}"
BUSY_TTL = 300
PARALLEL = 8
TICK = 1.0
# After a link comes up a switch port may listen for 30 s before the device is seen (STP).
FOLLOW_UP = (6.0, 20.0, 36.0)
ADDRESSES_EVERY = 300.0
GUESTS_EVERY = 30.0
_SLOW = (Q.ARP, Q.DHCP_BINDINGS, Q.LLDP, Q.CDP)  # read less often than the MAC table
LONGEST_PAUSE = 600.0
DHCP_PER_SECOND = 100
_READABLE = {DeviceProtocol.SSH, DeviceProtocol.TELNET, DeviceProtocol.API}


class NacSyncService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        redis: Redis,
        collection: CollectionService,
        monitoring: MonitoringService,
        devices: NacDeviceService,
        enforcer: NacEnforcer,
        topology: TopologyService,
    ) -> None:
        self._topology = topology
        self._db = db
        self._redis = redis
        self._collection = collection
        self._monitoring = monitoring
        self._devices = devices
        self._enforcer = enforcer
        self._enabled = settings.nac_sync_enabled
        self._interval = settings.nac_sync_interval_seconds
        self._discover_interval = settings.nac_discover_interval_seconds
        self._dhcp_port = settings.dhcp_probe_port
        self._token = uuid.uuid4().hex
        self._next: dict[uuid.UUID, float] = {}
        self._extra: dict[uuid.UUID, list[float]] = {}
        self._failures: dict[uuid.UUID, int] = {}
        self._addresses_at: dict[uuid.UUID, float] = {}
        self._running: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._slots = asyncio.Semaphore(PARALLEL)
        self._loop_task: asyncio.Task[None] | None = None
        self._transport: asyncio.DatagramTransport | None = None
        self._dhcp_tasks: set[asyncio.Task[None]] = set()
        self._dhcp_window = (0, 0)
        self._guests_at = 0.0

    # --- lifecycle ---------------------------------------------------------------------------
    async def start(self) -> None:
        if self._dhcp_port:
            try:
                self._transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: DhcpListener(self.on_dhcp),
                    local_addr=("0.0.0.0", self._dhcp_port),  # noqa: S104  # nosec B104
                )
            except OSError as exc:  # devices are still found, only named less precisely
                log.error("dhcp_probe_failed", port=self._dhcp_port, error=str(exc))
        if self._enabled:
            self._loop_task = asyncio.create_task(self._run(), name="nac-sync")
            log.info("nac_sync_started", interval=self._interval, dhcp_port=self._dhcp_port)

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        if self._loop_task is not None:
            self._loop_task.cancel()
            await asyncio.gather(self._loop_task, return_exceptions=True)
            self._loop_task = None
            with contextlib.suppress(Exception):
                if await self._redis.get(LEADER_KEY) == self._token:
                    await self._redis.delete(LEADER_KEY)
        # A port change under way is finished rather than cut off halfway.
        tasks = [*self._running.values(), *self._dhcp_tasks]
        if tasks:
            _, late = await asyncio.wait(tasks, timeout=20)
            for task in late:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            try:
                if await self._is_leader():
                    if time.monotonic() >= self._guests_at:
                        self._guests_at = time.monotonic() + GUESTS_EVERY
                        await self._devices.expire_guests()
                    await self.round()
            except Exception as exc:  # must outlive a database or Redis restart
                log.warning("nac_sync_round_failed", error=type(exc).__name__)
            await asyncio.sleep(TICK)

    async def _is_leader(self) -> bool:
        if await self._redis.set(LEADER_KEY, self._token, nx=True, ex=LEADER_TTL):
            return True
        if await self._redis.get(LEADER_KEY) != self._token:
            return False
        await self._redis.expire(LEADER_KEY, LEADER_TTL)
        return True

    # --- scheduling --------------------------------------------------------------------------
    async def round(self) -> None:
        """Start reading every switch that is due."""
        now = time.monotonic()
        kicked: set[uuid.UUID] = set()
        asked = await self._redis.spop(KICKED, 1000)  # type: ignore[misc]
        for raw in asked or []:
            with contextlib.suppress(ValueError):
                kicked.add(uuid.UUID(str(raw)))
        async with UnitOfWork(self._db) as uow:
            rows = (
                await uow.session.execute(
                    select(Device.id, Device.status, NacSwitch.enabled)
                    .outerjoin(NacSwitch, NacSwitch.device_id == Device.id)
                    .where(
                        Device.protocol.in_(_READABLE),
                        Device.credential_id.is_not(None),
                        Device.status.not_in([DeviceStatus.MAINTENANCE, DeviceStatus.UNREACHABLE]),
                    )
                )
            ).all()
        known = {r.id for r in rows}
        for state in (self._next, self._extra, self._failures, self._addresses_at):
            for gone in [k for k in state if k not in known]:
                del state[gone]  # type: ignore[attr-defined]
        for device_id, status, enabled in rows:
            if device_id in kicked:
                self._extra[device_id] = [now + s for s in FOLLOW_UP]
            follow_up = [t for t in self._extra.get(device_id, []) if t <= now]
            # A wrong password is not tried again and again: that would lock the account.
            wanted = device_id in kicked or (
                status is not DeviceStatus.AUTH_FAILED
                and (bool(follow_up) or self._next.get(device_id, 0.0) <= now)
            )
            if not wanted:
                continue
            if device_id in self._running:
                if device_id in kicked:
                    await self._devices.kick([device_id])
                continue
            self._extra[device_id] = [t for t in self._extra.get(device_id, []) if t > now]
            self._next[device_id] = now + self._pause(device_id, bool(enabled))
            task = asyncio.create_task(self._one(device_id, bool(enabled)))
            self._running[device_id] = task
            task.add_done_callback(lambda _, d=device_id: self._running.pop(d, None))  # type: ignore[misc]

    def _pause(self, device_id: uuid.UUID, enabled: bool) -> float:
        base = self._interval if enabled else self._discover_interval
        return float(min(base * 2 ** min(self._failures.get(device_id, 0), 6), LONGEST_PAUSE))

    async def _one(self, device_id: uuid.UUID, enabled: bool) -> None:
        async with self._slots:
            try:
                await self.sync(device_id)
                self._failures.pop(device_id, None)
            except AppError as exc:
                self._failures[device_id] = self._failures.get(device_id, 0) + 1
                self._next[device_id] = time.monotonic() + self._pause(device_id, enabled)
                log.info("nac_sync_failed", device_id=str(device_id), error=exc.code)
            except Exception as exc:
                self._failures[device_id] = self._failures.get(device_id, 0) + 1
                log.error("nac_sync_error", device_id=str(device_id), error=type(exc).__name__)

    async def refresh_addresses(self, device_ids: list[uuid.UUID]) -> None:
        """Read addresses and neighbours again at the next round instead of within minutes."""
        for device_id in device_ids:
            self._addresses_at.pop(device_id, None)
        await self._devices.kick(device_ids)

    # --- one switch ----------------------------------------------------------------------------
    async def sync(self, device_id: uuid.UUID) -> bool:
        """Read one switch, update the lists, move its ports. False if it is being read already."""
        busy = _BUSY.format(device_id)
        if not await self._redis.set(busy, self._token, nx=True, ex=BUSY_TTL):
            return False
        error: str | None = None
        try:
            async with UnitOfWork(self._db) as uow:
                device = await uow.session.get(Device, device_id)
                if device is None:
                    return False
                has_ports = await uow.session.scalar(
                    select(func.count())
                    .select_from(Interface)
                    .where(Interface.device_id == device_id)
                )
            if not has_ports:
                await self._collection.collect_interfaces(device)
            await self._read(device)
            await self._enforcer.enforce(device)
        except AppError as exc:
            error = f"{exc.code}: {exc.message}"[:250]
            raise
        finally:
            await self._redis.delete(busy)
            await self._note(device_id, error)
        await self._identify(device_id)
        return True

    async def _read(self, device: Device) -> None:
        adapter = adapter_of(device)
        now = time.monotonic()
        wanted = [Q.INTERFACES_BRIEF, Q.MAC_TABLE]
        with_addresses = now - self._addresses_at.get(device.id, -ADDRESSES_EVERY) >= (
            ADDRESSES_EVERY
        )
        extra = [q for q in _SLOW if with_addresses and adapter.supports(q)]

        def run(driver: DeviceDriver) -> dict[Q, str]:
            out = {q: driver.run_show(adapter.command(q)).output for q in wanted}
            for q in extra:  # not every model has them; the device list does not depend on it
                with contextlib.suppress(AppError):
                    out[q] = driver.run_show(adapter.command(q)).output
            return out

        out = await self._collection.run(device, run, None)
        if with_addresses:
            self._addresses_at[device.id] = now
        if Q.ARP in out:
            await self._collection.store_arp(device, out[Q.ARP])
        if Q.DHCP_BINDINGS in out:
            await self._collection.store_dhcp(device, out[Q.DHCP_BINDINGS])
        if Q.LLDP in out or Q.CDP in out:
            await self._topology.store(device, out.get(Q.LLDP), out.get(Q.CDP))
        await self._monitoring.sync_brief(device, out[Q.INTERFACES_BRIEF])
        await self._collection.store_mac(device, out[Q.MAC_TABLE])  # its hook updates the lists

    async def _note(self, device_id: uuid.UUID, error: str | None) -> None:
        """Shown next to every switch, those without NAC too: is it being read, and if not why."""
        with contextlib.suppress(IntegrityError):  # deleted, or set up at this very moment
            async with UnitOfWork(self._db) as uow:
                row = await uow.session.get(NacSwitch, device_id)
                if row is None:
                    row = NacSwitch(device_id=device_id)
                    uow.session.add(row)
                row.last_error = error
                if error is None:
                    row.last_sync = datetime.now(UTC)
                await uow.commit()

    async def _identify(self, device_id: uuid.UUID) -> None:
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.get(NacSwitch, device_id)
        if row is None or not row.enabled or not row.identify:
            return

        async def look(mac: str, ip: str) -> None:
            print_ = await identify(ip)
            if print_.open_ports:
                await self._devices.remember(
                    mac, open_ports=sorted(print_.open_ports), ssh_banner=print_.ssh_banner
                )

        targets = await self._devices.unidentified(device_id)
        await asyncio.gather(*(look(m, ip) for m, ip in targets), return_exceptions=True)

    # --- DHCP requests ---------------------------------------------------------------------------
    def on_dhcp(self, request: DhcpRequest) -> None:
        second = int(time.monotonic())
        count = self._dhcp_window[1] + 1 if self._dhcp_window[0] == second else 1
        self._dhcp_window = (second, count)
        if count > DHCP_PER_SECOND:  # a flood must not fill Redis
            return
        task = asyncio.create_task(self._dhcp(request))
        self._dhcp_tasks.add(task)
        task.add_done_callback(self._dhcp_tasks.discard)

    async def _dhcp(self, request: DhcpRequest) -> None:
        try:
            await self._devices.remember(
                request.mac,
                ip=request.ip,
                hostname=request.hostname,
                vendor_class=request.vendor_class,
                dhcp_prl=request.parameter_list,
            )
        except Exception as exc:
            log.warning("dhcp_probe_store_failed", error=type(exc).__name__)
