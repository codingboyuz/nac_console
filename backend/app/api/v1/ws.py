"""WebSockets: live job status, monitoring metrics and alerts via Redis pub/sub fan-out.

Authentication: a single-use ticket from POST /api/v1/auth/ws-ticket, either as ``?ticket=``
(short-lived, burned on use) or as the first message ``{"type": "auth", "ticket": "..."}``.
Close codes: 4400 refused, 4401 unauthenticated, 4403 forbidden, 4404 unknown job.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.events import ALERTS_CHANNEL, DOMAIN_CHANNEL, JOB_CHANNEL, MONITORING_CHANNEL
from app.core.exceptions import AppError, NotFound
from app.core.net_guard import client_ip
from app.core.rbac import Permission
from app.domain.identity import Principal, RequestContext
from app.models.device import Device
from app.repositories.uow import UnitOfWork
from app.services.container import ServiceContainer
from app.services.terminal_service import screen_size

router = APIRouter(prefix="/ws", tags=["ws"])
AUTH_TIMEOUT = 5.0
GROUP_CACHE_SECONDS = 30.0
Select = Callable[[dict[str, Any]], dict[str, Any] | None]

# Domain events shown live, with the permission they need and the fields that leave the server.
_LIVE_EVENTS: dict[str, tuple[Permission, tuple[str, ...]]] = {
    "device_online": (Permission.DEVICES_READ, ("device_id", "hostname", "status")),
    "device_offline": (Permission.DEVICES_READ, ("device_id", "hostname", "status")),
    "interfaces_changed": (Permission.DEVICES_READ, ("device_id", "interfaces")),
    "config_changed": (Permission.DEVICES_READ, ("device_id",)),
    "nac_devices_changed": (Permission.NAC_READ, ("device_id",)),
    "endpoint_authorized": (Permission.NAC_READ, ("endpoint_id",)),
}


class GroupScope:
    """Drops events about devices outside the user's groups, as the REST endpoints do."""

    def __init__(self, services: ServiceContainer, principal: Principal) -> None:
        self._db = services.db
        self._principal = principal
        self._known: dict[str, tuple[float, bool]] = {}

    async def allows(self, data: dict[str, Any]) -> bool:
        device_id = data.get("device_id") or (data.get("payload") or {}).get("device_id")
        if not self._principal.group_scope or not device_id:
            return True
        now = time.monotonic()
        checked, allowed = self._known.get(device_id, (0.0, False))
        if not checked or now - checked > GROUP_CACHE_SECONDS:
            async with UnitOfWork(self._db) as uow:
                device = await uow.session.get(Device, uuid.UUID(device_id))
            allowed = device is not None and self._principal.in_scope(device.group_id)
            self._known[device_id] = (now, allowed)
        return allowed


