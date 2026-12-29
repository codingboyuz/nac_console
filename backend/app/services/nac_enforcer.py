"""Moves access ports into the VLAN of the device on them, on switches where NAC is turned on.

This is the way to assign VLANs without 802.1X / MAB: the program reads who is on a port and
configures the port itself. It only ever touches a port that is a plain access port right now,
and every move goes through ``ChangeService`` (backup, lockout guard, verification, audit).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import or_, select

from app.core.config import Settings
from app.core.database import Database
from app.core.events import EventBus
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.domain.identity import Principal, RequestContext
from app.domain.nac.port_policy import PortDevice, PortVerdict, decide_port
from app.domain.platforms import CommitModel
from app.models.device import Device
from app.models.nac import Endpoint, EndpointStatus, NacCandidate, NacSwitch
from app.models.network_state import ArpEntry, Interface
from app.network.parsers.interface_config import InterfaceConfig
from app.network.platforms import Q, adapter_of
from app.network.ports import DeviceDriver
from app.repositories.uow import UnitOfWork
from app.services.change_service import ChangeOptions, ChangeService
from app.services.service_account import service_principal
from app.services.vlan_service import VlanService

log = get_logger(__name__)
_HOLD = "nac:hold:{}:{}:{}"  # do not touch this port for this VLAN until the key expires
_FAILS = "nac:portfails:{}:{}:{}"
_MOVES = "nac:moves:{}:{}"
MOVES_WINDOW = 600
MAX_MOVES = 6
CONFIRMED_FOR = 600
RETRY_FIRST, RETRY_LONGEST = 60, 3600
_RADIUS_WORDS = ("authentication", "dot1x", "mab", "mac-authen", "access-session")

# Why a port was left alone or could not be moved (shown to the operator by code).
ERROR = "error"
TRUNK = "trunk_port"
RADIUS_PORT = "radius_port"
CONTROLLER = "controller_port"
EXCLUDED = "excluded_port"
UNSTABLE = "too_many_moves"
VLAN_MISSING = "vlan_missing"
EXISTING = "was_connected_before"


@dataclass(frozen=True, slots=True)
class Outcome:
    state: str
    message: str | None = None
    vlan: int | None = None
    moved: bool = False


def access_vlan(cfg: InterfaceConfig) -> int:
    """VLAN of untagged traffic; platforms leave the default VLAN 1 out of the listing."""
    return cfg.default_vlan or cfg.hybrid_pvid or 1


def refusal(cfg: InterfaceConfig) -> str | None:
    """Why this port must not be reconfigured, judging by its live configuration."""
    if cfg.link_type == "trunk" or cfg.trunk_allowed or cfg.hybrid_tagged:
        return TRUNK
    if any(line.startswith(_RADIUS_WORDS) for line in cfg.lines):
        return RADIUS_PORT  # the RADIUS answer decides there
    return None


class NacEnforcer:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        redis: Redis,
        vlans: VlanService,
        changes: ChangeService,
        events: EventBus,
    ) -> None:
        self._settings = settings
        self._db = db
        self._redis = redis
        self._vlans = vlans
        self._changes = changes
        self._events = events

    async def enforce(self, device: Device) -> int:
        """Returns how many ports were moved."""
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            settings = await s.get(NacSwitch, device.id)
            if settings is None or not settings.enabled:
                return 0
            members = list(
                await s.scalars(
                    select(Endpoint).where(
                        Endpoint.switch_id == device.id,
                        Endpoint.connected,
                        or_(Endpoint.registered, Endpoint.status == EndpointStatus.BLOCKED),
                    )
                )
            )
            strangers = list(
                await s.scalars(select(NacCandidate).where(NacCandidate.device_id == device.id))
            )
            controllers = set(
                await s.scalars(
                    select(ArpEntry.mac).where(ArpEntry.ip.in_(self._settings.controller_ips))
                )
            )
        principal = await service_principal(self._db)
        if principal is None:
            log.warning("nac_no_service_account")
            return 0
        rows: dict[str, list[Endpoint | NacCandidate]] = defaultdict(list)
        for member in members:
            rows[member.interface or ""].append(member)
        for stranger in strangers:
            rows[stranger.interface].append(stranger)
        moved = 0
        changed = False
        for port, on_port in sorted(rows.items()):
            if not port:
                continue
            outcome = await self._port(principal, device, settings, port, on_port, controllers)
            changed |= await self._record(device, port, on_port, outcome)
            moved += outcome.moved
        if changed:
            await self._events.emit("nac_devices_changed", device_id=str(device.id))
        return moved

    async def _port(  # noqa: PLR0911 - one line per reason to leave a port alone
        self,
        principal: Principal,
        device: Device,
        settings: NacSwitch,
        port: str,
        rows: list[Endpoint | NacCandidate],
        controllers: set[str],
    ) -> Outcome:
        devices = [_as_port_device(r, settings) for r in rows]
        decision = decide_port(devices, settings.isolation_vlan)
        if decision.verdict is not PortVerdict.MOVE or decision.vlan is None:
            exempt = decision.verdict is PortVerdict.LEAVE and any(d.exempt for d in devices)
            return Outcome(EXISTING if exempt else decision.verdict.value, vlan=decision.vlan)
        if port in (settings.excluded_ports or []) or port == device.mgmt_interface:
            return Outcome(EXCLUDED)
        if any(d.mac in controllers for d in devices):
            return Outcome(CONTROLLER)
        target = decision.vlan
        hold = _HOLD.format(device.id, port, target)
        if held := await self._redis.get(hold):
            state, _, message = str(held).partition("|")
            return Outcome(state, message or None, target)
        moves = _MOVES.format(device.id, port)
        if int(await self._redis.get(moves) or 0) >= MAX_MOVES:
            return Outcome(UNSTABLE)
        fails = _FAILS.format(device.id, port, target)
        try:
            outcome = await self._move(principal, device, settings, port, target, devices)
        except AppError as exc:
            count = int(await self._redis.incr(fails))
            await self._redis.expire(fails, 2 * RETRY_LONGEST)
            wait = min(RETRY_FIRST * 2 ** (count - 1), RETRY_LONGEST)
            message = f"{exc.code}: {exc.message}"[:240]
            await self._redis.set(hold, f"{ERROR}|{message}", ex=wait)
            log.warning("nac_port_move_failed", device_id=str(device.id), port=port, error=exc.code)
            return Outcome(ERROR, message)
        await self._redis.delete(fails)
        if outcome.moved:
            await self._redis.incr(moves)
            await self._redis.expire(moves, MOVES_WINDOW)
        else:  # nothing to do or not allowed: do not ask the switch again on every round
            await self._redis.set(hold, outcome.state, ex=CONFIRMED_FOR)
        return outcome

    async def _move(
        self,
        principal: Principal,
        device: Device,
        settings: NacSwitch,
        port: str,
        vlan: int,
        devices: list[PortDevice],
    ) -> Outcome:
        current = await self._vlans.interface_config(principal, device, port)
        if (reason := refusal(current)) is not None:
            return Outcome(reason)
        if access_vlan(current) == vlan:
            return Outcome(PortVerdict.OK.value, vlan=vlan)
        ctx = RequestContext.system("nac")
        reason = f"NAC: {', '.join(d.mac for d in devices[:4])} -> VLAN {vlan}"
        options = ChangeOptions(save=False, reason=reason)
        if not await self._vlans.exists(principal, device, vlan):
            if not settings.create_vlans:
                return Outcome(VLAN_MISSING, vlan=vlan)
            await self._vlans.create(principal, ctx, device.id, {vlan: None}, options)
        plan = self._plan(device, port, current, vlan, settings.bounce_port)
        await self._changes.apply(principal, ctx, device.id, plan, options)
        return Outcome(PortVerdict.OK.value, vlan=vlan, moved=True)

    @staticmethod
    def _plan(device: Device, port: str, current: InterfaceConfig, vlan: int, bounce: bool) -> Any:
        adapter = adapter_of(device)
        plan = adapter.l2.set_port_mode(port, "access", current, access_vlan=vlan)
        lines = plan.lines
        # A PC asks for a new address only after it lost the link. Where changes are committed
        # together, down and up again would cancel each other out.
        if bounce and not current.shutdown and adapter.commit_model is CommitModel.IMMEDIATE:
            down = adapter.l2.set_admin_state(port, False, replace(current, shutdown=False))
            up = adapter.l2.set_admin_state(port, True, replace(current, shutdown=True))
            lines = (*lines, *down.lines, *up.lines)
        command = adapter.command(Q.INTERFACE_CONFIG, name=port)

        def verify(driver: DeviceDriver) -> bool:
            after = adapter.parsers.parse_interface_config(driver.run_show(command).output)
            return access_vlan(after) == vlan and not (after.shutdown and not current.shutdown)

        return replace(
            plan,
            operation="nac.port_vlan",
            lines=tuple(lines),
            verify=verify,
            summary=f"{port} -> VLAN {vlan}",
        )

    async def _record(
        self, device: Device, port: str, rows: list[Endpoint | NacCandidate], outcome: Outcome
    ) -> bool:
        state = (outcome.state, outcome.message)
        if not outcome.moved and all((r.enforce_state, r.enforce_message) == state for r in rows):
            return False
        now = datetime.now(UTC)
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            for row in rows:
                stored: Endpoint | NacCandidate | None = await s.get(type(row), row.id)
                if stored is None:
                    continue
                stored.enforce_state, stored.enforce_message = state
                if outcome.moved:
                    stored.vlan = outcome.vlan
                    if isinstance(stored, Endpoint):
                        stored.enforced_at = now
            if outcome.moved:
                interface = await s.scalar(
                    select(Interface).where(
                        Interface.device_id == device.id, Interface.name == port
                    )
                )
                if interface is not None:
                    interface.pvid, interface.link_type = outcome.vlan, "access"
            await uow.commit()
        return True

    async def release(self, device_id: uuid.UUID) -> None:
        """Forget refusals and waiting times of a switch, e.g. after its settings changed."""
        async for key in self._redis.scan_iter(match=f"nac:hold:{device_id}:*", count=500):
            await self._redis.delete(key)


def _as_port_device(row: Endpoint | NacCandidate, settings: NacSwitch) -> PortDevice:
    if isinstance(row, Endpoint):
        return PortDevice(
            row.mac,
            row.vlan,
            registered=row.registered,
            assigned_vlan=row.assigned_vlan,
            blocked=row.status is EndpointStatus.BLOCKED,
        )
    since = settings.isolation_since
    exempt = settings.isolation_vlan is not None and since is not None and row.first_seen <= since
    return PortDevice(row.mac, row.vlan, exempt=exempt)
