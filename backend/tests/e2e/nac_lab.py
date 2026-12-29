"""A Cisco access switch whose tables follow what is plugged into it."""

from __future__ import annotations

from tests.e2e.cisco_emulator import CRLF, CiscoIosEmulator, CiscoState

UPLINK = "GigabitEthernet1/3"
SWITCH_MAC = "5254.0000.{:04x}"


class PluggableSwitch:
    def __init__(self, ports: int = 6) -> None:
        self.state = CiscoState(hostname="SW-EDGE")
        self.names = [f"GigabitEthernet0/{n}" for n in range(ports)]
        self.state.interfaces = {n: [] for n in self.names}
        self.state.interfaces[UPLINK] = ["switchport mode trunk"]
        self.state.vlans = {1: "default", 10: "STAFF"}
        self.plugged: dict[str, list[str]] = {UPLINK: ["00:11:22:33:44:55"]}
        self.silent: set[str] = set()
        self.arp: dict[str, str] = {}
        self.cdp = ""
        self.render()

    def emulator(self) -> CiscoIosEmulator:
        self.render()
        return CiscoIosEmulator(self.state)

    def plug(self, port: int, *macs: str) -> None:
        self.plugged[self.names[port]] = list(macs)

    def unplug(self, port: int) -> None:
        self.plugged.pop(self.names[port], None)

    def vlan(self, port: int) -> int:
        return self._vlan(self.names[port])

    def _vlan(self, name: str) -> int:
        for line in self.state.interfaces[name]:
            if line.startswith("switchport access vlan "):
                return int(line.rsplit(" ", 1)[1])
        return 1

    def render(self) -> None:
        status = [
            "",
            "Port      Name               Status       Vlan       Duplex  Speed Type",
        ]
        table = [
            "          Mac Address Table",
            "-------------------------------------------",
            "",
            "Vlan    Mac Address       Type        Ports",
            "----    -----------       --------    -----",
            " All    0100.0ccc.cccc    STATIC      CPU",
        ]
        detail: list[str] = []
        for i, name in enumerate([*self.names, UPLINK]):
            short = name.replace("GigabitEthernet", "Gi")
            up = name in self.plugged
            trunk = "switchport mode trunk" in self.state.interfaces[name]
            vlan = "trunk" if trunk else str(self._vlan(name))
            word = "connected" if up else "notconnect"
            status.append(f"{short:<10}{'':<19}{word:<13}{vlan:<11}a-full   auto RJ45")
            line = "up" if up else "down"
            detail += [
                f"{name} is {line}, line protocol is {line}",
                f"  Hardware is iGbE, address is {SWITCH_MAC.format(i)} (bia {SWITCH_MAC.format(i)})",
                "  Full Duplex, Auto Speed, link type is auto, media type is RJ45",
            ]
            for mac in self.plugged.get(name, []):
                if mac in self.silent:
                    continue
                raw = mac.replace(":", "")
                dotted = f"{raw[:4]}.{raw[4:8]}.{raw[8:]}"
                table.append(
                    f"{1 if trunk else self._vlan(name):>4}    {dotted}    DYNAMIC     {short}"
                )
        arp = ["Protocol  Address          Age (min)  Hardware Addr   Type   Interface"]
        for ip, mac in self.arp.items():
            raw = mac.replace(":", "")
            arp.append(
                f"Internet  {ip:<16} 5          {raw[:4]}.{raw[4:8]}.{raw[8:]}  ARPA   Vlan1"
            )
        self.state.outputs.update(
            {
                "show interfaces status": CRLF.join(status),
                "show interfaces": CRLF.join(detail),
                "show mac address-table": CRLF.join(table),
                "show ip arp": CRLF.join(arp),
                "show cdp neighbors detail": self.cdp.replace("\n", CRLF),
            }
        )
