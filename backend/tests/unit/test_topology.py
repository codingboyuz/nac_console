"""Neighbour output of every vendor, and the map drawn from it."""

from __future__ import annotations

from pathlib import Path

from app.domain.platforms import Platform
from app.domain.topology import Node, Report, build
from app.network.parsers.neighbors import Neighbor, parse_neighbors
from app.network.platforms import Q, adapter_for

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

IOS_CDP = """SW-01#show cdp neighbors detail
-------------------------
Device ID: SW-02.lab.local
Entry address(es):
  IP address: 192.0.2.12
Platform: Cisco IOSv,  Capabilities: Router Switch IGMP
Interface: GigabitEthernet0/0,  Port ID (outgoing port): GigabitEthernet0/1
Holdtime : 137 sec

Version :
Cisco IOS Software, vios_l2 Software, Version 15.2(20170321:233949)

advertisement version: 2
Management address(es):
  IP address: 192.0.2.12

-------------------------
Device ID: R1
Entry address(es):
  IP address: 192.0.2.1
Platform: Cisco 7206VXR,  Capabilities: Router
Interface: GigabitEthernet0/3,  Port ID (outgoing port): FastEthernet0/0
Holdtime : 150 sec

Total cdp entries displayed : 2
"""
IOS_LLDP = """------------------------------------------------
Local Intf: Gi0/0
Chassis id: 5254.0012.3456
Port id: Gi0/1
Port Description: GigabitEthernet0/1
System Name: SW-02.lab.local

System Description:
Cisco IOS Software, vios_l2 Software

Time remaining: 100 seconds
System Capabilities: B,R
Management Addresses:
    IP: 192.0.2.12
Vlan ID: 1

Total entries displayed: 1
"""
NXOS_LLDP = """Capability codes:
  (R) Router, (B) Bridge, (T) Telephone
Chassis id: 0011.2233.4455
Port id: Ethernet1/2
Local Port id: Eth1/1
Port Description: null
System Name: N9K-2
System Description: Cisco Nexus Operating System
Management Address: 192.0.2.22

Chassis id: 0011.2233.6677
Port id: 0011.2233.6677
Local Port id: Eth1/3
System Name: not advertised
Management Address: not advertised

Total entries displayed: 2
"""
NXOS_CDP = """----------------------------------------
Device ID:N9K-2(9ABCDEFGHIJ)
System Name: N9K-2

Interface address(es):
    IPv4 Address: 192.0.2.22
Platform: N9K-C93180YC, Capabilities: Router Switch
Interface: Ethernet1/1, Port ID (outgoing port): Ethernet1/2
"""
SMB_LLDP = """  Port        Device ID        Port ID      System Name    Capabilities  TTL
--------- ----------------- ------------- --------------- ------------ -----
gi1/0/1   00:11:22:33:44:55 gi1/0/24      SW-UPSTAIRS-LON B, R         95
                                          GNAME
gi1/0/2   00:11:22:33:44:66 eth0                          W            110
"""
TPLINK_LLDP = """LLDP Neighbor Information:
gigabitEthernet 1/0/1:
  Neighbor index 1:
  Chassis type:       MAC address
  Chassis ID:         00-11-22-33-44-77
  Port ID:            GigabitEthernet1/0/8
  System name:        TL-2
  Management address: 192.0.2.32
"""


def test_cisco_ios() -> None:
    first, second = parse_neighbors(IOS_CDP, "cdp")
    assert first == Neighbor(
        "cdp",
        "GigabitEthernet0/0",
        "SW-02.lab.local",
        "GigabitEthernet0/1",
        "192.0.2.12",
        None,
        "Cisco IOSv",
    )
    assert (second.name, second.port, second.mgmt_ip) == ("R1", "FastEthernet0/0", "192.0.2.1")
    (lldp,) = parse_neighbors(IOS_LLDP, "lldp")
    assert (lldp.local_interface, lldp.port) == ("GigabitEthernet0/0", "GigabitEthernet0/1")
    assert (lldp.chassis_mac, lldp.mgmt_ip) == ("52:54:00:12:34:56", "192.0.2.12")


def test_nexus() -> None:
    first, second = parse_neighbors(NXOS_LLDP, "lldp")
    assert (first.name, first.local_interface, first.mgmt_ip) == (
        "N9K-2",
        "Ethernet1/1",
        "192.0.2.22",
    )
    assert (second.name, second.chassis_mac) == (None, "00:11:22:33:66:77")
    (cdp,) = parse_neighbors(NXOS_CDP, "cdp")
    assert (cdp.name, cdp.mgmt_ip) == ("N9K-2", "192.0.2.22")


