"""LLDP / CDP neighbours of a switch, from the output of any supported vendor.

Understood: Cisco IOS / NX-OS "show lldp|cdp neighbors detail", the bordered-column table of Cisco
SMB "show lldp neighbors", TP-Link "LLDP Neighbor Information" blocks and the Huawei brief table.
Unknown text gives an empty list, never an error.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from app.domain.interfaces import InvalidInterfaceName, normalize_interface
from app.network.parsers.common import safe_interface, safe_mac
from app.network.parsers.lldp import parse_lldp_neighbors_brief

_CDP_PORTS = re.compile(r"^Interface:\s*([^,]+),\s*Port ID \(outgoing port\):\s*(.+)$", re.I)
_FIELD = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 ()/_-]*?)\s*(?::|\s-\s)\s*(.*)$")
_PORT_LINE = re.compile(r"^\s*([A-Za-z]+(?:[Ee]thernet)?\s?\d+(?:/\d+)+)\s*:?\s*$")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_DASHES = re.compile(r"^\s*-{3,}\s*$")
_KEYS = {
    "local intf": "local",
    "local port id": "local",
    "local interface": "local",
    "chassis id": "chassis",
    "port id": "port",
    "system name": "name",
    "device id": "name",
    "platform": "platform",
}


@dataclass(frozen=True, slots=True)
class Neighbor:
    protocol: str  # lldp | cdp
    local_interface: str
    name: str | None = None
    port: str | None = None
    mgmt_ip: str | None = None
    chassis_mac: str | None = None
    platform: str | None = None


def _clean(value: str | None, limit: int = 128) -> str | None:
    """Names are chosen by the neighbour, which may be anybody: printable and short."""
    text = "".join(c for c in value or "" if c.isprintable()).strip()[:limit]
    return None if not text or text.lower() in {"not advertised", "null", "-", "n/a"} else text


def _ip(text: str) -> str | None:
    for found in _IPV4.findall(text):
        try:
            address = ipaddress.IPv4Address(found)
        except ValueError:
            continue
        if not (address.is_unspecified or address.is_loopback or address.is_multicast):
            return str(address)
    return None


def _build(protocol: str, raw: dict[str, str]) -> Neighbor | None:
    try:
        local = normalize_interface(raw.get("local", ""))
    except InvalidInterfaceName:
        return None
    name = _clean(raw.get("name"))
    chassis = safe_mac(raw.get("chassis"))
    if name and safe_mac(name):
        name, chassis = None, chassis or safe_mac(name)
    if name:
        name = re.sub(r"\([A-Z0-9]{8,}\)$", "", name)  # NX-OS appends the serial number
    mgmt_ip = raw.get("ip")
    if not (name or chassis or mgmt_ip):
        return None
    port = _clean(raw.get("port"), 64)
    return Neighbor(
        protocol=protocol,
        local_interface=local,
        name=name,
        port=safe_interface(port) if port else None,
        mgmt_ip=mgmt_ip,
        chassis_mac=chassis,
        platform=_clean(raw.get("platform")),
    )


def _blocks(protocol: str, lines: list[str]) -> list[Neighbor]:
    found: list[Neighbor] = []
    current: dict[str, str] = {}
    port_line: str | None = None  # TP-Link names the port once, above its neighbours

    def close() -> None:
        nonlocal current
        if port_line and current:
            current.setdefault("local", port_line)
        if (made := _build(protocol, current)) is not None:
            found.append(made)
        current = {}

    describing = False
    for line in lines:
        if _DASHES.match(line):
            close()
            continue
        if match := _PORT_LINE.match(line):
            close()
            port_line = match.group(1)
            continue
        if match := _CDP_PORTS.match(line.strip()):
            current["local"], current["port"] = match.group(1).strip(), match.group(2).strip()
            continue
        match = _FIELD.match(line)
        if match is None:
            if describing and line.strip():
                current.setdefault("platform", line.strip())
                describing = False
            continue
        label, value = match.group(1).strip().lower(), match.group(2).strip()
        describing = label == "system description" and not value
        if label == "system description" and value:
            current.setdefault("platform", value)
        key = _KEYS.get(label)
        starts = (key == "chassis" and "chassis" in current) or (
            key == "name" and protocol == "cdp" and "name" in current and label == "device id"
        )
        if starts:  # NX-OS separates neighbours by an empty line only
            close()
        if key is not None:
            if key == "platform":
                value = value.split(",")[0]
            current.setdefault(key, value)
        elif "ip" not in current and ("address" in label or label in {"ip", "ipv4"}):
            if address := _ip(value):
                current["ip"] = address
    close()
    return found


def _table(lines: list[str]) -> list[Neighbor]:
    """Columns as wide as the dashes under the header; a long cell continues on the next line."""
    for at, line in enumerate(lines):
        if at and re.fullmatch(r"\s*-{2,}(\s+-{2,}){2,}\s*", line):
            break
    else:
        return []
    spans = [m.span() for m in re.finditer(r"-+", lines[at])]
    ends = [*(s for s, _ in spans[1:]), None]

    def cells(line: str) -> list[str]:
        return [line[s:e].strip() for (s, _), e in zip(spans, ends, strict=True)]

    names = {"port": "local", "device id": "chassis", "port id": "port", "system name": "name"}
    header = [names.get(c.lower()) for c in cells(lines[at - 1])]
    if "local" not in header:
        return []
    rows: list[list[str]] = []
    for line in lines[at + 1 :]:
        if not line.strip():
            continue
        row = cells(line)
        if row[0]:
            rows.append(row)
        elif rows:
            rows[-1] = [a + b for a, b in zip(rows[-1], row, strict=True)]
    made = (
        _build("lldp", {k: v for k, v in zip(header, row, strict=True) if k and v}) for row in rows
    )
    return [n for n in made if n is not None]


def parse_neighbors(text: str | None, protocol: str) -> list[Neighbor]:
    if not text:
        return []
    lines = [line.rstrip() for line in text.replace("\r", "").split("\n")]
    if re.search(r"Neighbor\s+(Intf|Interface|Dev)", text):
        return [
            Neighbor("lldp", n.local_interface, _clean(n.neighbor_device), n.neighbor_interface)
            for n in parse_lldp_neighbors_brief(text)
        ]
    found = _table(lines) or _blocks(protocol, lines)
    unique = {(n.local_interface, n.name, n.chassis_mac, n.port): n for n in found}
    return list(unique.values())
