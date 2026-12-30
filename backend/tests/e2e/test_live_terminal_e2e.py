"""Live terminal: browser WebSocket -> API -> real SSH session with a mock switch."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import AsyncClient
from httpx_ws import WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from pydantic import SecretStr

from app.core.rbac import Role
from app.domain.platforms import Platform
from app.network.ports import ConnectionParams, DeviceProtocol
from app.services import terminal_service
from app.services.terminal_service import Escalation, screen_size
from tests.e2e.cisco_emulator import CiscoIosEmulator, CiscoState
from tests.e2e.mock_huawei import MockHuaweiSSH
from tests.e2e.test_cisco_ios_e2e import _register

pytestmark = pytest.mark.e2e


@pytest.fixture
def switch() -> Iterator[tuple[MockHuaweiSSH, CiscoState]]:
    state = CiscoState()
    with MockHuaweiSSH(lambda: CiscoIosEmulator(state)) as srv:
        yield srv, state


class Screen:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.text = ""

    async def until(self, wanted: str) -> str:
        async def read() -> None:
            while wanted not in self.text:
                self.text += (await self.ws.receive_bytes()).decode()

        await asyncio.wait_for(read(), 15)
        seen, self.text = self.text, ""
        return seen

    async def keys(self, data: str) -> None:
        await self.ws.send_text(json.dumps({"type": "input", "data": data}))


@asynccontextmanager
async def _socket(app: Any, client: AsyncClient, headers: Any, device: str) -> AsyncIterator[Any]:
    ticket = (await client.post("/api/v1/auth/ws-ticket", headers=headers)).json()["ticket"]
    async with (
        AsyncClient(transport=ASGIWebSocketTransport(app), base_url="http://testserver") as http,
        aconnect_ws(f"/api/v1/ws/devices/{device}/terminal?ticket={ticket}", http) as ws,
    ):
        await ws.send_text(json.dumps({"type": "open", "cols": 100, "rows": 40}))
        yield ws


async def _next(ws: Any) -> Any:
    return await asyncio.wait_for(ws.receive_json(), 15)


async def _audit(client: AsyncClient, headers: Any, operation: str) -> list[Any]:
    rows = await client.get(f"/api/v1/logs/audit?operation={operation}", headers=headers)
    return list(rows.json()["items"])


async def test_session_with_a_switch(
    app: Any, client: AsyncClient, auth_headers: Any, switch: Any
) -> None:
    srv, state = switch
    headers = await auth_headers(Role.NETWORK_ADMIN)
    device = await _register(client, headers, srv, state)
    async with _socket(app, client, headers, device) as ws:
        assert await _next(ws) == {"type": "ready"}
        screen = Screen(ws)
        shown = await screen.until("#")  # 'enable' was answered with the stored secret
        assert state.enable_secret not in shown
        await screen.keys("configure terminal\r")
        await screen.until("(config)#")
        for line, prompt in (("vlan 777", "-vlan)#"), ("name LIVE", "-vlan)#"), ("end", "01#")):
            await screen.keys(line + "\r")
            await screen.until(prompt)
        await ws.send_text(json.dumps({"type": "resize", "cols": 132, "rows": 50}))
        await ws.send_text("not json")
        await screen.keys("show vlan brief\r")
        assert "777" in await screen.until("LIVE")
    assert state.vlans[777] == "LIVE"

    for _ in range(50):
        if await _audit(client, headers, "device.terminal.close"):
            break
        await asyncio.sleep(0.1)
    assert (await _audit(client, headers, "device.terminal.open"))[0]["success"] is True
    rows = await _audit(client, headers, "device.terminal.command")
    commands = "\n".join(r["result_summary"] for r in reversed(rows)).split("\n")
    assert commands[-5:] == [
        "configure terminal",
        "vlan 777",
        "name LIVE",
        "end",
        "show vlan brief",
    ]
    assert not app.state.services.terminals._open[uuid.UUID(device)]


async def test_who_may_open_it(
    app: Any, client: AsyncClient, auth_headers: Any, switch: Any
) -> None:
    srv, state = switch
    admin = await auth_headers(Role.NETWORK_ADMIN)
    device = await _register(client, admin, srv, state)
    operator = await auth_headers(Role.OPERATOR)
    async with _socket(app, client, operator, device) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            await _next(ws)
    assert closed.value.code == 4403
    assert not srv.sessions


async def test_limit_idle_and_disabled_user(
    app: Any, client: AsyncClient, auth_headers: Any, switch: Any, monkeypatch: Any
) -> None:
    srv, state = switch
    headers = await auth_headers(Role.NETWORK_ADMIN)
    device = await _register(client, headers, srv, state)
    terminals = app.state.services.terminals
    monkeypatch.setattr(terminal_service, "_TICK_SECONDS", 0.05)
    terminals._per_device = 1
    async with _socket(app, client, headers, device) as ws:
        assert (await _next(ws))["type"] == "ready"
        async with _socket(app, client, headers, device) as second:
            refused = await _next(second)
        assert (refused["type"], refused["code"]) == ("error", "conflict")
        terminals.idle_seconds = 0
        assert await _end(ws) == "idle"

    terminals.idle_seconds = 900
    monkeypatch.setattr(terminal_service, "_RECHECK_SECONDS", 0.0)

    async def no(_: Any) -> bool:
        return False

    monkeypatch.setattr(type(terminals), "still_allowed", lambda self, p: no(p))
    async with _socket(app, client, headers, device) as ws:
        assert (await _next(ws))["type"] == "ready"
        assert await _end(ws) == "revoked"


async def _end(ws: Any) -> str:
    async def read() -> str:
        while True:
            event = await ws.receive()
            data = getattr(event, "data", None)
            if isinstance(data, str) and json.loads(data)["type"] == "end":
                return str(json.loads(data)["reason"])

    return await asyncio.wait_for(read(), 15)


async def test_switch_that_does_not_answer(
    app: Any, client: AsyncClient, auth_headers: Any, switch: Any
) -> None:
    srv, state = switch
    headers = await auth_headers(Role.NETWORK_ADMIN)
    device = await _register(client, headers, srv, state)
    resp = await client.patch(f"/api/v1/devices/{device}", json={"port": 1}, headers=headers)
    assert resp.status_code == 200, resp.text
    async with _socket(app, client, headers, device) as ws:
        refused = await _next(ws)
    assert refused["type"] == "error"
    assert (await _audit(client, headers, "device.terminal.open"))[0]["success"] is False


async def test_still_allowed_follows_the_account(
    app: Any, client: AsyncClient, auth_headers: Any
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    ticket = (await client.post("/api/v1/auth/ws-ticket", headers=headers)).json()["ticket"]
    services = app.state.services
    principal = await services.auth.redeem_ws_ticket(ticket)
    assert await services.terminals.still_allowed(principal)
    from dataclasses import replace

    assert not await services.terminals.still_allowed(replace(principal, role=Role.ADMIN))


def _params(platform: Platform, requires_super: bool) -> ConnectionParams:
    return ConnectionParams(
        "d", "192.0.2.1", 22, DeviceProtocol.SSH, platform=platform,
        super_password=SecretStr("s3cret"), requires_super=requires_super,
    )  # fmt: skip


def test_escalation_dialogue() -> None:
    cisco = Escalation(_params(Platform.CISCO_IOS, False))
    assert cisco.answer("\r\nSW1>") == b"enable\r"
    assert cisco.answer("enable\r\nPassword: ") == b"s3cret\r"
    assert cisco.answer("\r\nPassword: ") is None  # refused: never sent twice
    huawei = Escalation(_params(Platform.HUAWEI_VRP, True))
    assert huawei.answer("<SW1>") == b"super\r"
    assert Escalation(_params(Platform.HUAWEI_VRP, False)).answer("<SW1>") is None
    typed = Escalation(_params(Platform.CISCO_IOS, True))
    typed.cancel()
    assert typed.answer("SW1>") is None


def test_screen_size_is_bounded() -> None:
    assert screen_size({"cols": 9999, "rows": 1}) == (500, 5)
    assert screen_size({"cols": "x"}) == (120, 30)
