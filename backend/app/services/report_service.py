"""Ready-made reports. Every report is a table: column keys and rows, limited to the switches the
user may see. The console translates the keys and writes the CSV."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select

from app.core.database import Database
from app.core.exceptions import Forbidden, NotFound
from app.core.rbac import Permission
from app.domain.identity import Principal
from app.models.audit import AuditLog
from app.models.backup import Backup
from app.models.device import Device
from app.models.monitoring import Alert
from app.models.nac import Endpoint
from app.models.network_state import Interface
from app.repositories.uow import UnitOfWork

MAX_ROWS = 5000
_DOWN = ("device_offline",)


@dataclass(frozen=True, slots=True)
class Period:
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class Report:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


type _Rows = list[list[Any]]


class ReportService:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._reports: dict[
            str,
            tuple[
                list[str],
                Permission,
                Callable[[UnitOfWork, dict[uuid.UUID, Device], Period, bool], Awaitable[_Rows]],
            ],
        ] = {
            "inventory": (
                ["switch", "ip", "vendor", "model", "version", "status", "last_seen"],
                Permission.DEVICES_READ,
                self._inventory,
            ),
            "ports": (
                ["switch", "ports", "ports_up", "ports_down", "ports_disabled", "used_percent"],
                Permission.DEVICES_READ,
                self._ports,
            ),
            "endpoints": (
                ["mac", "name", "ip", "type", "os", "vendor", "switch", "port", "vlan", "status"],
                Permission.NAC_READ,
                self._endpoints,
            ),
            "outages": (
                ["switch", "outages", "down_minutes", "availability_percent"],
                Permission.ALERTS_READ,
                self._outages,
            ),
            "changes": (
                ["time", "user", "switch", "operation", "success", "result"],
                Permission.AUDIT_READ,
                self._changes,
            ),
            "backups": (
                ["switch", "last_backup", "last_result", "versions", "known_good"],
                Permission.BACKUPS_READ,
                self._backups,
            ),
        }

    async def run(self, principal: Principal, kind: str, period: Period) -> Report:
        found = self._reports.get(kind)
        if found is None:
            raise NotFound("unknown report")
        columns, permission, make = found
        if not principal.can(permission):
            raise Forbidden("your role may not see this report")
        async with UnitOfWork(self._db) as uow:
            stmt = select(Device).order_by(Device.hostname)
            if principal.group_scope:
                stmt = stmt.where(Device.group_id.in_(principal.group_scope))
            devices = {d.id: d for d in await uow.session.scalars(stmt)}
            rows = await make(uow, devices, period, bool(principal.group_scope))
        return Report(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)

    async def _inventory(
        self, _: UnitOfWork, devices: dict[uuid.UUID, Device], __: Period, ___: bool
    ) -> _Rows:
        return [
            [
                d.hostname,
                d.mgmt_ip,
                d.vendor,
                d.model,
                d.vrp_version,
                d.status.value,
                d.last_seen,
            ]
            for d in devices.values()
        ]

    async def _ports(
        self, uow: UnitOfWork, devices: dict[uuid.UUID, Device], _: Period, __: bool
    ) -> _Rows:
        counts: dict[uuid.UUID, list[int]] = {d: [0, 0, 0] for d in devices}
        stmt = select(Interface).where(Interface.device_id.in_(devices))
        for i in await uow.session.scalars(stmt):
            if "Ethernet" not in i.name or "." in i.name or i.name.startswith("MEth"):
                continue  # physical ports only
            counts[i.device_id][0 if i.oper_up else 2 if i.admin_up is False else 1] += 1
        rows: _Rows = []
        for device_id, (up, down, off) in counts.items():
            total = up + down + off
            used = round(100 * up / total) if total else None
            rows.append([devices[device_id].hostname, total, up, down, off, used])
        return rows

    async def _endpoints(
        self, uow: UnitOfWork, devices: dict[uuid.UUID, Device], _: Period, scoped: bool
    ) -> _Rows:
        stmt = select(Endpoint).order_by(Endpoint.mac).limit(MAX_ROWS + 1)
        if scoped:
            stmt = stmt.where(Endpoint.switch_id.in_(devices))
        return [
            [
                e.mac,
                e.hostname,
                e.ip,
                e.device_type,
                e.os,
                e.vendor,
                _name(devices, e.switch_id),
                e.interface,
                e.vlan,
                e.status.value,
            ]
            for e in await uow.session.scalars(stmt)
        ]

    async def _outages(
        self, uow: UnitOfWork, devices: dict[uuid.UUID, Device], period: Period, _: bool
    ) -> _Rows:
        stmt = select(Alert).where(
            Alert.alert_type.in_(_DOWN),
            Alert.device_id.in_(devices),
            Alert.first_seen < period.end,
            or_(Alert.resolved_at.is_(None), Alert.resolved_at > period.start),
        )
        spans: dict[uuid.UUID, list[tuple[datetime, datetime]]] = {d: [] for d in devices}
        for a in await uow.session.scalars(stmt):
            if a.device_id is not None:
                end = min(a.resolved_at or period.end, period.end)
                spans[a.device_id].append((max(a.first_seen, period.start), end))
        rows: _Rows = []
        for device_id, device in devices.items():
            # A switch added in the middle of the period was not "available" before that.
            start = max(period.start, device.created_at)
            whole = (period.end - start).total_seconds()
            down = covered(spans[device_id])
            share = round(100 * max(0.0, 1 - down / whole), 2) if whole > 0 else None
            rows.append([device.hostname, len(spans[device_id]), round(down / 60), share])
        return sorted(rows, key=lambda r: (-r[2], r[0]))

    async def _changes(
        self, uow: UnitOfWork, devices: dict[uuid.UUID, Device], period: Period, scoped: bool
    ) -> _Rows:
        stmt = (
            select(AuditLog)
            .where(
                AuditLog.timestamp >= period.start,
                AuditLog.timestamp < period.end,
                or_(
                    AuditLog.operation.like("change:%"),
                    AuditLog.operation.like("nac.%"),
                    AuditLog.operation.like("backup.restore%"),
                    AuditLog.operation.like("settings.%"),
                ),
            )
            .order_by(AuditLog.timestamp.desc())
            .limit(MAX_ROWS + 1)
        )
        if scoped:
            stmt = stmt.where(AuditLog.device_id.in_(devices))
        return [
            [
                a.timestamp,
                a.username,
                _name(devices, a.device_id),
                a.operation,
                a.success,
                a.result_summary or a.reason,
            ]
            for a in await uow.session.scalars(stmt)
        ]

    async def _backups(
        self, uow: UnitOfWork, devices: dict[uuid.UUID, Device], _: Period, __: bool
    ) -> _Rows:
        s = uow.session
        good = and_(Backup.status == "SUCCESS", Backup.device_id.in_(devices))
        stats = {
            row[0]: row[1:]
            for row in await s.execute(
                select(
                    Backup.device_id,
                    func.max(Backup.created_at),
                    func.count(),
                    func.count().filter(Backup.known_good.is_(True)),
                )
                .where(good)
                .group_by(Backup.device_id)
            )
        }
        newest = (
            select(Backup.device_id, func.max(Backup.created_at).label("at"))
            .where(Backup.device_id.in_(devices))
            .group_by(Backup.device_id)
            .subquery()
        )
        last = {
            row[0]: row[1]
            for row in await s.execute(
                select(Backup.device_id, Backup.status).join(
                    newest,
                    and_(Backup.device_id == newest.c.device_id, Backup.created_at == newest.c.at),
                )
            )
        }
        rows: _Rows = []
        for device_id, device in devices.items():
            at, versions, known = stats.get(device_id, (None, 0, 0))
            rows.append([device.hostname, at, last.get(device_id), versions, known > 0])
        return rows


def _name(devices: dict[uuid.UUID, Device], device_id: uuid.UUID | None) -> str | None:
    device = devices.get(device_id) if device_id else None
    return device.hostname if device else None


def covered(spans: list[tuple[datetime, datetime]]) -> float:
    """Seconds covered by the spans; overlapping ones count once."""
    total = 0.0
    last: datetime | None = None
    for start, end in sorted(spans):
        begin = start if last is None else max(start, last)
        if end > begin:
            total += (end - begin).total_seconds()
            last = end
    return total
