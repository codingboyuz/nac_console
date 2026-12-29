"""What a device on the network looks like from outside: a few TCP ports and its SSH greeting.

No login, no data sent; at most one short connection per port and hour (see NacSyncService).
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
from dataclasses import dataclass

PORTS = (22, 135, 445, 554, 3389, 9100, 62078)
WAIT = 1.0


@dataclass(frozen=True, slots=True)
class Fingerprint:
    open_ports: frozenset[int]
    ssh_banner: str | None = None


async def _probe(host: str, port: int, wait: float) -> tuple[bool, str | None]:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), wait)
    except OSError:  # refused, unreachable, timed out
        return False, None
    banner = None
    if port == 22:
        with contextlib.suppress(OSError, ValueError):
            line = await asyncio.wait_for(reader.readline(), wait)
            banner = line[:128].decode("ascii", "replace").strip() or None
    writer.close()
    return True, banner


async def identify(host: str, ports: tuple[int, ...] = PORTS, wait: float = WAIT) -> Fingerprint:
    address = ipaddress.ip_address(host)
    if not address.is_private or address.is_loopback or address.is_link_local:
        return Fingerprint(frozenset())
    results = await asyncio.gather(*(_probe(host, p, wait) for p in ports))
    found = {p: banner for p, (is_open, banner) in zip(ports, results, strict=True) if is_open}
    return Fingerprint(frozenset(found), found.get(22))
