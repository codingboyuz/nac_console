"""MAC search patterns, the port decision, vendor lookup, profiling and the DHCP reader."""

from __future__ import annotations

import struct

import pytest

from app.domain.mac import InvalidMac, mac_likes, mac_matches
from app.domain.nac.oui import vendor_of
from app.domain.nac.port_policy import PortDecision, PortDevice, PortVerdict, decide_port
from app.domain.nac.profiling import ProfileSignals, profile
from app.network.dhcp_probe import parse_dhcp
from app.network.identify import identify
from app.network.parsers.interface_config import InterfaceConfig
from app.network.platforms.cisco_ios.parsers import parse_interface_brief
from app.services.nac_enforcer import RADIUS_PORT, TRUNK, access_vlan, refusal

MAC = "50:00:00:0a:3a:7f"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("3a7f", True),  # the end, as printed on the label
        ("3A:7F", True),
        ("5000", True),  # the beginning
        ("5000*", True),
        ("50-00-00*", True),
        ("*3a7f", True),
        ("50*7f", True),
        ("5000.000a.3a7f", True),
        ("50:00:00:0a:3a:7?", True),
        ("*", True),
        ("000a", False),  # only in the middle
        ("*000a*", True),
        ("3a7f*", False),
        ("*5000", False),
        ("5000000a3a70", False),
    ],
)
def test_partial_mac(text: str, found: bool) -> None:
    assert mac_matches(MAC, text) is found


@pytest.mark.parametrize("text", ["", "  ", "xyz", "50%", "5_", "5000000a3a7f11", "a" * 40])
def test_bad_mac_search(text: str) -> None:
    with pytest.raises(InvalidMac):
        mac_likes(text)


def test_likes_have_no_foreign_wildcards() -> None:
    assert mac_likes("5000*") == ["5000%"]
    assert mac_likes("3a7f") == ["3a7f%", "%3a7f"]
    assert mac_likes("**3a**") == ["%3a%"]


def _member(vlan: int, assigned: int | None = 30, mac: str = MAC) -> PortDevice:
    return PortDevice(mac, vlan, registered=True, assigned_vlan=assigned)


STRANGER = PortDevice("50:00:00:0b:00:01", 1)
BLOCKED = PortDevice("50:00:00:0c:00:01", 1, registered=True, assigned_vlan=30, blocked=True)


@pytest.mark.parametrize(
    ("devices", "isolation", "expected"),
    [
        ([_member(1)], None, PortDecision(PortVerdict.MOVE, 30)),
        ([_member(30)], None, PortDecision(PortVerdict.OK, 30)),
        ([_member(1, None)], 99, PortDecision(PortVerdict.LEAVE)),
        ([STRANGER], None, PortDecision(PortVerdict.LEAVE)),
        ([STRANGER], 99, PortDecision(PortVerdict.MOVE, 99)),
        ([PortDevice(MAC, 1, exempt=True)], 99, PortDecision(PortVerdict.LEAVE)),
        ([BLOCKED], None, PortDecision(PortVerdict.NO_ISOLATION)),
        ([BLOCKED], 99, PortDecision(PortVerdict.MOVE, 99)),
        ([_member(1), _member(1, 30, "50:00:00:0a:00:02")], None, PortDecision(PortVerdict.MOVE, 30)),
        ([_member(1), _member(1, 40, "50:00:00:0a:00:02")], None, PortDecision(PortVerdict.SEVERAL)),
        ([_member(1), STRANGER], None, PortDecision(PortVerdict.SEVERAL)),
        ([_member(30), STRANGER], 99, PortDecision(PortVerdict.SEVERAL)),
        ([], 99, PortDecision(PortVerdict.LEAVE)),
    ],
)  # fmt: skip
def test_port_decision(
    devices: list[PortDevice], isolation: int | None, expected: PortDecision
) -> None:
    assert decide_port(devices, isolation) == expected


def test_live_configuration_can_refuse() -> None:
    assert refusal(InterfaceConfig(link_type="trunk")) == TRUNK
    assert refusal(InterfaceConfig(trunk_allowed={10})) == TRUNK
    assert refusal(InterfaceConfig(hybrid_tagged={10})) == TRUNK
    assert refusal(InterfaceConfig(lines=["authentication port-control auto"])) == RADIUS_PORT
    assert refusal(InterfaceConfig(link_type="access", lines=["switchport mode access"])) is None
    assert access_vlan(InterfaceConfig()) == 1
    assert access_vlan(InterfaceConfig(default_vlan=30)) == 30


