"""Cheap "does it answer?" probes for the reachability watcher (no login, no session)."""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
import struct
from enum import IntEnum, StrEnum

ICMP_HEAD_START = 0.3  # seconds an echo reply has before the TCP connection is tried as well
_PAYLOAD = b"nac-console"


class Answer(IntEnum):
    """Truthy when the device answered at all."""

    NONE = 0
    ECHO = 1
    PORT = 2  # only its management port answered, which cost the switch a connection


class PortState(StrEnum):
    OPEN = "open"
    REFUSED = "refused"  # the host answered, but nothing accepts connections on the port
    SILENT = "silent"


async def ping(host: str, wait: float) -> bool:
    """One ICMP echo through an unprivileged datagram socket. False where it is unavailable."""
    try:
        if ipaddress.ip_address(host).version != 4:
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except (OSError, ValueError):
        return False
    loop = asyncio.get_running_loop()
    try:
        sock.setblocking(False)
        sock.connect((host, 0))
        # The kernel fills in the identifier and the checksum, and only hands back our replies.
        packet = struct.pack("!BBHHH", 8, 0, 0, 0, os.getpid() & 0xFFFF) + _PAYLOAD
        await loop.sock_sendall(sock, packet)
        reply = await asyncio.wait_for(loop.sock_recv(sock, 256), wait)
        return bool(reply) and reply[0] == 0
    except (OSError, NotImplementedError):  # TimeoutError is an OSError
        return False
    finally:
        sock.close()


async def tcp_state(host: str, port: int, wait: float) -> PortState:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), wait)
    except ConnectionRefusedError:
        return PortState.REFUSED
    except OSError:
        return PortState.SILENT
    writer.close()
    return PortState.OPEN


async def answers(host: str, port: int, wait: float) -> Answer:
    """Whether the device replies to a ping or on its management port within ``wait`` seconds.

    A refused connection counts as an answer: a switch with all its VTY lines busy is not down.
    """
    echo = asyncio.ensure_future(ping(host, wait))
    done, _ = await asyncio.wait({echo}, timeout=min(ICMP_HEAD_START, wait))
    if done and echo.result():
        return Answer.ECHO
    tcp = asyncio.ensure_future(tcp_state(host, port, wait))
    if await tcp is not PortState.SILENT:
        echo.cancel()
        await asyncio.gather(echo, return_exceptions=True)
        return Answer.PORT
    return Answer.ECHO if await echo else Answer.NONE
