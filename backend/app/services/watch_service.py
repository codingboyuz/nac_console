"""Near real-time device status: a one-second reachability watch and an SNMP trap listener.

Runs inside the API process (one instance at a time, guarded by a Redis lock). The regular SNMP
polls stay in place and cover the devices that cannot be probed this way.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import Settings
from app.core.database import Database
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.domain.devices import DeviceProtocol, DeviceStatus
from app.models.device import Device
from app.network import reachability
from app.network.reachability import Answer, PortState
from app.repositories.uow import UnitOfWork
from app.services.connection_service import DeviceConnector
from app.services.monitoring_service import MonitoringService

log = get_logger(__name__)

LEADER_KEY = "watch:leader"
LEADER_TTL = 10
MAX_PARALLEL_PROBES = 64
MAX_LAG = 1.0
# A switch that ignores pings is asked on its SSH port. That uses up a VTY line and a log entry,
# so after a few such rounds it is asked less often.
PORT_ONLY_ROUNDS = 5
PORT_ONLY_GAP = 15.0
TRAP_MIN_GAP = 1.0
_WATCHED_PROTOCOLS = {
    DeviceProtocol.SSH,
    DeviceProtocol.NETCONF,
    DeviceProtocol.TELNET,
}

Answers = Callable[[str, int, float], Awaitable[Answer]]
TcpState = Callable[[str, int, float], Awaitable[PortState]]


@dataclass(frozen=True, slots=True)
class Target:
    id: uuid.UUID
    host: str
    port: int
    status: DeviceStatus
    has_snmp: bool
    probed: bool


class TrapListener(asyncio.DatagramProtocol):
    """Hands the sender's address over; the content is not trusted (nor even decoded).

    A trap only means "look at this switch now": what changed is then read from the switch
    itself with its own credentials, so a forged datagram can do no more than cause a poll.
    """

    def __init__(self, on_trap: Callable[[str], None]) -> None:
        self._on_trap = on_trap

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if data[:1] == b"\x30":  # every SNMP message is a BER SEQUENCE
            self._on_trap(addr[0])


class WatchService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        redis: Redis,
        connector: DeviceConnector,
        monitoring: MonitoringService,
        *,
        answers: Answers = reachability.answers,
        tcp_state: TcpState = reachability.tcp_state,
    ) -> None:
        self._db = db
        self._redis = redis
        self._connector = connector
        self._monitoring = monitoring
        self._answers = answers
        self._tcp_state = tcp_state
        self._interval = settings.device_watch_interval_seconds
        self._timeout = settings.device_watch_timeout_seconds
        self._needed = settings.device_watch_failures
        self._enabled = settings.device_watch_enabled
        self._trap_port = settings.snmp_trap_port
        self._token = uuid.uuid4().hex
        self._failures: dict[uuid.UUID, int] = {}
        self._port_only: dict[uuid.UUID, int] = {}
        self._not_before: dict[uuid.UUID, float] = {}
        self._by_host: dict[str, Target] = {}
        self._polls: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._again: set[uuid.UUID] = set()
        self._slots = asyncio.Semaphore(MAX_PARALLEL_PROBES)
        self._loop_task: asyncio.Task[None] | None = None
        self._transport: asyncio.DatagramTransport | None = None

    # --- lifecycle ---------------------------------------------------------------------------
    async def start(self) -> None:
        if not self._enabled:
            return
        self._loop_task = asyncio.create_task(self._run(), name="device-watch")
        if self._trap_port:
            try:
                self._transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: TrapListener(self.on_trap),
                    local_addr=("0.0.0.0", self._trap_port),  # noqa: S104  # nosec B104
                )
            except OSError as exc:  # polling still works without traps
                log.error("trap_listener_failed", port=self._trap_port, error=str(exc))
        log.info("device_watch_started", interval=self._interval, trap_port=self._trap_port)

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        tasks = [t for t in (self._loop_task, *self._polls.values()) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._loop_task is not None:
            self._loop_task = None
            with contextlib.suppress(Exception):
                if await self._redis.get(LEADER_KEY) == self._token:
                    await self._redis.delete(LEADER_KEY)

    async def _run(self) -> None:
        while True:
            started = time.monotonic()
            try:
                if await self._is_leader():
                    await self.check_all()
                else:
                    self._failures.clear()
                    self._by_host = {}
            except Exception as exc:  # the watch must outlive a database or Redis restart
                log.warning("device_watch_round_failed", error=type(exc).__name__)
            await asyncio.sleep(max(0.05, self._interval - (time.monotonic() - started)))

    async def _is_leader(self) -> bool:
        if await self._redis.set(LEADER_KEY, self._token, nx=True, ex=LEADER_TTL):
            return True
        if await self._redis.get(LEADER_KEY) != self._token:
            return False
        await self._redis.expire(LEADER_KEY, LEADER_TTL)
        return True

    # --- reachability ------------------------------------------------------------------------
    async def _targets(self) -> list[Target]:
        async with UnitOfWork(self._db) as uow:
            rows = (
                await uow.session.execute(
                    select(
                        Device.id,
                        Device.mgmt_ip,
                        Device.port,
                        Device.status,
                        Device.snmp_credential_id,
                        Device.protocol,
                    ).where(Device.status != DeviceStatus.MAINTENANCE)
                )
            ).all()
        return [
            Target(
                r.id,
                str(r.mgmt_ip),
                r.port,
                r.status,
                r.snmp_credential_id is not None,
                r.protocol in _WATCHED_PROTOCOLS,
            )
            for r in rows
        ]

    async def check_all(self) -> None:
        """One round over every device."""
        targets = await self._targets()
        self._by_host = {t.host: t for t in targets}
        known = {t.id for t in targets}
        self._failures = {k: v for k, v in self._failures.items() if k in known}
        self._port_only = {k: v for k, v in self._port_only.items() if k in known}
        self._not_before = {k: v for k, v in self._not_before.items() if k in known}
        watched = [
            t
            for t in targets
            if t.probed and t.status in {DeviceStatus.ONLINE, DeviceStatus.UNREACHABLE}
        ]
        results = await asyncio.gather(*(self._check(t) for t in watched), return_exceptions=True)
        for target, result in zip(watched, results, strict=True):
            if isinstance(result, Exception):
                log.warning(
                    "device_watch_failed", device_id=str(target.id), error=type(result).__name__
                )

    async def _check(self, target: Target) -> None:
        async with self._slots:
            if target.status is DeviceStatus.UNREACHABLE:
                # Back only once it can be managed again: a booting switch answers pings early.
                state = await self._tcp_state(target.host, target.port, self._timeout)
                if state is PortState.OPEN:
                    self._failures.pop(target.id, None)
                    await self._connector.mark(target.id, DeviceStatus.ONLINE)
                    self._request_poll(target)
                return
            started = time.monotonic()
            if started < self._not_before.get(target.id, 0.0):
                return
            answer = await self._answers(target.host, target.port, self._timeout)
            if answer:
                self._failures.pop(target.id, None)
                self._pace(target.id, answer)
                return
            if time.monotonic() - started > 2 * self._timeout + MAX_LAG:
                return  # this server itself was stalled, so the silence proves nothing
        failures = self._failures.get(target.id, 0) + 1
        self._failures[target.id] = failures
        if failures >= self._needed:
            self._failures.pop(target.id, None)
            await self._connector.mark(target.id, DeviceStatus.UNREACHABLE)

    def _pace(self, device_id: uuid.UUID, answer: Answer) -> None:
        if answer is not Answer.PORT:
            self._port_only.pop(device_id, None)
            self._not_before.pop(device_id, None)
            return
        rounds = self._port_only.get(device_id, 0) + 1
        self._port_only[device_id] = rounds
        if rounds >= PORT_ONLY_ROUNDS:
            self._not_before[device_id] = time.monotonic() + PORT_ONLY_GAP

    # --- traps -------------------------------------------------------------------------------
    def on_trap(self, host: str) -> None:
        target = self._by_host.get(host)
        if target is None:
            log.debug("trap_from_unknown_host", host=host)
            return
        self._request_poll(target)

    def _request_poll(self, target: Target) -> None:
        """Read the ports now. Requests during a running poll are merged into one more poll."""
        if not target.has_snmp:
            return
        if target.id in self._polls:
            self._again.add(target.id)
            return
        task = asyncio.create_task(self._poll(target.id), name=f"trap-poll-{target.id}")
        self._polls[target.id] = task
        task.add_done_callback(lambda _: self._polls.pop(target.id, None))

    async def _poll(self, device_id: uuid.UUID) -> None:
        while True:
            self._again.discard(device_id)
            async with UnitOfWork(self._db) as uow:
                device = await uow.session.get(Device, device_id)
            if device is None:
                return
            try:
                await self._monitoring.poll(None, device, "interfaces")
            except AppError as exc:
                log.info("trap_poll_failed", device_id=str(device_id), error=exc.code)
            await asyncio.sleep(TRAP_MIN_GAP)
            if device_id not in self._again:
                return
