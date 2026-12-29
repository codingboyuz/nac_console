"""A guest with a code, from the unknown device to the end of the time, on an emulated switch."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.core.rbac import Role
from app.models.nac import Endpoint, GuestVoucher
from app.repositories.uow import UnitOfWork
from tests.e2e.test_nac_devices_e2e import API, PC1, PC2, Console, console, lab

__all__ = ["console", "lab"]  # fixtures


def _browser(app: Any, ip: str) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, client=(ip, 40000)), base_url="http://testserver"
    )


async def _code(console: Console, **values: Any) -> dict[str, Any]:
    resp = await console.client.post(
        f"{API}/nac/guests/codes",
        json={"vlan": 30, "hours": 2, **values},
        headers=console.headers,
    )
    assert resp.status_code == 201, resp.text
    body: dict[str, Any] = resp.json()
    return body


async def test_guest_from_code_to_expiry(console: Console, lab: Any, app: Any) -> None:
    _, switch = lab
    await console.enable(isolation_vlan=99)
    switch.arp = {"192.0.2.61": PC1, "192.0.2.62": PC2}
    switch.plug(0, PC1)
    switch.plug(1, PC2)
    await console.sync()
    rows = {c["mac"]: c for c in (await console.get("/nac/candidates"))["items"]}
    ip = rows[PC1]["ip"]
    assert ip
    assert switch.vlan(0) == 99
    code = (await _code(console, note="meeting"))["code"]
    assert code not in str(await console.get("/nac/guests/codes"))

    async with _browser(app, ip) as guest, _browser(app, "192.0.2.250") as stranger:
        assert (await guest.get(f"{API}/guest")).json() == {"recognised": True, "until": None}
        assert (await stranger.get(f"{API}/guest")).json()["recognised"] is False
        wrong = await guest.post(f"{API}/guest", json={"code": "AAAA-AAAA", "name": "Ali"})
        assert wrong.status_code == 422
        # The code is not used up by somebody whose device is not known.
        away = await stranger.post(f"{API}/guest", json={"code": code, "name": "Vali"})
        assert away.status_code == 404
        typed = code.lower().replace("-", " ")
        done = await guest.post(f"{API}/guest", json={"code": typed, "name": "Ali"})
        assert done.status_code == 200, done.text
        await console.sync()
        assert switch.vlan(0) == 30
        assert switch.vlan(1) == 99
        assert (await guest.get(f"{API}/guest")).json()["until"] is not None

    (listed,) = await console.get("/nac/guests")
    assert (listed["mac"], listed["assigned_vlan"]) == (PC1, 30)
    assert listed["description"].startswith("Ali")
    (row,) = await console.get("/nac/guests/codes")
    assert row["used"] == 1
    async with _browser(app, rows[PC2]["ip"]) as second:
        full = await second.post(f"{API}/guest", json={"code": code, "name": "Vali"})
        assert full.status_code == 422  # one device per code

    assert await console.services.nac_devices.expire_guests() == 0
    past = datetime.now(UTC) - timedelta(seconds=1)
    async with UnitOfWork(app.state.db) as uow:
        await uow.session.execute(update(Endpoint).values(guest_until=past))
        await uow.commit()
    assert await console.services.nac_devices.expire_guests() == 1
    assert await console.get("/nac/guests") == []
    await console.sync()
    assert await console.waiting() >= {PC1}
    assert switch.vlan(0) == 99


async def test_operator_makes_a_guest_permanent(console: Console, lab: Any, app: Any) -> None:
    _, switch = lab
    switch.arp = {"192.0.2.61": PC1}
    switch.plug(0, PC1)
    await console.sync()
    ip = (await console.get("/nac/candidates"))["items"][0]["ip"]
    code = (await _code(console))["code"]
    async with _browser(app, ip) as guest:
        entered = await guest.post(f"{API}/guest", json={"code": code, "name": "Ali"})
        assert entered.status_code == 200
    await console.add(PC1, vlan=10)
    assert await console.get("/nac/guests") == []
    assert (await console.member(PC1))["assigned_vlan"] == 10


async def test_old_code_and_permissions(
    console: Console, lab: Any, app: Any, auth_headers: Any
) -> None:
    _, switch = lab
    switch.arp = {"192.0.2.61": PC1}
    switch.plug(0, PC1)
    await console.sync()
    ip = (await console.get("/nac/candidates"))["items"][0]["ip"]
    made = await _code(console)
    async with UnitOfWork(app.state.db) as uow:
        row = await uow.session.get(GuestVoucher, uuid.UUID(made["id"]))
        assert row is not None
        row.valid_until = datetime.now(UTC) - timedelta(minutes=1)
        await uow.commit()
    async with _browser(app, ip) as guest:
        old = await guest.post(f"{API}/guest", json={"code": made["code"], "name": "Ali"})
        assert old.status_code == 422
        bad_name = await guest.post(f"{API}/guest", json={"code": made["code"], "name": "<script>"})
        assert bad_name.status_code == 422
    reader = await auth_headers(Role.READ_ONLY)
    path = f"{API}/nac/guests/codes"
    denied = await console.client.post(path, json={"vlan": 30}, headers=reader)
    assert denied.status_code == 403
    gone = await console.client.delete(f"{path}/{made['id']}", headers=console.headers)
    assert gone.status_code == 204
    assert await console.get("/nac/guests/codes") == []
