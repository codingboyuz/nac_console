"""The network map: which switches are joined by which ports, from what each of them reports."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    name: str
    ip: str | None = None
    macs: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Report:
    """A neighbour as one switch describes it."""

    node: str
    protocol: str
    port: str
    name: str | None = None
    remote_port: str | None = None
    ip: str | None = None
    mac: str | None = None
    platform: str | None = None


@dataclass(frozen=True, slots=True)
class Stranger:
    """A neighbour that is not in the inventory."""

    id: str
    name: str
    ip: str | None
    mac: str | None
    platform: str | None


@dataclass(slots=True)
class Cable:
    a: str
    b: str
    a_port: str | None
    b_port: str | None
    protocols: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class Topology:
    strangers: list[Stranger]
    cables: list[Cable]


def _short(name: str) -> str:
    return name.strip().lower().split(".")[0]


class _Inventory:
    def __init__(self, nodes: Iterable[Node]) -> None:
        self.ip: dict[str, str] = {}
        self.mac: dict[str, str] = {}
        names: dict[str, set[str]] = defaultdict(set)
        for node in nodes:
            if node.ip:
                self.ip[node.ip] = node.id
            for mac in node.macs:
                self.mac[mac] = node.id
            names[_short(node.name)].add(node.id)
        # Two switches still called "Switch" cannot be told apart by name.
        self.name = {name: next(iter(ids)) for name, ids in names.items() if len(ids) == 1}

    def find(self, report: Report) -> str | None:
        found = self.ip.get(report.ip or "") or self.mac.get(report.mac or "")
        return found or (self.name.get(_short(report.name)) if report.name else None)


def _stranger(report: Report) -> Stranger:
    key = report.mac or report.ip or _short(report.name or "")
    name = report.name or report.ip or report.mac or "?"
    return Stranger(f"x:{key}", name, report.ip, report.mac, report.platform)


def build(
    nodes: list[Node], reports: Iterable[Report], sightings: Iterable[tuple[str, str, str]] = ()
) -> Topology:
    """``sightings`` are (switch, port, mac) rows of the MAC tables: they join switches that
    speak neither LLDP nor CDP."""
    inventory = _Inventory(nodes)
    strangers: dict[str, Stranger] = {}
    aliases: dict[str, str] = {}  # the same stranger told by CDP (name) and LLDP (address)
    cables: list[Cable] = []
    for report in sorted(reports, key=lambda r: (r.node, r.port, r.mac is None, r.ip is None)):
        other = inventory.find(report)
        if other == report.node:
            continue
        if other is None:
            made = _stranger(report)
            keys = [k for k in (report.mac, report.ip, _short(report.name or "")) if k]
            other = next((aliases[k] for k in keys if k in aliases), made.id)
            strangers.setdefault(other, made)
            for key in keys:
                aliases.setdefault(key, other)
        _join(cables, report.node, report.port, other, report.remote_port, report.protocol)
    _from_sightings(cables, inventory, sightings)
    return Topology(list(strangers.values()), cables)


def _join(
    cables: list[Cable], node: str, port: str, other: str, other_port: str | None, how: str
) -> None:
    """Both ends report the same cable, and maybe over both protocols: keep it once."""
    for c in cables:
        if (c.a, c.b) == (node, other):
            mine, theirs = c.a_port, c.b_port
        elif (c.b, c.a) == (node, other):
            mine, theirs = c.b_port, c.a_port
        else:
            continue
        if mine == port or (mine is None and theirs == other_port):
            c.protocols.add(how)
            if c.a == node:
                c.a_port, c.b_port = port, theirs or other_port
            else:
                c.b_port, c.a_port = port, theirs or other_port
            return
    cables.append(Cable(node, other, port, other_port, {how}))


def _from_sightings(
    cables: list[Cable], inventory: _Inventory, sightings: Iterable[tuple[str, str, str]]
) -> None:
    """A switch behind another one is seen too, so only a port that sees a single other switch
    says who is at its far end; pairs joined through others already are skipped."""
    seen: dict[tuple[str, str], set[str]] = defaultdict(set)
    for node, port, mac in sightings:
        other = inventory.mac.get(mac)
        if other is not None and other != node:
            seen[(node, port)].add(other)
    known = {(c.a, c.a_port) for c in cables} | {(c.b, c.b_port) for c in cables}
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        while parent.get(x, x) != x:
            x = parent[x]
        return x

    for c in cables:
        parent[root(c.a)] = root(c.b)
    for (node, port), others in sorted(seen.items()):
        if len(others) != 1 or (node, port) in known:
            continue
        (other,) = others
        if root(node) == root(other):
            continue
        back = [p for (n, p), o in seen.items() if n == other and node in o]
        cables.append(Cable(node, other, port, back[0] if len(back) == 1 else None, {"mac"}))
        parent[root(node)] = root(other)
