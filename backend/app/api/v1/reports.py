"""Reports for a period, as tables."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, Services
from app.core.exceptions import ValidationFailed
from app.schemas.common import ERROR_RESPONSES, ApiModel
from app.services.report_service import Period

router = APIRouter(prefix="/reports", tags=["reports"], responses=ERROR_RESPONSES)


class ReportOut(ApiModel):
    kind: str
    start: datetime
    end: datetime
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


@router.get("/{kind}", response_model=ReportOut, summary="One report (30 days by default)")
async def report(
    kind: str,
    services: Services,
    actor: CurrentUser,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
) -> ReportOut:
    until = _utc(end) if end else datetime.now(UTC)
    since = _utc(start) if start else until - timedelta(days=30)
    if not timedelta(0) < until - since <= timedelta(days=366):
        raise ValidationFailed("the period must be between a moment and one year")
    made = await services.reports.run(actor, kind, Period(since, until))
    return ReportOut(
        kind=kind,
        start=since,
        end=until,
        columns=made.columns,
        rows=made.rows,
        truncated=made.truncated,
    )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