def test_vendor_lookup() -> None:
    assert vendor_of("00:0c:29:01:02:03") == "VMware"
    assert vendor_of("02:0c:29:01:02:03") is None  # randomized
    assert vendor_of("00:00:00:00:00:00") is not None


def test_profile_from_ports_and_banner() -> None:
    windows = profile(ProfileSignals(MAC, open_ports=frozenset({135, 445, 3389})))
    assert (windows.os, windows.device_type) == ("Windows", "workstation")
    assert windows.reasons[-1] == "open port 135"
    linux = profile(
        ProfileSignals(
            MAC, open_ports=frozenset({22, 445}), ssh_banner="SSH-2.0-OpenSSH_9.6p1 Ubuntu"
        )
    )
    assert linux.os == "Linux"  # file sharing alone would say Windows
    camera = profile(ProfileSignals("44:19:b6:00:00:01", open_ports=frozenset({554})))
    assert camera.device_type == "camera"
    assert profile(ProfileSignals("50:00:00:0a:3a:7f")).os is None


def _dhcp(kind: int, *options: bytes, ciaddr: bytes = bytes(4), op: int = 1) -> bytes:
    head = struct.pack("!BBBBIHH", op, 1, 6, 0, 7, 0, 0) + ciaddr + bytes(12)
    chaddr = bytes.fromhex(MAC.replace(":", "")) + bytes(10)
    body = head + chaddr + bytes(192) + b"\x63\x82\x53\x63" + bytes([53, 1, kind])
    return body + b"".join(options) + b"\xff"


def _opt(code: int, value: bytes) -> bytes:
    return bytes([code, len(value)]) + value


def test_dhcp_request_is_read() -> None:
    prl = bytes([1, 3, 6, 15, 31, 33, 43, 44, 46, 47, 119, 121, 249, 252])
    found = parse_dhcp(
        _dhcp(
            3,
            _opt(50, bytes([192, 0, 2, 55])),
            _opt(12, b"PC-01\x00\x1b[31m"),
            _opt(60, b"MSFT 5.0"),
            _opt(55, prl),
        )
    )
    assert found is not None
    assert (found.mac, found.ip, found.vendor_class) == (MAC, "192.0.2.55", "MSFT 5.0")
    assert found.hostname == "PC-01[31m"  # control characters are dropped
    result = profile(
        ProfileSignals(MAC, dhcp_prl=found.parameter_list, vendor_class=found.vendor_class)
    )
    assert result.os == "Windows"


def test_dhcp_noise_is_ignored() -> None:
    assert parse_dhcp(b"") is None
    assert parse_dhcp(b"\x01" * 400) is None
    assert parse_dhcp(_dhcp(3, op=2)) is None  # a server's answer
    assert parse_dhcp(_dhcp(7)) is None  # RELEASE
    assert parse_dhcp(_dhcp(3)[:-1] + b"\x0c\xff") is not None  # cut off in an option
    discover = parse_dhcp(_dhcp(1, _opt(50, bytes([192, 0, 2, 55]))))
    assert discover is not None
    assert discover.ip is None  # only a wish


async def test_public_and_local_addresses_are_not_probed() -> None:
    for host in ("8.8.8.8", "127.0.0.1", "169.254.1.1"):
        assert (await identify(host, wait=0.05)).open_ports == frozenset()


def test_cisco_status_has_the_vlan() -> None:
    text = (
        "\nPort      Name               Status       Vlan       Duplex  Speed Type\n"
        "Gi0/0                        connected    1            a-full   auto RJ45\n"
        "Gi0/1     PC-1               notconnect   30             auto   auto RJ45\n"
        "Gi0/2                        connected    trunk        a-full   auto RJ45\n"
        "Gi0/3                        connected    routed       a-full   auto RJ45\n"
    )
    rows = {r.name[-1]: (r.vlan, r.link_type) for r in parse_interface_brief(text)}
    assert rows == {
        "0": (1, "access"),
        "1": (30, "access"),
        "2": (None, "trunk"),
        "3": (None, None),
    }
