"""Copies of the configuration backups on another machine, over SFTP.

A backup that lives only in the database is lost together with the server. Every successful backup
is written once as ``<folder>/<switch>/<time>_<id>.cfg``; what could not be copied is tried again at
the next run. The host key of the target is pinned: an unknown server gets nothing.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import posixpath
import re
import socket
import uuid
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

import paramiko
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.crypto import CredentialVault, VaultError
from app.core.database import Database
from app.core.logging import get_logger
from app.models.backup import Backup
from app.models.device import Device
from app.repositories.uow import UnitOfWork
from app.services.backup_service import backup_aad

log = get_logger(__name__)
_STATE = "backup_export:state"
_BATCH = 200
_TIMEOUT = 15


class ExportError(Exception):
    """The target refused or cannot be reached; the text is shown to the administrator."""


@dataclass(frozen=True, slots=True)
class ExportState:
    at: str
    ok: bool
    copied: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class _File:
    backup_id: uuid.UUID
    path: str
    data: bytes


def fingerprint(key: paramiko.PKey) -> str:
    digest = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
    return f"SHA256:{digest}"


def safe_name(hostname: str) -> str:
    """A switch chooses its own name: it must not lead out of the folder."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", hostname).strip("_")[:64] or "switch"


class BackupExporter:
    def __init__(
        self, settings: Settings, db: Database, redis: Redis, vault: CredentialVault
    ) -> None:
        self._settings = settings
        self._db = db
        self._redis = redis
        self._vault = vault

    @property
    def enabled(self) -> bool:
        return bool(self._settings.backup_sftp_host)

    async def state(self) -> ExportState | None:
        raw = await self._redis.get(_STATE)
        return ExportState(**json.loads(raw)) if raw else None

    async def waiting(self) -> int:
        async with UnitOfWork(self._db) as uow:
            stmt = select(func.count()).select_from(Backup).where(*_pending())
            return int(await uow.session.scalar(stmt) or 0)

    async def run(self) -> ExportState | None:
        """Copy what was not copied yet. Never raises for a target that is away."""
        if not self.enabled:
            return None
        files = await self._collect()
        error: str | None = None
        done: list[uuid.UUID] = []
        try:
            done = await asyncio.to_thread(self._send, files)
        except ExportError as exc:
            error = str(exc)
            log.warning("backup_export_failed", error=error)
        if done:
            async with UnitOfWork(self._db) as uow:
                await uow.session.execute(
                    update(Backup).where(Backup.id.in_(done)).values(exported_at=datetime.now(UTC))
                )
                await uow.commit()
        if error is None and len(done) < len(files):
            error = f"{len(files) - len(done)} files could not be written"
        state = ExportState(datetime.now(UTC).isoformat(), error is None, len(done), error)
        await self._redis.set(_STATE, json.dumps(asdict(state)))
        return state

    async def _collect(self) -> list[_File]:
        async with UnitOfWork(self._db) as uow:
            rows = (
                await uow.session.execute(
                    select(Backup, Device.hostname, Device.id)
                    .join(Device, Device.id == Backup.device_id)
                    .where(*_pending())
                    .order_by(Backup.created_at)
                    .limit(_BATCH)
                )
            ).all()
        files = []
        for backup, hostname, device_id in rows:
            text = backup.content or ""
            if self._settings.backup_export_secrets and backup.content_ciphertext:
                try:
                    sealed = self._vault.decrypt(backup.content_ciphertext, backup_aad(backup.id))
                    text = sealed.decode()
                except VaultError:
                    log.warning("backup_export_undecryptable", backup=str(backup.id))
            folder = f"{safe_name(hostname)}-{str(device_id)[:8]}"
            name = f"{backup.created_at:%Y%m%d-%H%M%S}_{backup.source.value}_{str(backup.id)[:8]}"
            files.append(_File(backup.id, f"{folder}/{name}.cfg", text.encode()))
        return files

    # --- blocking part, in a thread --------------------------------------------------------
    def _open(self) -> paramiko.Transport:
        s = self._settings
        try:
            sock = socket.create_connection(
                (s.backup_sftp_host or "", s.backup_sftp_port), _TIMEOUT
            )
        except OSError as exc:
            raise ExportError(f"cannot connect: {exc.strerror or type(exc).__name__}") from exc
        transport = paramiko.Transport(sock)
        transport.banner_timeout = transport.auth_timeout = _TIMEOUT
        try:
            transport.start_client(timeout=_TIMEOUT)
            shown = fingerprint(transport.get_remote_server_key())
            expected = (s.backup_sftp_fingerprint or "").strip().rstrip("=")
            if not hmac.compare_digest(shown.encode(), expected.encode()):
                raise ExportError(
                    f"the server key is not the expected one, BACKUP_SFTP_FINGERPRINT={shown}"
                )
            secret = s.backup_sftp_password.get_secret_value() if s.backup_sftp_password else ""
            transport.auth_password(s.backup_sftp_username or "", secret)
        except ExportError:
            transport.close()
            raise
        except paramiko.AuthenticationException as exc:
            transport.close()
            raise ExportError("the user name or password was refused") from exc
        except (paramiko.SSHException, OSError, EOFError) as exc:
            transport.close()
            raise ExportError(f"SSH failed: {type(exc).__name__}") from exc
        return transport

    def _send(self, files: list[_File]) -> list[uuid.UUID]:
        transport = self._open()
        done: list[uuid.UUID] = []
        try:
            sftp: Any = paramiko.SFTPClient.from_transport(transport)
            sftp.get_channel().settimeout(_TIMEOUT)
            base = self._settings.backup_sftp_path
            made: set[str] = set()
            for file in files:
                path = posixpath.join(base, file.path)
                folder = posixpath.dirname(path)
                if folder not in made:
                    _make_folders(sftp, folder)
                    made.add(folder)
                # Under its final name a file is always complete.
                sftp.putfo(io.BytesIO(file.data), f"{path}.part")
                with suppress(OSError):
                    sftp.remove(path)
                sftp.rename(f"{path}.part", path)
                done.append(file.backup_id)
            if not files:
                _make_folders(sftp, base)
        except (paramiko.SSHException, OSError, EOFError) as exc:
            if not done:
                raise ExportError(f"cannot write to the folder: {exc}"[:200]) from exc
            log.warning("backup_export_interrupted", error=type(exc).__name__, copied=len(done))
        finally:
            transport.close()
        return done


def _pending() -> tuple[Any, ...]:
    return Backup.exported_at.is_(None), Backup.status == "SUCCESS", Backup.content.is_not(None)


def _make_folders(sftp: Any, path: str) -> None:
    at = "/" if path.startswith("/") else ""
    for part in filter(None, path.split("/")):
        at = posixpath.join(at, part)
        try:
            sftp.stat(at)
        except OSError:
            sftp.mkdir(at, 0o700)
