"""Devices in NAC, the temporary list of new ones, per-switch settings, rules, switch ports."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Ctx, Paging, Services, require
from app.core.rbac import Permission
from app.domain.identity import Principal
from app.models.nac import Endpoint, EndpointStatus
from app.repositories.base import ListQuery
from app.schemas.common import ERROR_RESPONSES, PageResponse, page_of
from app.schemas.nac import EndpointOut
from app.schemas.nac_devices import (
    CandidateOut,
    NacAddIn,
    NacAddOut,
    NacRuleIn,
    NacRuleOut,
    NacSwitchIn,
    NacSwitchOut,
    PortDeviceOut,
    SwitchGroupIn,
    SwitchGroupOut,
    SwitchPortOut,
    SwitchPortsOut,
)
from app.services.nac_devices import SwitchRow
from app.services.switch_ports import GroupView, PortView

router = APIRouter(prefix="/nac", tags=["nac"], responses=ERROR_RESPONSES)
ports_router = APIRouter(tags=["switch-ports"], responses=ERROR_RESPONSES)
Read = Annotated[Principal, Depends(require(Permission.NAC_READ))]
Write = Annotated[Principal, Depends(require(Permission.NAC_WRITE))]
PolicyWrite = Annotated[Principal, Depends(require(Permission.NAC_POLICY_WRITE))]
DevicesRead = Annotated[Principal, Depends(require(Permission.DEVICES_READ))]
DevicesWrite = Annotated[Principal, Depends(require(Permission.DEVICES_WRITE))]
Search = Annotated[str | None, Query(max_length=64, description="Part of a MAC: 3a7f, 5000*")]


@router.get("/devices", response_model=PageResponse[EndpointOut], summary="Devices added to NAC")
async def members(
    services: Services,
    actor: Read,
    paging: Paging,
    q: Search = None,
    vlan: Annotated[int | None, Query(ge=1, le=4094)] = None,
    connected: bool | None = None,
    switch_id: uuid.UUID | None = None,
) -> PageResponse[EndpointOut]:
    query = ListQuery(
        paging.limit,
        paging.offset,
        paging.sort or "-last_seen",
        {"assigned_vlan": vlan, "connected": connected, "switch_id": switch_id},
    )
    return page_of(await services.nac_devices.members(query, q), EndpointOut)


@router.post("/devices", response_model=NacAddOut, summary="Add devices to NAC")
async def add(body: NacAddIn, services: Services, ctx: Ctx, actor: Write) -> NacAddOut:
    result = await services.nac_devices.add(
        actor,
        ctx,
        body.macs,
        body.vlan,
        endpoint_group=body.endpoint_group,
        description=body.description,
    )
    return NacAddOut(added=result.added, blocked=result.blocked)


@router.delete("/devices/{mac}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(mac: str, services: Services, ctx: Ctx, actor: Write) -> None:
    await services.nac_devices.remove(actor, ctx, mac)


@router.get(
    "/candidates",
    response_model=PageResponse[CandidateOut],
    summary="Connected devices that are not in NAC (temporary list)",
)
async def candidates(
    services: Services,
    actor: Read,
    paging: Paging,
    q: Search = None,
    device_id: uuid.UUID | None = None,
) -> PageResponse[CandidateOut]:
    query = ListQuery(
        paging.limit, paging.offset, paging.sort or "-first_seen", {"device_id": device_id}
    )
    return page_of(await services.nac_devices.candidates(actor, query, q), CandidateOut)


# --- automatic rules -------------------------------------------------------------------------
@router.get("/rules", response_model=list[NacRuleOut])
async def rules(services: Services, actor: Read) -> list[NacRuleOut]:
    return [NacRuleOut.model_validate(r) for r in await services.nac_devices.rules()]


@router.post("/rules", response_model=NacRuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(
    body: NacRuleIn, services: Services, ctx: Ctx, actor: PolicyWrite
) -> NacRuleOut:
    row = await services.nac_devices.save_rule(actor, ctx, body.model_dump())
    return NacRuleOut.model_validate(row)


@router.put("/rules/{rule_id}", response_model=NacRuleOut)
async def update_rule(
    rule_id: uuid.UUID, body: NacRuleIn, services: Services, ctx: Ctx, actor: PolicyWrite
) -> NacRuleOut:
    row = await services.nac_devices.save_rule(actor, ctx, body.model_dump(), rule_id)
    return NacRuleOut.model_validate(row)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: uuid.UUID, services: Services, ctx: Ctx, actor: PolicyWrite) -> None:
    await services.nac_devices.delete_rule(actor, ctx, rule_id)


# --- settings per switch ---------------------------------------------------------------------
def _switch(row: SwitchRow) -> NacSwitchOut:
    n = row.settings
    return NacSwitchOut(
        device_id=row.device.id,
        hostname=row.device.hostname,
        mgmt_ip=row.device.mgmt_ip,
        status=row.device.status.value,
        candidates=row.candidates,
        members=row.members,
        enabled=n.enabled if n else False,
        isolation_vlan=n.isolation_vlan if n else None,
        excluded_ports=list(n.excluded_ports or []) if n else [],
        bounce_port=n.bounce_port if n else True,
        create_vlans=n.create_vlans if n else True,
        identify=n.identify if n else True,
        last_sync=n.last_sync if n else None,
        last_error=n.last_error if n else None,
    )


@router.get("/switches", response_model=list[NacSwitchOut])
async def switches(services: Services, actor: Read) -> list[NacSwitchOut]:
    return [_switch(r) for r in await services.nac_devices.switches(actor)]


@router.put("/switches/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def configure_switch(
    device_id: uuid.UUID, body: NacSwitchIn, services: Services, ctx: Ctx, actor: PolicyWrite
) -> None:
    await services.nac_enforcer.release(device_id)
    await services.nac_devices.configure_switch(actor, ctx, device_id, body.model_dump())


@router.post(
    "/switches/{device_id}/sync",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Read the switch now and retry its ports",
)
async def sync_switch(device_id: uuid.UUID, services: Services, actor: Write) -> None:
    await services.devices.get(actor, device_id)
    await services.nac_enforcer.release(device_id)
    await services.nac_devices.kick([device_id])


# --- switch groups and ports -----------------------------------------------------------------
def _group(view: GroupView) -> SwitchGroupOut:
    g = view.group
    return SwitchGroupOut(
        id=g.id, name=g.name, description=g.description, device_ids=view.device_ids
    )


def _port(view: PortView) -> SwitchPortOut:
    i = view.interface
    devices = []
    for d in view.devices:
        devices.append(
            PortDeviceOut(
                mac=d.mac,
                ip=d.ip,
                hostname=d.hostname,
                vendor=d.vendor,
                os=d.os,
                device_type=d.device_type,
                vlan=d.vlan,
                in_nac=isinstance(d, Endpoint) and d.registered,
                blocked=isinstance(d, Endpoint) and d.status is EndpointStatus.BLOCKED,
                assigned_vlan=d.assigned_vlan if isinstance(d, Endpoint) else None,
                enforce_state=d.enforce_state,
            )
        )
    return SwitchPortOut(
        name=i.name,
        description=i.description,
        admin_up=i.admin_up,
        oper_up=i.oper_up,
        vlan=i.pvid,
        link_type=i.link_type,
        is_uplink=i.is_uplink,
        mac_count=view.mac_count,
        devices=devices,
    )


@ports_router.get("/switch-ports", response_model=list[SwitchPortsOut])
async def switch_ports(
    services: Services, actor: DevicesRead, group_id: uuid.UUID | None = None
) -> list[SwitchPortsOut]:
    return [
        SwitchPortsOut(
            device_id=v.device.id,
            hostname=v.device.hostname,
            mgmt_ip=v.device.mgmt_ip,
            vendor=v.device.vendor,
            model=v.device.model,
            status=v.device.status.value,
            nac_enabled=v.nac_enabled,
            ports=[_port(p) for p in v.ports],
        )
        for v in await services.switch_ports.overview(actor, group_id)
    ]


@ports_router.get("/switch-groups", response_model=list[SwitchGroupOut])
async def switch_groups(services: Services, actor: DevicesRead) -> list[SwitchGroupOut]:
    return [_group(g) for g in await services.switch_ports.groups(actor)]


@ports_router.post(
    "/switch-groups", response_model=SwitchGroupOut, status_code=status.HTTP_201_CREATED
)
async def create_group(
    body: SwitchGroupIn, services: Services, ctx: Ctx, actor: DevicesWrite
) -> SwitchGroupOut:
    return _group(
        await services.switch_ports.save_group(
            actor, ctx, body.name, body.description, body.device_ids
        )
    )


@ports_router.put("/switch-groups/{group_id}", response_model=SwitchGroupOut)
async def update_group(
    group_id: uuid.UUID, body: SwitchGroupIn, services: Services, ctx: Ctx, actor: DevicesWrite
) -> SwitchGroupOut:
    return _group(
        await services.switch_ports.save_group(
            actor, ctx, body.name, body.description, body.device_ids, group_id
        )
    )


@ports_router.delete("/switch-groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: uuid.UUID, services: Services, ctx: Ctx, actor: DevicesWrite
) -> None:
    await services.switch_ports.delete_group(actor, ctx, group_id)
