"""Live terminal: an interactive SSH session of one user with one switch.

What is typed goes to the switch as it is, so neither the command classifier nor the lockout
guard can stop anything. It therefore needs the permission for dangerous commands, and every
session and its commands are written to the audit log.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import re
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

from app.core.config import Settings
from app.core.database import Database
from app.core.exceptions import AppError, Conflict, Forbidden, UnsupportedCapability
from app.core.logging import get_logger
from app.core.rbac import Permission
from app.domain.commands.trail import CommandTrail
from app.domain.devices import DeviceProtocol
from app.domain.identity import Principal, RequestContext
from app.domain.platforms import Vendor
from app.models.device import Device
from app.network.ports import ConnectionParams
from app.network.shell import Shell, open_ssh_shell
from app.repositories.uow import UnitOfWork
from app.repositories.users import UserRepository
from app.services.audit_service import AuditService
from app.services.connection_service import DeviceConnector
from app.services.device_service import DeviceService

log = get_logger(__name__)

MAX_SESSIONS = 20
MAX_INPUT = 65_536
_TICK_SECONDS = 1.0
_RECHECK_SECONDS = 30.0
_ESCALATE_SECONDS = 15.0
_AUDIT_CHARS = 1500  # below the length at which the audit log cuts a row

ShellOpener = Callable[[ConnectionParams, int, int], Shell]
Send = Callable[[bytes], Awaitable[None]]
Receive = Callable[[], Awaitable[dict[str, Any] | None]]


def screen_size(message: dict[str, Any]) -> tuple[int, int]:
    def pick(name: str, low: int, high: int, default: int) -> int:
        value = message.get(name)
        return max(low, min(high, value)) if isinstance(value, int) else default

    return pick("cols", 20, 500, 120), pick("rows", 5, 200, 30)


class Escalation:
    """Answers the 'enable' / 'super' dialogue with the stored secret, once, after login."""

    def __init__(self, params: ConnectionParams) -> None:
        huawei = params.platform.vendor is Vendor.HUAWEI
        secret = params.super_password if params.requires_super or not huawei else None
        self._secret = secret
        self._command = b"super\r" if huawei else b"enable\r"
        self._step = 0
        self._tail = ""
        self._sent = b""
        self._until = time.monotonic() + _ESCALATE_SECONDS

    def cancel(self) -> None:
        self._secret = None

    def answer(self, output: str) -> bytes | None:
        if self._secret is None or time.monotonic() > self._until:
            return None
        self._tail = (self._tail + output)[-200:]
        if self._step == 0 and re.search(r">\s*$", self._tail):
            self._step, self._tail = 1, ""
            return self._command
        if self._step == 1 and re.search(r"assword:\s*$", self._tail):
            self._sent = self._secret.get_secret_value().encode()
            self._secret = None
            return self._sent + b"\r"
        return None

    def hide(self, data: bytes) -> bytes:
        """Switches do not echo passwords; should one do it, the user still must not see it."""
        if not self._sent or time.monotonic() > self._until:
            return data
        return data.replace(self._sent, b"***")


class LiveTerminal:
    def __init__(
        self,
        service: TerminalService,
        shell: Shell,
        principal: Principal,
        ctx: RequestContext,
        device: Device,
        escalation: Escalation,
    ) -> None:
        self._service = service
        self._shell = shell
        self._principal = principal
        self._ctx = ctx
        self._device = device
        self._escalation = escalation
        self._trail = CommandTrail()
        self._commands: list[str] = []
        self._last_key = time.monotonic()

    async def relay(self, send: Send, receive: Receive) -> str:
        """Pass keys and output on until one side ends; returns why it ended."""
        tasks = [
            asyncio.ensure_future(part)
            for part in (self._output(send), self._input(receive), self._watch())
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            return next(iter(done)).result()
        finally:
            self._shell.close()  # also ends a read that is waiting in its thread
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self._write_audit()

    async def _output(self, send: Send) -> str:
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        while data := await self._service.in_thread(self._shell.read):
            text = decode(data)
            self._commands += self._trail.screen(text)
            reply = self._escalation.answer(text)
            await send(self._escalation.hide(data))
            if reply:
                await self._service.in_thread(self._shell.write, reply)
        return "closed"

    async def _input(self, receive: Receive) -> str:
        while (message := await receive()) is not None:
            kind, data = message.get("type"), message.get("data")
            if kind == "resize":
                await self._service.in_thread(self._shell.resize, *screen_size(message))
            elif kind == "input" and isinstance(data, str) and 0 < len(data) <= MAX_INPUT:
                self._last_key = time.monotonic()
                self._escalation.cancel()
                self._trail.keys(data)
                try:
                    await self._service.in_thread(self._shell.write, data.encode())
                except (OSError, EOFError):
                    return "closed"
        return "left"

    async def _watch(self) -> str:
        checked = time.monotonic()
        while True:
            await asyncio.sleep(_TICK_SECONDS)
            await self._write_audit()
            now = time.monotonic()
            if now - self._last_key > self._service.idle_seconds:
                return "idle"
            if now - checked > _RECHECK_SECONDS:
                checked = now
                if not await self._service.still_allowed(self._principal):
                    return "revoked"

    async def _write_audit(self) -> None:
        commands, self._commands = self._commands, []
        while commands:
            block = [commands.pop(0)]
            while commands and sum(map(len, block)) + len(commands[0]) < _AUDIT_CHARS:
                block.append(commands.pop(0))
            await self._service.record(
                "device.terminal.command", self._principal, self._ctx, self._device, block
            )


class TerminalService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        devices: DeviceService,
        connector: DeviceConnector,
        audit: AuditService,
    ) -> None:
        self._db = db
        self._devices = devices
        self._connector = connector
        self._audit = audit
        self._per_device = settings.terminal_max_sessions
        self.idle_seconds = settings.terminal_idle_seconds
        self.opener: ShellOpener = open_ssh_shell
        self._open: Counter[uuid.UUID] = Counter()
        # A waiting read holds its thread for the whole session: not the pool others depend on.
        self._threads = ThreadPoolExecutor(2 * MAX_SESSIONS + 4, thread_name_prefix="terminal")

    async def in_thread[**P, T](self, work: Callable[P, T], *args: P.args, **kw: P.kwargs) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._threads, lambda: work(*args, **kw))

    @asynccontextmanager
    async def session(
        self,
        principal: Principal,
        ctx: RequestContext,
        device_id: uuid.UUID,
        size: tuple[int, int],
    ) -> AsyncIterator[LiveTerminal]:
        if not principal.can(Permission.DEVICE_DANGEROUS):
            raise Forbidden(
                f"the live terminal needs permission {Permission.DEVICE_DANGEROUS.value}"
            )
        device = await self._devices.get(principal, device_id)
        if device.protocol is not DeviceProtocol.SSH:
            raise UnsupportedCapability("the live terminal needs a device managed over SSH")
        if self._open[device.id] >= self._per_device or self._open.total() >= MAX_SESSIONS:
            raise Conflict("too many live terminals are open; close one of them first")
        self._open[device.id] += 1
        started = time.monotonic()
        try:
            try:
                params = await self._connector.params_for(device, principal)
                shell = await self.in_thread(self.opener, params, *size)
            except AppError as exc:
                await self.record("device.terminal.open", principal, ctx, device, [exc.code], False)
                raise
            try:
                await self.record("device.terminal.open", principal, ctx, device, [device.hostname])
                yield LiveTerminal(self, shell, principal, ctx, device, Escalation(params))
            finally:
                shell.close()
                lasted = f"{int(time.monotonic() - started)} s"
                await self.record("device.terminal.close", principal, ctx, device, [lasted])
        finally:
            self._open[device.id] -= 1

    async def still_allowed(self, principal: Principal) -> bool:
        """The user may have been disabled or given another role while the session is open."""
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get(principal.user_id)
        if user is None or not user.is_active or user.role is not principal.role:
            return False
        return {str(g) for g in user.group_scope or []} == {str(g) for g in principal.group_scope}

    async def record(
        self,
        operation: str,
        principal: Principal,
        ctx: RequestContext,
        device: Device,
        lines: list[str],
        success: bool = True,
    ) -> None:
        await self._audit.record(
            operation=operation,
            success=success,
            principal=principal,
            ctx=ctx,
            device_id=device.id,
            result_summary="\n".join(lines),
        )

    def shutdown(self) -> None:
        with contextlib.suppress(RuntimeError):
            self._threads.shutdown(wait=False, cancel_futures=True)