async def _authenticate(ws: WebSocket, ticket: str | None) -> Principal | None:
    services: ServiceContainer = ws.app.state.services
    await ws.accept()
    try:
        if not ticket:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT))
            ticket = first.get("ticket") if first.get("type") == "auth" else None
        if not ticket:
            raise ValueError("no ticket")
        return await services.auth.redeem_ws_ticket(str(ticket))
    except (AppError, ValueError, TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
        await ws.close(code=4401)
        return None


async def _pump(
    ws: WebSocket,
    *channels: str,
    stop_on_final: bool = False,
    select: Select | None = None,
    scope: GroupScope | None = None,
) -> None:
    """Forward events until the client leaves. Reading alongside is what notices a client that
    left while nothing is happening; otherwise its Redis subscription would stay open."""
    forward = asyncio.ensure_future(
        _forward(ws, *channels, stop_on_final=stop_on_final, select=select, scope=scope)
    )
    gone = asyncio.ensure_future(_until_closed(ws))
    try:
        await asyncio.wait({forward, gone}, return_when=asyncio.FIRST_COMPLETED)
        if forward.done():
            forward.result()
    finally:
        for task in (forward, gone):
            task.cancel()
        await asyncio.gather(forward, gone, return_exceptions=True)


async def _until_closed(ws: WebSocket) -> None:
    while (await ws.receive())["type"] != "websocket.disconnect":
        pass


async def _forward(
    ws: WebSocket,
    *channels: str,
    stop_on_final: bool,
    select: Select | None,
    scope: GroupScope | None,
) -> None:
    services: ServiceContainer = ws.app.state.services
    async with services.events.listen(*channels) as pubsub:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message is None:
                continue
            data: dict[str, Any] | None = json.loads(message["data"])
            if scope is not None and data is not None and not await scope.allows(data):
                continue
            if select is not None and data is not None:
                data = select(data)
            if data is None:
                continue
            await ws.send_json(data)
            if stop_on_final and data.get("type") == "status" and data.get("progress") == 100:
                await ws.close()
                return


def _scope(ws: WebSocket, principal: Principal) -> GroupScope:
    return GroupScope(ws.app.state.services, principal)


async def _guard(ws: WebSocket, principal: Principal, permission: Permission) -> bool:
    if not principal.can(permission):
        await ws.close(code=4403)
        return False
    return True


@router.websocket("/jobs/{job_id}")
async def job_events(
    ws: WebSocket, job_id: uuid.UUID, ticket: Annotated[str | None, Query()] = None
) -> None:
    principal = await _authenticate(ws, ticket)
    if principal is None or not await _guard(ws, principal, Permission.JOBS_READ):
        return
    services: ServiceContainer = ws.app.state.services
    try:
        job, _ = await services.jobs.get(principal, job_id)
    except NotFound:
        await ws.close(code=4404)
        return
    await ws.send_json(
        {
            "type": "snapshot",
            "job_id": str(job.id),
            "status": job.status.value,
            "progress": job.progress,
        }
    )
    if job.status.finished:
        await ws.close()
        return
    try:
        await _pump(ws, JOB_CHANNEL.format(job.id), stop_on_final=True)
    except WebSocketDisconnect:
        return


@router.websocket("/monitoring")
async def monitoring_events(ws: WebSocket, ticket: Annotated[str | None, Query()] = None) -> None:
    principal = await _authenticate(ws, ticket)
    if principal is None or not await _guard(ws, principal, Permission.MONITORING_READ):
        return
    try:
        await _pump(ws, MONITORING_CHANNEL, scope=_scope(ws, principal))
    except WebSocketDisconnect:
        return


@router.websocket("/alerts")
async def alert_events(ws: WebSocket, ticket: Annotated[str | None, Query()] = None) -> None:
    principal = await _authenticate(ws, ticket)
    if principal is None or not await _guard(ws, principal, Permission.ALERTS_READ):
        return
    try:
        await _pump(ws, ALERTS_CHANNEL, scope=_scope(ws, principal))
    except WebSocketDisconnect:
        return


def live_filter(principal: Principal) -> Select:
    """Only what this user may read, reduced to the published fields."""

    def select(data: dict[str, Any]) -> dict[str, Any] | None:
        if data.get("type") == "alert":
            return data if principal.can(Permission.ALERTS_READ) else None
        rule = _LIVE_EVENTS.get(str(data.get("name")))
        if rule is None or not principal.can(rule[0]):
            return None
        payload = data.get("payload") or {}
        return {
            "type": data["name"],
            "timestamp": data.get("timestamp"),
            **{key: payload.get(key) for key in rule[1]},
        }

    return select


@router.websocket("/live")
async def live_events(ws: WebSocket, ticket: Annotated[str | None, Query()] = None) -> None:
    """Everything the console needs to refresh itself: one socket per browser tab."""
    principal = await _authenticate(ws, ticket)
    if principal is None:
        return
    try:
        await _pump(
            ws,
            DOMAIN_CHANNEL,
            ALERTS_CHANNEL,
            select=live_filter(principal),
            scope=_scope(ws, principal),
        )
    except WebSocketDisconnect:
        return


async def _message(ws: WebSocket) -> dict[str, Any] | None:
    """The next JSON object of the client, or None when it has left."""
    while True:
        try:
            data = json.loads(await ws.receive_text())
        except WebSocketDisconnect:
            return None
        except (json.JSONDecodeError, KeyError):
            continue
        if isinstance(data, dict):
            return data


@router.websocket("/devices/{device_id}/terminal")
async def device_terminal(
    ws: WebSocket, device_id: uuid.UUID, ticket: Annotated[str | None, Query()] = None
) -> None:
    """Interactive SSH session. First ``{"type": "open", "cols", "rows"}``, then ``input`` and
    ``resize``; the switch's output comes back as binary frames."""
    principal = await _authenticate(ws, ticket)
    if principal is None or not await _guard(ws, principal, Permission.DEVICE_DANGEROUS):
        return
    services: ServiceContainer = ws.app.state.services
    try:
        first = await asyncio.wait_for(_message(ws), AUTH_TIMEOUT)
    except TimeoutError:
        first = {}
    if first is None:
        return
    ctx = RequestContext(client_ip(ws), ws.headers.get("user-agent"))
    try:
        async with services.terminals.session(
            principal, ctx, device_id, screen_size(first)
        ) as terminal:
            await ws.send_json({"type": "ready"})
            reason = await terminal.relay(ws.send_bytes, lambda: _message(ws))
        if reason != "left":
            await ws.send_json({"type": "end", "reason": reason})
            await ws.close()
    except WebSocketDisconnect:
        return
    except AppError as exc:
        await ws.send_json({"type": "error", "code": exc.code, "message": exc.message})
        await ws.close(code=4400)
