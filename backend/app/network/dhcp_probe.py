"""Reads the DHCP requests devices send (RFC 2131 / 2132). It listens only and never answers.

Switches forward them when this server is given as an extra helper address next to the real DHCP
server; requests from the server's own network segment arrive by themselves.
"""

from __future__ import annotations

import asyncio
import ipaddress
from collections.abc import Callable
from dataclasses import dataclass

_COOKIE = b"\x63\x82\x53\x63"
_OPTIONS_AT = 240
_BOOTREQUEST = 1
_DISCOVER, _REQUEST, _INFORM = 1, 3, 8


@dataclass(frozen=True, slots=True)
class DhcpRequest:
    mac: str
    ip: str | None
    hostname: str | None
    vendor_class: str | None
    parameter_list: str | None


def _options(data: bytes) -> dict[int, bytes]:
    found: dict[int, bytes] = {}
    at = _OPTIONS_AT
    while at < len(data):
        code = data[at]
        if code == 255:
            break
        if code == 0:
            at += 1
            continue
        if at + 1 >= len(data):
            break
        size = data[at + 1]
        found[code] = found.get(code, b"") + data[at + 2 : at + 2 + size]
        at += 2 + size
    return found


def _text(raw: bytes | None, limit: int) -> str | None:
    """Option text comes from an unknown device: printable characters only."""
    if not raw:
        return None
    text = "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable())
    return text.replace("\ufffd", "").strip()[:limit] or None


def parse_dhcp(data: bytes) -> DhcpRequest | None:
    """None for anything but a client's own request on Ethernet."""
    if len(data) < _OPTIONS_AT + 3 or data[0] != _BOOTREQUEST or data[1:3] != b"\x01\x06":
        return None
    if data[236:240] != _COOKIE:
        return None
    options = _options(data)
    kind = options.get(53, b"")[:1]
    if kind not in {bytes([_DISCOVER]), bytes([_REQUEST]), bytes([_INFORM])}:
        return None
    mac = ":".join(f"{b:02x}" for b in data[28:34])
    if mac == "00:00:00:00:00:00" or data[28] & 1:
        return None
    ip = data[12:16] if any(data[12:16]) else options.get(50, b"")
    # A DISCOVER only asks for the address of last time; the server may give another one.
    sure = kind != bytes([_DISCOVER]) and len(ip) == 4 and any(ip)
    return DhcpRequest(
        mac=mac,
        ip=str(ipaddress.IPv4Address(ip)) if sure else None,
        hostname=_text(options.get(12), 63),
        vendor_class=_text(options.get(60), 128),
        parameter_list=",".join(str(b) for b in options.get(55, b"")[:128]) or None,
    )


class DhcpListener(asyncio.DatagramProtocol):
    def __init__(self, on_request: Callable[[DhcpRequest], None]) -> None:
        self._on_request = on_request

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if (request := parse_dhcp(data)) is not None:
            self._on_request(request)
