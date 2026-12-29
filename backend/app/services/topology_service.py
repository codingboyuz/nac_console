"""Stores what switches say about their neighbours and draws the map from it."""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select

from app.core.database import Database
from app.domain.identity import Principal
from app.domain.topology import Cable, Node, Report, Stranger, build
from app.models.device import Device
from app.models.nac import Endpoint, NacCandidate
from app.models.network_state import Interface, MacEntry, Neighbor
from app.network.parsers.neighbors import parse_neighbors
from app.repositories.uow import UnitOfWork


@dataclass(frozen=True, slots=True)
class MapView:
    devices: list[tuple[Device, int]]  # with the number of end devices on it
    strangers: list[Stranger]
    cables: list[tuple[Cable, bool | None]]  # with the state of the link, if known
    updated_at: datetime | None


class TopologyService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def store(self, device: Device, lldp: str | None, cdp: str | None) -> int:
        now = datetime.now(UTC)
        found = [*parse_neighbors(lldp, "lldp"), *parse_neighbors(cdp, "cdp")]
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            await s.execute(
                select(Device.id).where(Device.id == device.id).with_for_update(key_share=True)
            )
            await s.execute(delete(Neighbor).where(Neighbor.device_id == device.id))
            s.add_all(
                Neighbor(
                    device_id=device.id,
                    protocol=n.protocol,
                    interface=n.local_interface,
                    name=n.name,
                    remote_port=n.port,
                    mgmt_ip=n.mgmt_ip,
                    mac=n.chassis_mac,
                    platform=n.platform,
                    last_seen=now,
                )
                for n in found
            )
            await uow.commit()
        return len(found)

    async def view(self, principal: Principal) -> MapView:
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            stmt = select(Device).order_by(Device.hostname)
            if principal.group_scope:
                stmt = stmt.where(Device.group_id.in_(principal.group_scope))
            devices = list(await s.scalars(stmt))
            ids = [d.id for d in devices]
            interfaces = list(
                await s.scalars(select(Interface).where(Interface.device_id.in_(ids)))
            )
            neighbors = list(await s.scalars(select(Neighbor).where(Neighbor.device_id.in_(ids))))
            macs: dict[uuid.UUID, set[str]] = {d.id: set() for d in devices}
            for i in interfaces:
                if i.mac:
                    macs[i.device_id].add(i.mac)
            own = {m for group in macs.values() for m in group}
            sightings = (
                await s.execute(
                    select(MacEntry.device_id, MacEntry.interface, MacEntry.mac).where(
                        MacEntry.device_id.in_(ids),
                        MacEntry.interface.is_not(None),
                        MacEntry.mac.in_(own),
                    )
                )
            ).all()
            attached: Counter[uuid.UUID | None] = Counter()
            for owner, model, extra in (
                (Endpoint.switch_id, Endpoint, or_(Endpoint.registered, Endpoint.connected)),
                (NacCandidate.device_id, NacCandidate, NacCandidate.mac.is_not(None)),
            ):
                stmt_count = select(owner, func.count(func.distinct(model.mac))).where(
                    owner.in_(ids), extra
                )
                if model is Endpoint:
                    stmt_count = stmt_count.where(
                        Endpoint.connected, Endpoint.mac.not_in(select(NacCandidate.mac))
                    )
                for key, count in (await s.execute(stmt_count.group_by(owner))).all():
                    attached[key] += count
        topology = build(
            [Node(str(d.id), d.hostname, d.mgmt_ip, frozenset(macs[d.id])) for d in devices],
            [
                Report(
                    str(n.device_id),
                    n.protocol,
                    n.interface,
                    n.name,
                    n.remote_port,
                    n.mgmt_ip,
                    n.mac,
                    n.platform,
                )
                for n in neighbors
            ],
            [(str(d), port or "", mac) for d, port, mac in sightings],
        )
        up = {(str(i.device_id), i.name): i.oper_up for i in interfaces}

        def state(c: Cable) -> bool | None:
            ends = [up.get((c.a, c.a_port or "")), up.get((c.b, c.b_port or ""))]
            known = [e for e in ends if e is not None]
            return all(known) if known else None

        return MapView(
            devices=[(d, attached[d.id]) for d in devices],
            strangers=topology.strangers,
            cables=[(c, state(c)) for c in topology.cables],
            updated_at=max((n.last_seen for n in neighbors), default=None),
        )
