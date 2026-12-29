"""Devices the switches see: the temporary list of unknown ones and those added to NAC.

``observe`` follows every stored MAC table. A device that is not in NAC gets a row in
``nac_candidates``; the row goes away when it is added to NAC or unplugged. A device in NAC keeps
its ``endpoints`` row and only its location and "connected" flag follow it around the network.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.events import EventBus
from app.core.exceptions import Conflict, NotFound, ValidationFailed
from app.domain.devices import DeviceStatus
from app.domain.identity import Principal, RequestContext
from app.domain.mac import InvalidMac, is_multicast, mac_likes, mac_matches, normalize_mac
from app.domain.nac.profiling import Profile, ProfileSignals, profile
from app.domain.vlans import InvalidVlan, validate_vlan_id
from app.models.device import Device
from app.models.nac import (
    Endpoint,
    EndpointSource,
    EndpointStatus,
    NacCandidate,
    NacRule,
    NacSwitch,
)
from app.models.network_state import ArpEntry, DhcpBinding, Interface, MacEntry
from app.repositories.base import ListQuery, Page, Repository
from app.repositories.uow import UnitOfWork
from app.services.audit_service import AuditService

KICKED = "nac:sync:now"
_FACTS = "nac:facts:{}"
FACTS_TTL = 30 * 86400
# A connected device that sends nothing leaves the MAC table after five minutes. It stays listed
# while its port is up, but not for ever: the port may lead to a hub.
QUIET_LIMIT = timedelta(hours=24)
MAX_ADD = 2000
Port = tuple[uuid.UUID, str]


class CandidateRepository(Repository[NacCandidate]):
    model = NacCandidate
    sortable = {
        "last_seen": NacCandidate.last_seen,
        "first_seen": NacCandidate.first_seen,
        "mac": NacCandidate.mac,
    }
    filterable = {"device_id": NacCandidate.device_id, "vlan": NacCandidate.vlan}


class MemberRepository(Repository[Endpoint]):
    model = Endpoint
    sortable = {
        "last_seen": Endpoint.last_seen,
        "mac": Endpoint.mac,
        "assigned_vlan": Endpoint.assigned_vlan,
    }
    filterable = {
        "assigned_vlan": Endpoint.assigned_vlan,
        "connected": Endpoint.connected,
        "switch_id": Endpoint.switch_id,
    }


@dataclass(frozen=True, slots=True)
class AddResult:
    added: list[str]
    blocked: list[str]


@dataclass(frozen=True, slots=True)
class SwitchRow:
    device: Device
    settings: NacSwitch | None
    candidates: int
    members: int


def in_nac(row: Endpoint | None) -> bool:
    """Blocked devices are known too: they must not come back as new ones."""
    return row is not None and (row.registered or row.status is EndpointStatus.BLOCKED)


def search_clause(model: type[Endpoint] | type[NacCandidate], text: str) -> ColumnElement[bool]:
    """Part of a MAC (``3a7f``, ``5000*``, ``50*7f``), or part of an IP, name, vendor or OS."""
    needle = text.strip()
    clauses: list[ColumnElement[bool]] = []
    try:
        bare = func.replace(model.mac, ":", "")
        clauses += [bare.like(p) for p in mac_likes(needle)]
    except InvalidMac:
        pass
    if "*" not in needle and "?" not in needle:
        escaped = needle.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for column in (model.hostname, model.vendor, model.os, model.interface):
            clauses.append(func.lower(column).like(f"%{escaped}%", escape="\\"))
        clauses.append(cast(model.ip, String).like(f"%{escaped}%", escape="\\"))
        if model is Endpoint:
            clauses.append(func.lower(Endpoint.description).like(f"%{escaped}%", escape="\\"))
    if not clauses:
        raise ValidationFailed("search with hex digits and *, for example 5000* or *3a7f")
    return or_(*clauses)


class NacDeviceService:
    def __init__(self, db: Database, redis: Redis, audit: AuditService, events: EventBus) -> None:
        self._db = db
        self._redis = redis
        self._audit = audit
        self._events = events

    # --- following the switches --------------------------------------------------------------
    async def observe(self, device: Device) -> None:
        """Bring both lists in line with the stored MAC table and port states of one switch."""
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            await s.execute(
                select(Device.id).where(Device.id == device.id).with_for_update(key_share=True)
            )
            view = await _load_view(s, device.id)
            for mac in view.macs:
                entry = view.where.get(mac)
                if entry is None:
                    await _not_seen(s, view, mac)
                else:
                    await _seen(s, view, mac, entry)
            for mac in view.new:
                candidate = view.candidates[mac]
                signals = await self._signals(mac)
                apply_profile(candidate, profile(signals))
                candidate.hostname = signals.hostname or candidate.hostname
            matched = await self._apply_rules(
                s, view.rules, view.candidates, view.endpoints, view.where
            )
            await uow.commit()
        for rule, mac in matched:
            await self._audit.record(
                operation="nac.device.auto_add",
                success=True,
                ctx=RequestContext.system("nac"),
                device_id=device.id,
                result_summary=f"{mac} vlan={rule.vlan} rule={rule.name}",
            )
        if view.changed or view.new or matched:
            await self._changed(device.id)

    @staticmethod
    async def _apply_rules(
        s: AsyncSession,
        rules: Sequence[NacRule],
        candidates: dict[str, NacCandidate],
        endpoints: dict[str, Endpoint],
        where: dict[str, MacEntry],
    ) -> list[tuple[NacRule, str]]:
        matched: list[tuple[NacRule, str]] = []
        for mac, candidate in candidates.items():
            endpoint = endpoints.get(mac)
            if in_nac(endpoint) or mac not in where:
                continue
            rule = next((r for r in rules if rule_matches(r, candidate)), None)
            if rule is None:
                continue
            if endpoint is None:
                endpoint = Endpoint(mac=mac, source=EndpointSource.MANUAL)
                s.add(endpoint)
            _enroll(endpoint, candidate, rule.vlan, rule.endpoint_group, f"rule: {rule.name}")
            await s.flush()
            await s.delete(candidate)
            matched.append((rule, mac))
        return matched

    async def port_states_changed(self, device_id: uuid.UUID, interfaces: list[str]) -> None:
        """Event handler: a port that went down takes its devices off the lists at once; one that
        came up has something new on it."""
        async with UnitOfWork(self._db) as uow:
            device = await uow.session.get(Device, device_id)
            if device is None:
                return
            up = await uow.session.scalar(
                select(Interface.id)
                .where(
                    Interface.device_id == device_id,
                    Interface.name.in_(interfaces),
                    Interface.oper_up.is_(True),
                )
                .limit(1)
            )
        await self.observe(device)
        if up:
            await self.kick([device_id])

    async def kick(self, device_ids: Iterable[uuid.UUID | None]) -> None:
        """Ask the sync loop (possibly in another process) to read these switches now."""
        ids = [str(i) for i in device_ids if i is not None]
        if ids:
            await self._redis.sadd(KICKED, *ids)  # type: ignore[misc]

    async def _changed(self, device_id: uuid.UUID | None = None) -> None:
        payload = {"device_id": str(device_id)} if device_id else {}
        await self._events.emit("nac_devices_changed", **payload)

    # --- what the device is ------------------------------------------------------------------
    async def _signals(self, mac: str) -> ProfileSignals:
        raw = await self._redis.get(_FACTS.format(mac))
        facts: dict[str, Any] = json.loads(raw) if raw else {}
        return ProfileSignals(
            mac=mac,
            dhcp_prl=facts.get("dhcp_prl"),
            vendor_class=facts.get("vendor_class"),
            hostname=facts.get("hostname"),
            open_ports=frozenset(facts.get("open_ports") or ()),
            ssh_banner=facts.get("ssh_banner"),
        )

    async def remember(self, mac: str, *, ip: str | None = None, **facts: Any) -> None:
        """Keep what a device told about itself. It often speaks before a switch lists it, so the
        facts wait in Redis and are applied to whichever row the device gets."""
        mac = normalize_mac(mac)
        key = _FACTS.format(mac)
        raw = await self._redis.get(key)
        known: dict[str, Any] = json.loads(raw) if raw else {}
        known.update({k: v for k, v in facts.items() if v})
        await self._redis.set(key, json.dumps(known), ex=FACTS_TTL)
        result = profile(await self._signals(mac))
        hostname = known.get("hostname")
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            rows: list[Endpoint | NacCandidate | None] = [
                await s.scalar(select(Endpoint).where(Endpoint.mac == mac)),
                await s.scalar(select(NacCandidate).where(NacCandidate.mac == mac)),
            ]
            for row in rows:
                if row is None:
                    continue
                apply_profile(row, result)
                row.hostname = hostname or row.hostname
                row.ip = ip or row.ip
            await uow.commit()
        if any(rows):
            await self._changed()

    async def unidentified(self, device_id: uuid.UUID, limit: int = 8) -> list[tuple[str, str]]:
        """(MAC, IP) of connected devices whose operating system is not known yet."""
        found: list[tuple[str, str]] = []
        async with UnitOfWork(self._db) as uow:
            for stmt in (
                select(NacCandidate.mac, NacCandidate.ip).where(
                    NacCandidate.device_id == device_id,
                    NacCandidate.os.is_(None),
                    NacCandidate.ip.is_not(None),
                ),
                select(Endpoint.mac, Endpoint.ip).where(
                    Endpoint.switch_id == device_id,
                    Endpoint.connected,
                    Endpoint.os.is_(None),
                    Endpoint.identity_manual.is_(False),
                    Endpoint.ip.is_not(None),
                ),
            ):
                found += [(m, str(ip)) for m, ip in (await uow.session.execute(stmt)).all()]
        due: list[tuple[str, str]] = []
        for mac, ip in found:
            if len(due) == limit:
                break
            if await self._redis.set(f"nac:probe:{mac}:{ip}", "1", nx=True, ex=3600):
                due.append((mac, ip))
        return due

    async def members(self, query: ListQuery, text: str | None = None) -> Page[Endpoint]:
        """Devices in NAC, blocked ones included, on whichever switch they are."""
        async with UnitOfWork(self._db) as uow:
            repo = uow.repo(MemberRepository)
            stmt = repo.base_query().where(
                or_(Endpoint.registered, Endpoint.status == EndpointStatus.BLOCKED)
            )
            if text and text.strip():
                stmt = stmt.where(search_clause(Endpoint, text))
            return await repo.list(query, stmt)

    # --- the temporary list --------------------------------------------------------------------
    async def candidates(
        self, principal: Principal, query: ListQuery, text: str | None = None
    ) -> Page[NacCandidate]:
        async with UnitOfWork(self._db) as uow:
            repo = uow.repo(CandidateRepository)
            stmt = repo.base_query()
            if principal.group_scope:
                stmt = stmt.join(Device, Device.id == NacCandidate.device_id).where(
                    Device.group_id.in_(principal.group_scope)
                )
            if text and text.strip():
                stmt = stmt.where(search_clause(NacCandidate, text))
            return await repo.list(query, stmt)

    # --- adding to NAC ---------------------------------------------------------------------------
    async def add(
        self,
        principal: Principal | None,
        ctx: RequestContext,
        macs: list[str],
        vlan: int,
        *,
        endpoint_group: str | None = None,
        description: str | None = None,
        guest_until: datetime | None = None,
    ) -> AddResult:
        try:
            wanted = sorted({normalize_mac(m) for m in macs})
            validate_vlan_id(vlan, allow_reserved=False)
        except (InvalidMac, InvalidVlan) as exc:
            raise ValidationFailed(str(exc)) from exc
        if not wanted or len(wanted) > MAX_ADD:
            raise ValidationFailed(f"choose 1 to {MAX_ADD} devices")
        if any(is_multicast(m) for m in wanted):
            raise ValidationFailed("a multicast address is not a device")
        added: list[str] = []
        blocked: list[str] = []
        switches: set[uuid.UUID | None] = set()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            endpoints = {
                e.mac: e for e in await s.scalars(select(Endpoint).where(Endpoint.mac.in_(wanted)))
            }
            candidates = {
                c.mac: c
                for c in await s.scalars(select(NacCandidate).where(NacCandidate.mac.in_(wanted)))
            }
            for mac in wanted:
                row = endpoints.get(mac)
                if row is not None and row.status is EndpointStatus.BLOCKED:
                    blocked.append(mac)  # unblocking is a decision of its own
                    continue
                if row is None:
                    row = Endpoint(mac=mac, source=EndpointSource.MANUAL)
                    s.add(row)
                    apply_profile(row, profile(await self._signals(mac)))
                candidate = candidates.get(mac)
                _enroll(row, candidate, vlan, endpoint_group, description)
                row.guest_until = guest_until  # added by an operator, a guest becomes permanent
                if candidate is not None:
                    await s.delete(candidate)
                switches.add(row.switch_id)
                added.append(mac)
            await uow.commit()
        await self._audit.record(
            operation="nac.guest.enter" if guest_until else "nac.device.add",
            success=bool(added),
            principal=principal,
            ctx=ctx,
            result_summary=(
                f"{', '.join(added[:5])}{' ...' if len(added) > 5 else ''}"
                f" ({len(added)}) -> VLAN {vlan}"
            ),
            extra={"macs": added[:100], "vlan": vlan, "blocked": blocked[:100]},
        )
        await self.kick(switches)
        await self._changed()
        return AddResult(added, blocked)

    async def remove(self, principal: Principal, ctx: RequestContext, mac: str) -> None:
        """Take a device out of NAC. While it stays connected it is a new device again."""
        try:
            canonical = normalize_mac(mac)
        except InvalidMac as exc:
            raise ValidationFailed(str(exc)) from exc
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.scalar(select(Endpoint).where(Endpoint.mac == canonical))
            if row is None or not in_nac(row):
                raise NotFound("Device is not in NAC")
            if row.status is EndpointStatus.BLOCKED:
                raise Conflict("unblock the device before removing it from NAC")
            switch = await uow.session.get(Device, row.switch_id) if row.switch_id else None
            await _release(uow.session, row)
            await uow.commit()
        await self._audit.record(
            operation="nac.device.remove",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=canonical,
        )
        if switch is not None:
            await self.observe(switch)
            await self.kick([switch.id])
        await self._changed()

    async def expire_guests(self) -> int:
        """Guests whose time is over are new, unknown devices again."""
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            rows = list(
                await s.scalars(
                    select(Endpoint)
                    .where(Endpoint.guest_until <= datetime.now(UTC))
                    .with_for_update(skip_locked=True)
                )
            )
            if not rows:
                return 0
            macs = [r.mac for r in rows]
            switches = list(
                await s.scalars(
                    select(Device).where(Device.id.in_({r.switch_id for r in rows if r.switch_id}))
                )
            )
            for row in rows:
                if row.status is EndpointStatus.BLOCKED:
                    row.guest_until = None  # stays blocked, whoever it was
                else:
                    await _release(s, row)
            await uow.commit()
        await self._audit.record(
            operation="nac.guest.expired",
            success=True,
            ctx=RequestContext.system("nac"),
            result_summary=f"{', '.join(macs[:5])} ({len(macs)})",
        )
        for switch in switches:
            await self.observe(switch)
        await self.kick(d.id for d in switches)
        await self._changed()
        return len(macs)

    # --- automatic rules -----------------------------------------------------------------------
    async def rules(self) -> list[NacRule]:
        async with UnitOfWork(self._db) as uow:
            return list(await uow.session.scalars(select(NacRule).order_by(NacRule.name)))

    async def save_rule(
        self,
        principal: Principal,
        ctx: RequestContext,
        values: dict[str, Any],
        rule_id: uuid.UUID | None = None,
    ) -> NacRule:
        pattern = values.get("mac_pattern")
        try:
            validate_vlan_id(values["vlan"], allow_reserved=False)
            if pattern:
                mac_likes(pattern)
        except (InvalidMac, InvalidVlan) as exc:
            raise ValidationFailed(str(exc)) from exc
        digits = sum(c.isalnum() for c in pattern or "")
        if not (digits >= 2 or values.get("vendor") or values.get("os")):
            raise ValidationFailed("a rule needs 2 or more MAC digits, a vendor or an OS")
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            clash = await s.scalar(select(NacRule).where(NacRule.name == values["name"]))
            if clash is not None and clash.id != rule_id:
                raise Conflict("a rule with this name exists")
            if rule_id is None:
                row = NacRule(**values)
                s.add(row)
            else:
                found = await s.get(NacRule, rule_id)
                if found is None:
                    raise NotFound("Rule not found")
                row = found
                for key, value in values.items():
                    setattr(row, key, value)
            await uow.commit()
            await s.refresh(row)
            devices = list(
                await s.scalars(
                    select(Device).where(Device.id.in_(select(NacCandidate.device_id).distinct()))
                )
            )
        await self._audit.record(
            operation="nac.rule.save",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=row.name,
            extra=values,
        )
        for device in devices:  # devices that wait already are covered as well
            await self.observe(device)
        await self.kick(d.id for d in devices)
        return row

    async def delete_rule(
        self, principal: Principal, ctx: RequestContext, rule_id: uuid.UUID
    ) -> None:
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.get(NacRule, rule_id)
            if row is None:
                raise NotFound("Rule not found")
            name = row.name
            await uow.session.delete(row)
            await uow.commit()
        await self._audit.record(
            operation="nac.rule.delete",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=name,
        )

    # --- settings per switch -------------------------------------------------------------------
    async def switches(self, principal: Principal) -> list[SwitchRow]:
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            stmt = select(Device, NacSwitch).outerjoin(NacSwitch, NacSwitch.device_id == Device.id)
            if principal.group_scope:
                stmt = stmt.where(Device.group_id.in_(principal.group_scope))
            rows = (await s.execute(stmt.order_by(Device.hostname))).all()
            waiting: dict[Any, int] = {}
            for key, count in await s.execute(
                select(NacCandidate.device_id, func.count()).group_by(NacCandidate.device_id)
            ):
                waiting[key] = count
            members: dict[Any, int] = {}
            for switch_id, count in await s.execute(
                select(Endpoint.switch_id, func.count())
                .where(Endpoint.connected, Endpoint.registered)
                .group_by(Endpoint.switch_id)
            ):
                members[switch_id] = count
        return [SwitchRow(d, n, waiting.get(d.id, 0), members.get(d.id, 0)) for d, n in rows]

    async def configure_switch(
        self,
        principal: Principal,
        ctx: RequestContext,
        device_id: uuid.UUID,
        values: dict[str, Any],
    ) -> None:
        vlan = values.get("isolation_vlan")
        async with UnitOfWork(self._db) as uow:
            device = await uow.session.get(Device, device_id)
            if device is None or not principal.in_scope(device.group_id):
                raise NotFound("Device not found")
            if vlan is not None:
                try:
                    validate_vlan_id(vlan, allow_reserved=False)
                except InvalidVlan as exc:
                    raise ValidationFailed(str(exc)) from exc
                if vlan == device.mgmt_vlan:
                    raise ValidationFailed("the management VLAN cannot hold unknown devices")
            row = await uow.session.get(NacSwitch, device_id)
            if row is None:
                row = NacSwitch(device_id=device_id, enabled=False)
                uow.session.add(row)
            isolating = row.enabled and row.isolation_vlan is not None
            for key, value in values.items():
                setattr(row, key, value)
            if not (row.enabled and row.isolation_vlan is not None):
                row.isolation_since = None
            elif not isolating:
                row.isolation_since = datetime.now(UTC)
            row.last_error = None
            await uow.commit()
        await self._audit.record(
            operation="nac.switch.configure",
            success=True,
            principal=principal,
            ctx=ctx,
            device_id=device_id,
            result_summary=f"enabled={values.get('enabled')} isolation_vlan={vlan}",
            extra=values,
        )
        await self.kick([device_id])
        await self._changed(device_id)


def rule_matches(rule: NacRule, device: NacCandidate) -> bool:
    if rule.mac_pattern and not mac_matches(device.mac, rule.mac_pattern):
        return False
    if rule.vendor and rule.vendor.lower() not in (device.vendor or "").lower():
        return False
    return not rule.os or rule.os.lower() == (device.os or "").lower()


def apply_profile(row: Endpoint | NacCandidate, result: Profile) -> None:
    row.vendor = result.vendor or row.vendor
    if isinstance(row, Endpoint):
        if row.identity_manual:
            return
        row.profile_confidence = max(row.profile_confidence or 0.0, result.confidence)
    row.device_type = result.device_type or row.device_type
    row.os = result.os or row.os
    row.profile_reasons = result.reasons


async def _release(s: AsyncSession, row: Endpoint) -> None:
    if row.source is EndpointSource.MANUAL:
        await s.delete(row)
        return
    # RADIUS knows it as well and keeps its history
    row.registered, row.assigned_vlan = False, None
    row.status, row.endpoint_group = EndpointStatus.UNKNOWN, None
    row.enforce_state = row.enforce_message = None
    row.guest_until = None


def _enroll(
    row: Endpoint,
    candidate: NacCandidate | None,
    vlan: int,
    group: str | None,
    description: str | None,
) -> None:
    row.registered, row.assigned_vlan = True, vlan
    row.status = EndpointStatus.AUTHORIZED
    row.endpoint_group = group or row.endpoint_group
    row.description = description or row.description
    row.enforce_state = row.enforce_message = None
    if candidate is None:
        return
    row.switch_id, row.interface = candidate.device_id, candidate.interface
    row.connected, row.vlan, row.last_seen = True, candidate.vlan, candidate.last_seen
    row.ip = candidate.ip or row.ip
    row.hostname = candidate.hostname or row.hostname
    row.vendor = candidate.vendor or row.vendor
    if not row.identity_manual:
        row.device_type = candidate.device_type or row.device_type
        row.os = candidate.os or row.os
        row.profile_reasons = candidate.profile_reasons or row.profile_reasons or []


@dataclass(slots=True)
class _View:
    """What the database knows about the devices of one switch while it is being observed."""

    device_id: uuid.UUID
    now: datetime
    macs: set[str]
    where: dict[str, MacEntry]
    endpoints: dict[str, Endpoint]
    candidates: dict[str, NacCandidate]
    rules: list[NacRule]
    ips: dict[str, str]
    ports: dict[str, bool | None]
    newest: dict[str, datetime] = field(default_factory=dict)  # last arrival on each port
    new: list[str] = field(default_factory=list)
    changed: bool = False

    def gone(self, interface: str | None, last_seen: datetime) -> bool:
        """Unplugged, rather than merely silent: its port is down, or something else came."""
        if not interface or not self.ports.get(interface):
            return True
        replaced = self.newest.get(interface)
        return self.now - last_seen > QUIET_LIMIT or (replaced is not None and replaced > last_seen)


async def _load_view(s: AsyncSession, device_id: uuid.UUID) -> _View:
    macs: set[str] = set()
    for stmt in (
        select(MacEntry.mac).where(MacEntry.device_id == device_id, MacEntry.is_edge),
        select(NacCandidate.mac).where(NacCandidate.device_id == device_id),
        select(Endpoint.mac).where(Endpoint.switch_id == device_id, Endpoint.connected),
    ):
        macs |= set(await s.scalars(stmt))
    macs = {m for m in macs if not is_multicast(m)}
    where = await _locate(s, macs) if macs else {}
    known = await s.scalars(select(Endpoint).where(Endpoint.mac.in_(macs)))
    waiting = await s.scalars(select(NacCandidate).where(NacCandidate.mac.in_(macs)))
    ports = await s.scalars(select(Interface).where(Interface.device_id == device_id))
    view = _View(
        device_id=device_id,
        now=datetime.now(UTC),
        macs=macs,
        where=where,
        endpoints={e.mac: e for e in known},
        candidates={c.mac: c for c in waiting},
        rules=list(await s.scalars(select(NacRule).where(NacRule.enabled).order_by(NacRule.name))),
        ips=await _addresses(s, macs),
        ports={i.name: i.oper_up for i in ports},
    )
    for entry in where.values():
        if entry.device_id == device_id and entry.interface:
            first = view.newest.get(entry.interface, entry.first_seen)
            view.newest[entry.interface] = max(first, entry.first_seen)
    return view


async def _not_seen(s: AsyncSession, view: _View, mac: str) -> None:
    endpoint, candidate = view.endpoints.get(mac), view.candidates.get(mac)
    if (
        endpoint is not None
        and endpoint.connected
        and endpoint.switch_id == view.device_id
        and view.gone(endpoint.interface, endpoint.last_seen)
    ):
        endpoint.connected, view.changed = False, True
    if candidate is None or candidate.device_id != view.device_id:
        return
    if in_nac(endpoint) or view.gone(candidate.interface, candidate.last_seen):
        await s.delete(candidate)
        view.changed = True


async def _seen(s: AsyncSession, view: _View, mac: str, entry: MacEntry) -> None:
    endpoint, candidate = view.endpoints.get(mac), view.candidates.get(mac)
    port = entry.interface or ""
    if endpoint is not None:
        before = (endpoint.switch_id, endpoint.interface, endpoint.connected)
        view.changed |= before != (entry.device_id, port, True)
        endpoint.switch_id, endpoint.interface = entry.device_id, port
        endpoint.connected, endpoint.vlan = True, entry.vlan
        endpoint.last_seen = max(endpoint.last_seen, entry.last_seen)
        endpoint.ip = view.ips.get(mac) or endpoint.ip
    if in_nac(endpoint):
        if candidate is not None:
            await s.delete(candidate)
            view.changed = True
        return
    if candidate is None:
        candidate = NacCandidate(
            mac=mac, device_id=entry.device_id, interface=port, first_seen=view.now
        )
        s.add(candidate)
        view.new.append(mac)
        view.candidates[mac] = candidate
    elif (candidate.device_id, candidate.interface) != (entry.device_id, port):
        # Another port is a new arrival: isolation applies to it again.
        candidate.device_id, candidate.interface = entry.device_id, port
        candidate.first_seen = view.now
        candidate.enforce_state = candidate.enforce_message = None
        view.changed = True
    candidate.vlan, candidate.last_seen = entry.vlan, entry.last_seen
    candidate.ip = view.ips.get(mac) or candidate.ip


async def _locate(s: AsyncSession, macs: set[str]) -> dict[str, MacEntry]:
    """The port each device is plugged into. Every switch on the way sees a MAC, so ports that
    lead to another switch are left out: trunks, uplinks and ports where a switch we manage is
    seen. Of the rest the port with the fewest addresses is the closest one."""
    rows = list(
        await s.scalars(
            select(MacEntry).where(
                MacEntry.mac.in_(macs), MacEntry.is_edge, MacEntry.interface.is_not(None)
            )
        )
    )
    if not rows:
        return {}
    devices = {r.device_id for r in rows}
    ours = select(Interface.mac).where(Interface.mac.is_not(None))
    own = set(await s.scalars(ours))
    crowd: dict[Port, set[str]] = defaultdict(set)
    for device_id, interface, mac in (
        await s.execute(
            select(MacEntry.device_id, MacEntry.interface, MacEntry.mac).where(
                MacEntry.device_id.in_(devices), MacEntry.interface.is_not(None)
            )
        )
    ).all():
        crowd[(device_id, interface or "")].add(mac)
    closed = {port for port, seen in crowd.items() if seen & own}
    for device_id, name, link_type, uplink, up in (
        await s.execute(
            select(
                Interface.device_id,
                Interface.name,
                Interface.link_type,
                Interface.is_uplink,
                Interface.oper_up,
            ).where(Interface.device_id.in_(devices))
        )
    ).all():
        if link_type == "trunk" or uplink or not up:
            closed.add((device_id, name))
    online = set(
        await s.scalars(
            select(Device.id).where(Device.id.in_(devices), Device.status == DeviceStatus.ONLINE)
        )
    )
    best: dict[str, tuple[tuple[bool, int, float], MacEntry]] = {}
    for row in rows:
        port = (row.device_id, row.interface or "")
        if port in closed or row.mac in own:
            continue
        rank = (row.device_id not in online, len(crowd[port]), -row.first_seen.timestamp())
        if row.mac not in best or rank < best[row.mac][0]:
            best[row.mac] = (rank, row)
    return {mac: row for mac, (_, row) in best.items()}


async def _addresses(s: AsyncSession, macs: set[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for model in (ArpEntry, DhcpBinding):  # a lease is the better evidence, so it comes last
        for mac, ip in (
            await s.execute(
                select(model.mac, model.ip).where(model.mac.in_(macs)).order_by(model.last_seen)
            )
        ).all():
            found[mac] = str(ip)
    return found
