"""Guest access: an operator hands out a code, the guest types it on a public page, and the device
the page was opened from is in NAC until the time is over.

The device is recognised by the address it opened the page from, so there must be no NAT between
the guests and the console.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import Database
from app.core.exceptions import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.security import sha256_hex
from app.domain.identity import Principal, RequestContext
from app.domain.vlans import InvalidVlan, validate_vlan_id
from app.models.nac import Endpoint, GuestVoucher, NacCandidate
from app.models.network_state import ArpEntry
from app.repositories.uow import UnitOfWork
from app.services.audit_service import AuditService
from app.services.nac_devices import NacDeviceService

log = get_logger(__name__)
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # nothing that can be misread
_LENGTH = 8
GUEST_GROUP = "guest"


@dataclass(frozen=True, slots=True)
class GuestStatus:
    recognised: bool
    until: datetime | None = None


def _canonical(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def _digest(code: str) -> str:
    return sha256_hex(f"guest:{_canonical(code)}")


class GuestService:
    def __init__(self, db: Database, audit: AuditService, devices: NacDeviceService) -> None:
        self._db = db
        self._audit = audit
        self._devices = devices

    # --- codes ---------------------------------------------------------------------------------
    async def create(
        self,
        principal: Principal,
        ctx: RequestContext,
        *,
        vlan: int,
        hours: int,
        max_devices: int,
        valid_days: int,
        note: str | None,
    ) -> tuple[GuestVoucher, str]:
        try:
            validate_vlan_id(vlan, allow_reserved=False)
        except InvalidVlan as exc:
            raise ValidationFailed(str(exc)) from exc
        code = "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))
        row = GuestVoucher(
            code_hash=_digest(code),
            hint=code[-3:],
            vlan=vlan,
            hours=hours,
            max_devices=max_devices,
            used=0,
            note=note,
            valid_until=datetime.now(UTC) + timedelta(days=valid_days),
            created_by=principal.username,
        )
        async with UnitOfWork(self._db) as uow:
            uow.session.add(row)
            await uow.commit()
        await self._audit.record(
            operation="nac.guest.code_create",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=f"...{row.hint} VLAN {vlan}, {hours} h, {max_devices} devices",
        )
        return row, f"{code[:4]}-{code[4:]}"

    async def codes(self) -> list[GuestVoucher]:
        async with UnitOfWork(self._db) as uow:
            stmt = select(GuestVoucher).order_by(GuestVoucher.created_at.desc()).limit(500)
            return list(await uow.session.scalars(stmt))

    async def delete(self, principal: Principal, ctx: RequestContext, code_id: uuid.UUID) -> None:
        """No more devices with this code; those already let in stay until their time is over."""
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.get(GuestVoucher, code_id)
            if row is None:
                raise NotFound("Code not found")
            hint = row.hint
            await uow.session.delete(row)
            await uow.commit()
        await self._audit.record(
            operation="nac.guest.code_delete",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=f"...{hint}",
        )

    async def guests(self) -> list[Endpoint]:
        async with UnitOfWork(self._db) as uow:
            stmt = (
                select(Endpoint)
                .where(Endpoint.guest_until.is_not(None), Endpoint.registered)
                .order_by(Endpoint.guest_until)
            )
            return list(await uow.session.scalars(stmt))

    # --- the public page -------------------------------------------------------------------------
    async def status(self, ip: str | None) -> GuestStatus:
        if ip is None:
            return GuestStatus(False)
        async with UnitOfWork(self._db) as uow:
            until = await uow.session.scalar(
                select(Endpoint.guest_until).where(
                    Endpoint.ip == ip,
                    Endpoint.connected,
                    Endpoint.registered,
                    Endpoint.guest_until > datetime.now(UTC),
                )
            )
        if until is not None:
            return GuestStatus(True, until)
        return GuestStatus(await self._waiting_device(ip) is not None)

    async def _waiting_device(self, ip: str) -> str | None:
        """MAC of the device that is not in NAC and has this address now."""
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            macs = set(await s.scalars(select(NacCandidate.mac).where(NacCandidate.ip == ip)))
            if len(macs) == 1:
                return macs.pop()
            # Not noted yet, or the address changed hands: the newest ARP entry decides.
            mac = await s.scalar(
                select(ArpEntry.mac)
                .where(ArpEntry.ip == ip)
                .order_by(ArpEntry.last_seen.desc())
                .limit(1)
            )
            if mac is None:
                return None
            found: str | None = await s.scalar(
                select(NacCandidate.mac).where(NacCandidate.mac == mac)
            )
            return found

    async def enter(self, ctx: RequestContext, code: str, name: str) -> datetime:
        """Let the device of the caller in. One message for every kind of wrong code."""
        mac = await self._waiting_device(ctx.source_ip) if ctx.source_ip else None
        now = datetime.now(UTC)
        refusal: str | None = None
        async with UnitOfWork(self._db) as uow:
            row = await uow.session.scalar(
                select(GuestVoucher)
                .where(GuestVoucher.code_hash == _digest(code))
                .with_for_update()
            )
            if row is None or row.valid_until <= now or row.used >= row.max_devices:
                refusal = "wrong, used up or expired code"
            elif mac is None:
                refusal = "device not recognised"
            else:
                row.used += 1
                vlan, until, hint = row.vlan, now + timedelta(hours=row.hours), row.hint
                await uow.commit()
        if refusal is not None:
            await self._audit.record(
                operation="nac.guest.enter", success=False, ctx=ctx, reason=refusal
            )
            if mac is None and row is not None and refusal == "device not recognised":
                raise NotFound("your device is not recognised yet, try again in a minute")
            raise ValidationFailed("wrong, used up or expired code")
        assert mac is not None  # noqa: S101  # nosec B101 - refused above
        result = await self._devices.add(
            None,
            ctx,
            [mac],
            vlan,
            endpoint_group=GUEST_GROUP,
            description=f"{name} (...{hint})"[:255],
            guest_until=until,
        )
        if not result.added:
            raise ValidationFailed("wrong, used up or expired code")
        return until
