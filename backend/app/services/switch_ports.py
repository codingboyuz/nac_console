"""The "Switch ports" page: groups of switches, their ports and what is plugged into each."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import delete, or_, select

from app.core.database import Database
from app.core.exceptions import Conflict, NotFound, ValidationFailed
from app.domain.identity import Principal, RequestContext
from app.models.device import Device, SwitchGroup, SwitchGroupMember
from app.models.nac import Endpoint, EndpointStatus, NacCandidate, NacSwitch
from app.models.network_state import Interface, MacEntry
from app.repositories.uow import UnitOfWork
from app.services.audit_service import AuditService


@dataclass(slots=True)
class PortView:
    interface: Interface
    devices: list[Endpoint | NacCandidate] = field(default_factory=list)
    mac_count: int = 0


@dataclass(slots=True)
class SwitchView:
    device: Device
    nac_enabled: bool
    ports: list[PortView]


@dataclass(frozen=True, slots=True)
class GroupView:
    group: SwitchGroup
    device_ids: list[uuid.UUID]


class SwitchPortService:
    def __init__(self, db: Database, audit: AuditService) -> None:
        self._db = db
        self._audit = audit

    async def groups(self, principal: Principal) -> list[GroupView]:
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            groups = list(await s.scalars(select(SwitchGroup).order_by(SwitchGroup.name)))
            stmt = select(SwitchGroupMember.group_id, Device.id).join(
                Device, Device.id == SwitchGroupMember.device_id
            )
            if principal.group_scope:
                stmt = stmt.where(Device.group_id.in_(principal.group_scope))
            members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
            for group_id, device_id in (await s.execute(stmt.order_by(Device.hostname))).all():
                members[group_id].append(device_id)
        return [GroupView(g, members[g.id]) for g in groups]

    async def save_group(
        self,
        principal: Principal,
        ctx: RequestContext,
        name: str,
        description: str | None,
        device_ids: list[uuid.UUID],
        group_id: uuid.UUID | None = None,
    ) -> GroupView:
        wanted = set(device_ids)
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            clash = await s.scalar(select(SwitchGroup).where(SwitchGroup.name == name))
            if clash is not None and clash.id != group_id:
                raise Conflict("a group with this name exists")
            devices = list(await s.scalars(select(Device).where(Device.id.in_(wanted))))
            visible = {d.id for d in devices if principal.in_scope(d.group_id)}
            if visible != wanted:
                raise ValidationFailed("a chosen switch does not exist")
            if group_id is None:
                group = SwitchGroup(name=name, description=description)
                s.add(group)
                await s.flush()
            else:
                found = await s.get(SwitchGroup, group_id)
                if found is None:
                    raise NotFound("Group not found")
                group = found
                group.name, group.description = name, description
                stale = delete(SwitchGroupMember).where(SwitchGroupMember.group_id == group_id)
                if principal.group_scope:  # members this user cannot see stay
                    stale = stale.where(
                        SwitchGroupMember.device_id.in_(
                            select(Device.id).where(Device.group_id.in_(principal.group_scope))
                        )
                    )
                await s.execute(stale)
            s.add_all(SwitchGroupMember(group_id=group.id, device_id=d) for d in wanted)
            await uow.commit()
            await s.refresh(group)
        await self._audit.record(
            operation="switch_group.save",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=f"{name}: {len(wanted)} switch(es)",
        )
        return GroupView(group, sorted(wanted, key=str))

    async def delete_group(
        self, principal: Principal, ctx: RequestContext, group_id: uuid.UUID
    ) -> None:
        async with UnitOfWork(self._db) as uow:
            group = await uow.session.get(SwitchGroup, group_id)
            if group is None:
                raise NotFound("Group not found")
            name = group.name
            await uow.session.execute(
                delete(SwitchGroupMember).where(SwitchGroupMember.group_id == group_id)
            )
            await uow.session.delete(group)
            await uow.commit()
        await self._audit.record(
            operation="switch_group.delete",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=name,
        )

    async def overview(
        self, principal: Principal, group_id: uuid.UUID | None = None
    ) -> list[SwitchView]:
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            stmt = select(Device).order_by(Device.hostname)
            if principal.group_scope:
                stmt = stmt.where(Device.group_id.in_(principal.group_scope))
            if group_id is not None:
                if await s.get(SwitchGroup, group_id) is None:
                    raise NotFound("Group not found")
                stmt = stmt.where(
                    Device.id.in_(
                        select(SwitchGroupMember.device_id).where(
                            SwitchGroupMember.group_id == group_id
                        )
                    )
                )
            devices = list(await s.scalars(stmt))
            ids = [d.id for d in devices]
            interfaces = list(
                await s.scalars(select(Interface).where(Interface.device_id.in_(ids)))
            )
            enabled = set(
                await s.scalars(
                    select(NacSwitch.device_id).where(
                        NacSwitch.enabled, NacSwitch.device_id.in_(ids)
                    )
                )
            )
            on_port: dict[tuple[uuid.UUID | None, str | None], list[Endpoint | NacCandidate]] = (
                defaultdict(list)
            )
            for member in await s.scalars(
                select(Endpoint).where(
                    Endpoint.switch_id.in_(ids),
                    Endpoint.connected,
                    or_(Endpoint.registered, Endpoint.status == EndpointStatus.BLOCKED),
                )
            ):
                on_port[(member.switch_id, member.interface)].append(member)
            for stranger in await s.scalars(
                select(NacCandidate).where(NacCandidate.device_id.in_(ids))
            ):
                on_port[(stranger.device_id, stranger.interface)].append(stranger)
            counts: dict[tuple[uuid.UUID, str | None], set[str]] = defaultdict(set)
            for device_id, interface, mac in (
                await s.execute(
                    select(MacEntry.device_id, MacEntry.interface, MacEntry.mac).where(
                        MacEntry.device_id.in_(ids)
                    )
                )
            ).all():
                counts[(device_id, interface)].add(mac)
        ports: dict[uuid.UUID, list[PortView]] = defaultdict(list)
        for i in interfaces:
            key = (i.device_id, i.name)
            ports[i.device_id].append(PortView(i, on_port.get(key, []), len(counts.get(key, ()))))
        return [SwitchView(d, d.id in enabled, ports[d.id]) for d in devices]