def test_small_business_tplink_and_huawei() -> None:
    first, second = parse_neighbors(SMB_LLDP, "lldp")
    assert (first.name, first.chassis_mac) == ("SW-UPSTAIRS-LONGNAME", "00:11:22:33:44:55")
    assert second.name is None
    (tp,) = parse_neighbors(TPLINK_LLDP, "lldp")
    assert (tp.name, tp.mgmt_ip, tp.chassis_mac) == ("TL-2", "192.0.2.32", "00:11:22:33:44:77")
    text = (FIXTURES / "huawei/s5735_v200r019/display_lldp_neighbor_brief.txt").read_text()
    assert [n.name for n in parse_neighbors(text, "lldp")] == [
        "AP-Floor1-01",
        "SW-Core-02",
        "SW-Core-02",
        "CE-01",
    ]


def test_nothing_useful() -> None:
    for text in (None, "", "% LLDP is not enabled", "% Invalid input detected at '^' marker."):
        assert parse_neighbors(text, "lldp") == []


def test_commands_are_read_only() -> None:
    for platform in Platform:
        adapter = adapter_for(platform)
        for query in (Q.LLDP, Q.CDP):
            if adapter.supports(query):
                verdict = adapter.classifier.classify_exec(adapter.command(query))
                assert verdict.category.value == "SAFE", (platform, query)


A = Node("a", "SW-A", "192.0.2.1", frozenset({"00:00:5e:00:00:0a"}))
B = Node("b", "sw-b.lab", "192.0.2.2", frozenset({"00:00:5e:00:00:0b"}))
C = Node("c", "SW-C", "192.0.2.3", frozenset({"00:00:5e:00:00:0c"}))


def test_one_cable_told_four_times() -> None:
    result = build(
        [A, B],
        [
            Report("a", "lldp", "Gi1", "SW-B", "Gi2", mac="00:00:5e:00:00:0b"),
            Report("a", "cdp", "Gi1", "SW-B.lab", "Gi2", ip="192.0.2.2"),
            Report("b", "lldp", "Gi2", "SW-A", "Gi1"),
            Report("b", "cdp", "Gi2", "SW-A", "Gi1"),
        ],
    )
    assert result.strangers == []
    (cable,) = result.cables
    assert (cable.a, cable.a_port, cable.b, cable.b_port) == ("a", "Gi1", "b", "Gi2")
    assert cable.protocols == {"lldp", "cdp"}


def test_two_cables_between_the_same_switches() -> None:
    result = build([A, B], [Report("a", "lldp", p, "SW-B", p) for p in ("Gi1", "Gi2")])
    assert len(result.cables) == 2


def test_strangers_are_one_node_across_protocols() -> None:
    result = build(
        [A, B],
        [
            Report("a", "lldp", "Gi5", "AP-1", mac="00:00:5e:00:00:99", ip="192.0.2.50"),
            Report("a", "cdp", "Gi5", "AP-1", ip="192.0.2.50"),
            Report("b", "cdp", "Gi9", "AP-1"),
        ],
    )
    assert [s.name for s in result.strangers] == ["AP-1"]
    assert len(result.cables) == 2


def test_equal_names_are_not_guessed() -> None:
    twins = [Node("a", "Switch", "192.0.2.1"), Node("b", "Switch", "192.0.2.2")]
    result = build([*twins, C], [Report("c", "cdp", "Gi1", "Switch")])
    assert [s.name for s in result.strangers] == ["Switch"]


def test_mac_tables_join_silent_switches() -> None:
    """A - B - C in a row without LLDP: A sees both others on one port, the ends see... all."""
    rows = [
        ("a", "Gi1", "00:00:5e:00:00:0b"),
        ("a", "Gi1", "00:00:5e:00:00:0c"),
        ("b", "Gi1", "00:00:5e:00:00:0a"),
        ("b", "Gi2", "00:00:5e:00:00:0c"),
        ("c", "Gi1", "00:00:5e:00:00:0a"),
        ("c", "Gi1", "00:00:5e:00:00:0b"),
    ]
    result = build([A, B, C], [], rows)
    pairs = {tuple(sorted((c.a, c.b))): c for c in result.cables}
    assert set(pairs) == {("a", "b"), ("b", "c")}
    assert all(c.protocols == {"mac"} for c in result.cables)
    assert pairs[("a", "b")].b_port == "Gi1"
