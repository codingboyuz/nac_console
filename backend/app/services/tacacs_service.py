"""TACACS+ server: people sign in to the command line of a switch with their console account.

Only registered switches are answered. The role decides what may be typed: administrators get level
15, everybody else level 1 with read-only commands. What was typed goes to the audit log.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select

from app.core.config import Settings
from app.core.database import Database
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.core.rbac import Role
from app.domain.identity import RequestContext
from app.models.device import Credential, Device
from app.models.user import User
from app.network.tacacs import (
    HEADER,
    UNENCRYPTED,
    Authen,
    AuthenStart,
    BadPacket,
    Header,
    Kind,
    Request,
    acct_reply,
    authen_reply,
    author_reply,
    obfuscate,
    pack,
    parse_continue,
)
from app.repositories.uow import UnitOfWork
from app.repositories.users import UserRepository
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService

log = get_logger(__name__)
MAX_CONNECTIONS = 100
_ANY = "0.0.0.0"  # noqa: S104  # nosec B104
PROMPT_TIMEOUT = 60
FULL = frozenset({Role.ADMIN, Role.NETWORK_ADMIN})
_LOGIN, _ASCII, _PAP = 1, 1, 2
_ACCT_STOP = 0x04
# One command, nothing chained or redirected: "show run | redirect tftp:..." writes a file.
_READ_ONLY = re.compile(
    r"(show|display|dir|ping|traceroute|tracert|exit|quit|logout|terminal (length|width))\b[^|>;]*"
    r"(\|\s*(include|exclude|begin|section|count|i|e|b|s)\b[^|>;]*)?",
    re.IGNORECASE,
)
# Whole configurations hold password hashes and keys.
_SENSITIVE = re.compile(
    r"\b(run\S*|start\S*|cur\S*|sav\S*|conf\S*|tech\S*|diag\S*|arch\S*|key\S*|flash\S*|nvram\S*)",
    re.IGNORECASE,
)


def may_run(role: Role, command: str) -> bool:
    if role in FULL:
        return True
    return bool(_READ_ONLY.fullmatch(command.strip())) and not _SENSITIVE.search(command)


class TacacsServer:
    def __init__(
        self, settings: Settings, db: Database, auth: AuthService, audit: AuditService
    ) -> None:
        self._db = db
        self._auth = auth
        self._audit = audit
        self._port = settings.tacacs_port
        secret = settings.tacacs_secret.get_secret_value() if settings.tacacs_secret else ""
        self._key = secret.encode()
        self._server: asyncio.Server | None = None
        self._open: set[asyncio.Task[None]] = set()

    @property
    def enabled(self) -> bool:
        return bool(self._key and self._port)

    @property
    def port(self) -> int | None:
        """The port it listens on (differs from the setting only in tests)."""
        return self._server.sockets[0].getsockname()[1] if self._server else None

    async def start(self, host: str = _ANY, port: int | None = None) -> None:
        if not self.enabled:
            return
        try:
            self._server = await asyncio.start_server(
                self._accept, host, self._port if port is None else port
            )
            log.info("tacacs_started", port=self.port)
        except OSError as exc:  # the console itself must start all the same
            log.error("tacacs_failed", port=self._port, error=str(exc))

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        for task in list(self._open):
            task.cancel()
        await asyncio.gather(*self._open, return_exceptions=True)

    # --- one connection ------------------------------------------------------------------------
    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None  # noqa: S101  # nosec B101 - start_server runs this as a task
        if len(self._open) >= MAX_CONNECTIONS:
            writer.close()
            return
        self._open.add(task)
        peer = str(writer.get_extra_info("peername")[0]).removeprefix("::ffff:")
        try:
            device = await self._device(peer)
            if device is None:
                log.warning("tacacs_unknown_client", peer=peer)
                return
            await self._serve(device, reader, writer)
        except BadPacket as exc:
            log.warning("tacacs_bad_packet", peer=peer, error=str(exc))
        except (TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception as exc:
            log.error("tacacs_error", peer=peer, error=type(exc).__name__)
        finally:
            self._open.discard(task)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _device(self, ip: str) -> tuple[Device, str | None] | None:
        """The switch, and the name the console itself uses to sign in to it."""
        async with UnitOfWork(self._db) as uow:
            row = (
                await uow.session.execute(
                    select(Device, Credential.username)
                    .outerjoin(Credential, Credential.id == Device.credential_id)
                    .where(Device.mgmt_ip == ip)
                )
            ).first()
        return (row[0], row[1]) if row else None

    async def _read(self, reader: asyncio.StreamReader) -> tuple[Header, bytes]:
        async with asyncio.timeout(PROMPT_TIMEOUT):
            header = Header.parse(await reader.readexactly(HEADER.size))
            body = await reader.readexactly(header.length)
        if header.flags & UNENCRYPTED:  # would show passwords to everybody on the way
            raise BadPacket("not obfuscated")
        return header, obfuscate(body, header, self._key)

    async def _serve(
        self,
        client: tuple[Device, str | None],
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        async def answer(header: Header, body: bytes) -> None:
            writer.write(pack(header, body, self._key))
            await writer.drain()

        while True:  # one session after another, if the switch keeps the connection
            header, body = await self._read(reader)
            if header.seq != 1:
                raise BadPacket("a session begins with 1")
            if header.kind == Kind.AUTHEN:
                start = AuthenStart.parse(body)
                await self._authenticate(client, start, header, reader, answer)
            elif header.kind == Kind.AUTHOR:
                await answer(header, await self._authorize(client, Request.parse(body)))
            else:
                await self._account(client, Request.parse(body, accounting=True))
                await answer(header, acct_reply())

    async def _authenticate(
        self,
        client: tuple[Device, str | None],
        start: AuthenStart,
        header: Header,
        reader: asyncio.StreamReader,
        answer: Callable[[Header, bytes], Awaitable[None]],
    ) -> None:
        if start.action != _LOGIN or start.authen_type not in (_ASCII, _PAP):
            await answer(header, authen_reply(Authen.FAIL, "not supported"))
            return
        user, password = start.user, ""
        if start.authen_type == _PAP:
            password = start.data.decode("utf-8", "replace")
        else:

            async def ask(kind: Authen, prompt: str, *, echo: bool) -> str:
                nonlocal header
                await answer(header, authen_reply(kind, prompt, echo=echo))
                session = header.session
                header, body = await self._read(reader)
                if header.session != session or header.kind != Kind.AUTHEN:
                    raise BadPacket("another session")
                text, aborted = parse_continue(body)
                if aborted:
                    raise ConnectionError
                return text

            if not user:
                user = await ask(Authen.GETUSER, "Username: ", echo=True)
            password = await ask(Authen.GETPASS, "Password: ", echo=False)
        ok = await self._login(client, user, password, start.remote)
        await answer(
            header, authen_reply(Authen.PASS if ok else Authen.FAIL, "" if ok else "Access denied")
        )

    async def _login(
        self, client: tuple[Device, str | None], username: str, password: str, remote: str
    ) -> bool:
        device, own = client
        ctx = _context(device, remote)
        # The console signs in to its switches every few seconds; that is not worth a record.
        quiet = username == own
        reason: str | None = None
        try:
            user = await self._auth.device_login(username, password, ctx)
            if not _in_scope(user, device):
                reason = "switch outside of the groups of the user"
        except AppError as exc:
            reason = exc.message
        if reason is not None or not quiet:
            await self._audit.record(
                operation="tacacs.login",
                success=reason is None,
                ctx=ctx,
                device_id=device.id,
                username=username[:64],
                reason=reason,
            )
        return reason is None

    async def _authorize(self, client: tuple[Device, str | None], request: Request) -> bytes:
        device, _ = client
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).by_username(request.user)
        if user is None or not user.is_active or not _in_scope(user, device):
            return author_reply(False, message="Access denied")
        command = request.command
        if command is None:
            shell = request.args.get("service") == "shell"
            level = 15 if user.role in FULL else 1
            return author_reply(shell, (f"priv-lvl={level}",) if shell else ())
        if may_run(user.role, command):
            return author_reply(True)
        await self._audit.record(
            operation="tacacs.command",
            success=False,
            ctx=_context(device, request.remote),
            device_id=device.id,
            username=user.username,
            result_summary=command,
            reason="not allowed for the role",
        )
        return author_reply(False, message="Your role may only look")

    async def _account(self, client: tuple[Device, str | None], request: Request) -> None:
        device, own = client
        command = request.command
        if command is None or not request.flags & _ACCT_STOP or request.user == own:
            return
        await self._audit.record(
            operation="tacacs.command",
            success=True,
            ctx=_context(device, request.remote),
            device_id=device.id,
            username=request.user[:64],
            result_summary=command,
        )


def _context(device: Device, remote: str) -> RequestContext:
    known = re.fullmatch(r"[0-9a-fA-F.:]{3,45}", remote)
    return RequestContext(
        source_ip=remote if known else str(device.mgmt_ip), user_agent="tacacs", request_id=None
    )


def _in_scope(user: User, device: Device) -> bool:
    scope = {uuid.UUID(g) for g in user.group_scope or []}
    return not scope or device.group_id in scope
