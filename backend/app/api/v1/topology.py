"""Network map."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import Services, require
from app.core.rbac import Permission
from app.domain.identity import Principal
from app.schemas.common import ERROR_RESPONSES, ApiModel

router = APIRouter(prefix="/topology", tags=["topology"], responses=ERROR_RESPONSES)


class MapNodeOut(ApiModel):
    id: str
    name: str
    ip: str | None
    managed: bool
    device_id: uuid.UUID | None = None
    status: str | None = None
    vendor: str | None = None
    model: str | None = None
    endpoints: int = 0


class MapLinkOut(ApiModel):
    a: str
    b: str
    a_port: str | None
    b_port: str | None
    up: bool | None
    protocols: list[str]


class TopologyOut(ApiModel):
    nodes: list[MapNodeOut]
    links: list[MapLinkOut]
    updated_at: datetime | None


@router.get("", response_model=TopologyOut, summary="Switches, their neighbours and the links")
async def topology(
    services: Services, actor: Annotated[Principal, Depends(require(Permission.DEVICES_READ))]
) -> TopologyOut:
    view = await services.topology.view(actor)
    nodes = [
        MapNodeOut(
            id=str(d.id),
            name=d.hostname,
            ip=d.mgmt_ip,
            managed=True,
            device_id=d.id,
            status=d.status.value,
            vendor=d.vendor,
            model=d.model,
            endpoints=count,
        )
        for d, count in view.devices
    ]
    nodes += [
        MapNodeOut(id=x.id, name=x.name, ip=x.ip, managed=False, model=x.platform)
        for x in view.strangers
    ]
    links = [
        MapLinkOut(
            a=c.a, b=c.b, a_port=c.a_port, b_port=c.b_port, up=up, protocols=sorted(c.protocols)
        )
        for c, up in view.cables
    ]
    return TopologyOut(nodes=nodes, links=links, updated_at=view.updated_at)


@router.post("/refresh", status_code=status.HTTP_202_ACCEPTED, summary="Ask the switches again now")
async def refresh(
    services: Services, actor: Annotated[Principal, Depends(require(Permission.DEVICE_SHOW))]
) -> None:
    view = await services.topology.view(actor)
    await services.nac_sync.refresh_addresses([d.id for d, _ in view.devices])
