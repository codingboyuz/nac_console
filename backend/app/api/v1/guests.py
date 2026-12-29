"""Guest codes (operators) and the public page where a guest types one."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import Field, SecretStr

from app.api.deps import Ctx, Services, rate_limited, require
from app.core.rbac import Permission
from app.domain.identity import Principal
from app.schemas.common import ERROR_RESPONSES, ApiModel

router = APIRouter(prefix="/nac/guests", tags=["guests"], responses=ERROR_RESPONSES)
public_router = APIRouter(prefix="/guest", tags=["guests"], responses=ERROR_RESPONSES)
Read = Annotated[Principal, Depends(require(Permission.NAC_READ))]
Write = Annotated[Principal, Depends(require(Permission.NAC_WRITE))]


class GuestCodeIn(ApiModel):
    vlan: int = Field(ge=1, le=4094)
    hours: int = Field(default=8, ge=1, le=24 * 31)
    max_devices: int = Field(default=1, ge=1, le=500)
    valid_days: int = Field(default=7, ge=1, le=365)
    note: str | None = Field(default=None, max_length=128)


class GuestCodeOut(ApiModel):
    id: uuid.UUID
    hint: str
    vlan: int
    hours: int
    max_devices: int
    used: int
    note: str | None
    valid_until: datetime
    created_by: str | None
    created_at: datetime


class GuestCodeCreated(GuestCodeOut):
    code: str


class GuestOut(ApiModel):
    mac: str
    ip: str | None
    hostname: str | None
    description: str | None
    switch_id: uuid.UUID | None
    interface: str | None
    assigned_vlan: int | None
    connected: bool
    guest_until: datetime


class GuestStatusOut(ApiModel):
    recognised: bool
    until: datetime | None


class GuestEnterIn(ApiModel):
    code: SecretStr = Field(min_length=4, max_length=32)
    name: str = Field(min_length=2, max_length=80, pattern=r"^[^\x00-\x1f\x7f<>]+$")


class GuestEnterOut(ApiModel):
    until: datetime


@router.get("", response_model=list[GuestOut], summary="Guests that are let in now")
async def guests(services: Services, _: Read) -> list[GuestOut]:
    return [GuestOut.model_validate(g) for g in await services.guests.guests()]


@router.get("/codes", response_model=list[GuestCodeOut])
async def codes(services: Services, _: Read) -> list[GuestCodeOut]:
    return [GuestCodeOut.model_validate(c) for c in await services.guests.codes()]


@router.post(
    "/codes",
    response_model=GuestCodeCreated,
    status_code=status.HTTP_201_CREATED,
    summary="A new code; it is shown only in this answer",
)
async def create_code(
    body: GuestCodeIn, services: Services, ctx: Ctx, actor: Write
) -> GuestCodeCreated:
    row, code = await services.guests.create(actor, ctx, **body.model_dump())
    return GuestCodeCreated(**GuestCodeOut.model_validate(row).model_dump(), code=code)


@router.delete("/codes/{code_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_code(code_id: uuid.UUID, services: Services, ctx: Ctx, actor: Write) -> None:
    await services.guests.delete(actor, ctx, code_id)


@public_router.get(
    "",
    response_model=GuestStatusOut,
    dependencies=[Depends(rate_limited("guest-status", "rate_limit_default"))],
    summary="Is the device that asks known, and until when",
)
async def guest_status(services: Services, ctx: Ctx) -> GuestStatusOut:
    found = await services.guests.status(ctx.source_ip)
    return GuestStatusOut(recognised=found.recognised, until=found.until)


@public_router.post(
    "",
    response_model=GuestEnterOut,
    dependencies=[Depends(rate_limited("guest", "rate_limit_auth"))],
    summary="Let the device that asks in with a code",
)
async def guest_enter(body: GuestEnterIn, services: Services, ctx: Ctx) -> GuestEnterOut:
    until = await services.guests.enter(ctx, body.code.get_secret_value(), body.name)
    return GuestEnterOut(until=until)
