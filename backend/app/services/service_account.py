"""The account background work runs as, so that RBAC and the audit trail apply to it too."""

from __future__ import annotations

from sqlalchemy import select

from app.core.database import Database
from app.domain.identity import Principal
from app.models.user import User
from app.repositories.uow import UnitOfWork

SCHEDULER = "svc-scheduler"


async def service_principal(db: Database, username: str = SCHEDULER) -> Principal | None:
    async with UnitOfWork(db) as uow:
        user = await uow.session.scalar(select(User).where(User.username == username))
    if user is None or not user.is_active or not user.is_service_account:
        return None
    return Principal(user.id, user.username, user.role, is_service_account=True)
