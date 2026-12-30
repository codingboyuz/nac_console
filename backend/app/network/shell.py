"""Interactive SSH shell with a pseudo terminal, for the live terminal of the console.

Blocking, like the drivers: ``read`` and ``write`` run in worker threads.
"""

from __future__ import annotations

import base64
import io
from typing import Any, Protocol

from app.network.errors import map_exception
from app.network.hostkeys import fetch_host_key
from app.network.ports import ConnectionParams

_READ_BYTES = 16_384
_KEEPALIVE_SECONDS = 30


class Shell(Protocol):
    def read(self) -> bytes:
        """Wait for output; empty when the session is over."""

    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...
    def close(self) -> None: ...


class SshShell:
    def __init__(self, params: ConnectionParams, cols: int, rows: int) -> None:
        import paramiko

        # Without strict checking nothing is pinned: whatever key the switch shows is taken.
        key = params.pinned_host_key or fetch_host_key(params.host, params.port, params.timeout)
        client = paramiko.SSHClient()
        name = params.host if params.port == 22 else f"[{params.host}]:{params.port}"
        client.get_host_keys().add(
            name,
            key.key_type,
            paramiko.PKey.from_type_string(key.key_type, base64.b64decode(key.public_key_b64)),
        )
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        private = params.private_key
        try:
            client.connect(
                params.host,
                port=params.port,
                username=params.username,
                password=params.password.get_secret_value() if params.password else None,
                pkey=(
                    paramiko.PKey.from_private_key(io.StringIO(private.get_secret_value()))
                    if private
                    else None
                ),
                timeout=params.timeout,
                banner_timeout=params.timeout,
                auth_timeout=params.timeout,
                allow_agent=False,
                look_for_keys=False,
            )
            self._channel: Any = client.invoke_shell(term="vt100", width=cols, height=rows)
            transport = client.get_transport()
            if transport is not None:
                transport.set_keepalive(_KEEPALIVE_SECONDS)
        except Exception as exc:
            client.close()
            raise map_exception(exc, params.host) from exc
        self._client = client

    def read(self) -> bytes:
        try:
            data: bytes = self._channel.recv(_READ_BYTES)
        except OSError:
            return b""
        return data

    def write(self, data: bytes) -> None:
        self._channel.sendall(data)

    def resize(self, cols: int, rows: int) -> None:
        self._channel.resize_pty(width=cols, height=rows)

    def close(self) -> None:
        self._client.close()


def open_ssh_shell(params: ConnectionParams, cols: int, rows: int) -> Shell:
    return SshShell(params, cols, rows)


__all__ = ["Shell", "SshShell", "open_ssh_shell"]
