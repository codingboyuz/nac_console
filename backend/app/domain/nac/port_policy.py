"""Which VLAN an access port should be in, given the devices on it (pure, no I/O).

Used where the program itself moves ports, i.e. on switches without 802.1X / MAB. One port has
one VLAN, so a port is only moved when everything on it belongs in the same one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PortVerdict(StrEnum):
    OK = "ok"  # already where it belongs
    MOVE = "move"
    LEAVE = "leave"  # nothing is configured for this device
    NO_ISOLATION = "no_isolation_vlan"  # blocked, but there is no VLAN to put it in
    SEVERAL = "several_devices"  # devices that belong in different VLANs share the port


@dataclass(frozen=True, slots=True)
class PortDevice:
    mac: str
    vlan: int | None  # where the switch sees it now
    registered: bool = False
    assigned_vlan: int | None = None
    blocked: bool = False
    exempt: bool = False  # unknown, but it was there before unknown devices were isolated


@dataclass(frozen=True, slots=True)
class PortDecision:
    verdict: PortVerdict
    vlan: int | None = None


def wanted_vlan(device: PortDevice, isolation_vlan: int | None) -> int | None:
    if device.blocked:
        return isolation_vlan
    if not device.registered:
        return None if device.exempt else isolation_vlan
    return device.assigned_vlan


def decide_port(devices: list[PortDevice], isolation_vlan: int | None) -> PortDecision:
    wanted = {wanted_vlan(d, isolation_vlan) for d in devices}
    if not wanted or wanted == {None}:
        blocked = any(d.blocked for d in devices)
        return PortDecision(PortVerdict.NO_ISOLATION if blocked else PortVerdict.LEAVE)
    if len(wanted) > 1:
        return PortDecision(PortVerdict.SEVERAL)
    target = wanted.pop()
    if all(d.vlan == target for d in devices):
        return PortDecision(PortVerdict.OK, target)
    return PortDecision(PortVerdict.MOVE, target)
