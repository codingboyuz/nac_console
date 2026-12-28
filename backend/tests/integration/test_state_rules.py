"""Rules that keep the console truthful: unused ports, closed alerts, recovery messages, local
time in policies, sessions after a switch reboot, routine jobs, long histories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select, update

from app.api.v1.ws import GroupScope
from app.core.exceptions import DeviceUnreachable, NotFound
from app.core.rbac import Role
from app.domain.identity import Principal
from app.models.audit import AuditLog
from app.models.device import Device, DeviceGroup
from app.models.job import Job
from app.models.monitoring import AlertDelivery, MetricSample
from app.models.nac import Endpoint
from app.models.network_state import Interface
from app.network.snmp import oids
from app.repositories.base import ListQuery
from app.repositories.uow import UnitOfWork
from app.schemas.auth import UserCreate
from app.schemas.devices import CredentialCreate
from app.services.monitoring_service import MAX_POINTS, Point, thin_out
from app.services.notifications import ChannelError, Notification
from tests.conftest import TEST_PASSWORD, make_settings
from tests.e2e.snmp_simulator import SnmpSimulator, huawei_switch_mib
from tests.fakes import FakeLab, install

TOKEN = {"X-Internal-Token": "test-internal-token-" + "y" * 32}
PORT = "GigabitEthernet0/0/2"
UP, DOWN, SHUT = (1, 1), (1, 2), (2, 2)


class Recorder:
    name = "webhook"

    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def send(self, note: Notification, destination: dict[str, Any]) -> None:
        self.sent.append(note)


@pytest.fixture
def recorder(app: Any) -> Recorder:
    channel = Recorder()
    app.state.services.alerts.channels = {"webhook": channel}
    return channel


async def _device(app: Any, **extra: Any) -> uuid.UUID:
    values = {"hostname": "SW-01", "mgmt_ip": "127.0.0.1", "protocol": "ssh", "port": 22, **extra}
    async with UnitOfWork(app.state.services.db) as uow:
        row = Device(**values)
        uow.session.add(row)
        await uow.commit()
        return row.id


async def _row(app: Any, device_id: uuid.UUID) -> Device:
    async with UnitOfWork(app.state.services.db) as uow:
        row = await uow.session.get(Device, device_id)
        assert row is not None
        return row


async def _open_types(client: AsyncClient, headers: dict[str, str]) -> list[str]:
    items = (await client.get("/api/v1/alerts?state=FIRING", headers=headers)).json()["items"]
    return [a["alert_type"] for a in items]


async def test_port_alert_life(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    s = app.state.services
    with SnmpSimulator(huawei_switch_mib(0, port2=DOWN)) as sim:
        cred = await client.post(
            "/api/v1/credentials",
            json={"name": "snmp", "kind": "snmp_v2c", "community": sim.community},
            headers=headers,
        )
        dev = await _device(
            app, snmp_port=sim.port, snmp_credential_id=uuid.UUID(cred.json()["id"])
        )

        async def poll(state: tuple[int, int]) -> list[str]:
            sim.load(huawei_switch_mib(0, port2=state))
            await s.monitoring.poll(None, await _row(app, dev), "interfaces")
            return await _open_types(client, headers)

        # A socket nobody has used yet is not an outage, however often it is polled.
        assert await poll(DOWN) == []
        assert await poll(DOWN) == []
        assert await poll(UP) == []
        assert await poll(DOWN) == ["interface_down"]
        await s.alerts.drain()
        assert await poll(UP) == []
        await s.alerts.drain()
        assert [n.text.split(":")[0] for n in recorder.sent] == [
            f"Huawei SW-01 {PORT} is DOWN",
            "RESOLVED",
        ]
        assert [n.payload["state"] for n in recorder.sent] == ["FIRING", "RESOLVED"]
        # Shutting the port on purpose closes the alert, although it is not sampled any more.
        assert await poll(DOWN) == ["interface_down"]
        assert await poll(SHUT) == []
        assert await poll(DOWN) == []
        # An alert outlives an emptied Redis and still closes.
        await poll(UP)
        assert await poll(DOWN) == ["interface_down"]
        await s.redis.flushall()
        assert await poll(UP) == []
    await s.alerts.drain()


async def test_disabled_rule_is_listed_and_closes_its_alerts(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    s = app.state.services
    device = await _row(app, await _device(app))
    rule = {
        "name": "hot",
        "alert_type": "high_temperature",
        "metric": "temperature",
        "threshold": 60,
    }
    assert (await client.put("/api/v1/alert-rules", json=rule, headers=headers)).is_success
    await s.alerts.process_sample(device, "temperature", 75.0)
    assert await _open_types(client, headers) == ["high_temperature"]
    await client.put("/api/v1/alert-rules", json={**rule, "enabled": False}, headers=headers)
    assert await _open_types(client, headers) == []
    await s.alerts.process_sample(device, "temperature", 75.0)
    assert await _open_types(client, headers) == []
    rules = (await client.get("/api/v1/alert-rules", headers=headers)).json()
    assert {r["name"]: r["enabled"] for r in rules}["hot"] is False
    # Switched on again it starts afresh instead of believing that it is still firing.
    await client.put("/api/v1/alert-rules", json=rule, headers=headers)
    await s.alerts.process_sample(device, "temperature", 75.0)
    assert await _open_types(client, headers) == ["high_temperature"]
    await s.alerts.drain()


async def test_deleting_a_device_closes_its_alerts(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    headers = await auth_headers(Role.ADMIN)
    s = app.state.services
    dev = await _device(app)
    await s.alerts.open("device_offline", await _row(app, dev), "SW-01 is unreachable")
    assert (await client.delete(f"/api/v1/devices/{dev}", headers=headers)).status_code == 204
    assert await _open_types(client, headers) == []
    await s.alerts.drain()
    assert [n.payload["state"] for n in recorder.sent] == ["FIRING"]


async def test_rejected_login_is_not_called_unreachable(app: Any, recorder: Recorder) -> None:
    s = app.state.services
    dev = str(await _device(app))
    await s.events.emit("device_offline", device_id=dev, status="AUTH_FAILED")
    await s.alerts.drain()
    assert recorder.sent[0].text == "Huawei SW-01 rejects the saved login"


async def _radius(client: AsyncClient, kind: str, **attrs: str) -> None:
    body = {
        k.replace("_", "-"): {"type": "string", "value": [v]}
        for k, v in {"NAS_IP_Address": "192.0.2.77", "Acct_Status_Type": kind, **attrs}.items()
    }
    resp = await client.post("/internal/v1/radius/accounting", json=body, headers=TOKEN)
    assert resp.status_code == 204, resp.text


async def _sessions(client: AsyncClient, headers: dict[str, str]) -> dict[str, tuple[str, int]]:
    rows = (await client.get("/api/v1/nac/sessions?active=false", headers=headers)).json()
    return {r["acct_session_id"]: (r["status"], r["input_octets"]) for r in rows}


async def test_sessions_follow_the_switch(client: AsyncClient, auth_headers: Any) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    a, b = {"Calling_Station_Id": "00-11-22-33-44-01"}, {"Calling_Station_Id": "00-11-22-33-44-02"}
    await _radius(client, "Start", Acct_Session_Id="1", **a)
    await _radius(
        client,
        "Interim-Update",
        Acct_Session_Id="1",
        Acct_Input_Octets="5",
        Acct_Input_Gigawords="2",
        **a,
    )
    assert await _sessions(client, headers) == {"1": ("ACTIVE", 2 * 2**32 + 5)}
    # The Stop of session 1 was lost; the same client starts another one.
    await _radius(client, "Start", Acct_Session_Id="2", **a)
    await _radius(client, "Start", Acct_Session_Id="3", **b)
    assert {k: v[0] for k, v in (await _sessions(client, headers)).items()} == {
        "1": "STOPPED",
        "2": "ACTIVE",
        "3": "ACTIVE",
    }
    # A repeated Start that arrives after the session ended must not revive it.
    await _radius(client, "Start", Acct_Session_Id="1", **a)
    assert (await _sessions(client, headers))["1"][0] == "STOPPED"
    assert (await _sessions(client, headers))["2"][0] == "ACTIVE"
    # The switch reboots: no client, no session id, no Stop for anybody. Then ids start over.
    await _radius(client, "Accounting-On")
    assert {v[0] for v in (await _sessions(client, headers)).values()} == {"STOPPED"}
    await _radius(client, "Start", Acct_Session_Id="1", **b)
    active = (await client.get("/api/v1/nac/sessions", headers=headers)).json()
    assert [(r["acct_session_id"], r["mac"]) for r in active] == [("1", "00:11:22:33:44:02")]
    assert active[0]["stopped_at"] is None
    # Power was cut, nothing was reported: the id now belongs to somebody else.
    await _radius(client, "Start", Acct_Session_Id="1", **a)
    active = (await client.get("/api/v1/nac/sessions", headers=headers)).json()
    assert [(r["acct_session_id"], r["mac"]) for r in active] == [("1", "00:11:22:33:44:01")]


async def test_time_window_uses_local_time(
    client: AsyncClient, app: Any, auth_headers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.services.settings, "timezone", "Asia/Tashkent")  # UTC+5
    headers = await auth_headers(Role.NETWORK_ADMIN)
    policy = {
        "name": "office-hours",
        "priority": 5,
        "condition": {"type": "time_window", "start": "09:00", "end": "18:00"},
        "action": {"type": "assign_vlan", "vlan": 10},
    }
    assert (await client.post("/api/v1/nac/policies", json=policy, headers=headers)).is_success

    async def decided(at: str) -> str:
        body = {"mac": "00:11:22:33:44:55", "at": at}
        resp = await client.post("/api/v1/nac/policies/simulate", json=body, headers=headers)
        return str(resp.json()["policy_name"])

    assert await decided("2026-06-01T05:00:00Z") == "office-hours"  # 10:00 in Tashkent
    assert await decided("2026-06-01T15:00:00Z") == "default-quarantine"  # 20:00
    assert await decided("2026-06-01T14:00:00") == "office-hours"  # no offset: local time
    with pytest.raises(ValidationError, match="unknown time zone"):
        make_settings(timezone="Asia/Nowhere")


async def test_vlan_of_a_rejected_endpoint_is_cleared(
    client: AsyncClient, app: Any, auth_headers: Any
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    mac = "00:11:22:33:44:88"
    body = {"User-Name": "001122334488", "Calling-Station-Id": mac, "NAS-IP-Address": "192.0.2.7"}
    await client.post("/internal/v1/radius/authorize", json=body, headers=TOKEN)
    assert (await client.get(f"/api/v1/nac/endpoints/{mac}", headers=headers)).json()["vlan"] == 999
    await client.put(f"/api/v1/nac/endpoints/{mac}", json={"status": "BLOCKED"}, headers=headers)
    await client.post("/internal/v1/radius/authorize", json=body, headers=TOKEN)
    async with UnitOfWork(app.state.services.db) as uow:
        assert (await uow.session.scalars(select(Endpoint))).one().vlan is None


async def test_routine_jobs_stay_out_of_the_way(
    client: AsyncClient, app: Any, auth_headers: Any
) -> None:
    from app.workers.schedules import tick

    s = app.state.services
    admin = await auth_headers(Role.ADMIN)
    await _device(app)
    await s.users.create(
        UserCreate(
            username="svc-scheduler",
            password=SecretStr(TEST_PASSWORD),
            role=Role.OPERATOR,
        ),
        service_account=True,
    )
    await tick(s)
    await s.inline_dispatcher.drain()

    async def types(query: str) -> set[str]:
        return {
            j["type"]
            for j in (await client.get(f"/api/v1/jobs{query}", headers=admin)).json()["items"]
        }

    assert {"backup.run", "poll.metrics"} <= await types("")
    assert "poll.metrics" not in await types("?routine=false")
    assert "backup.run" in await types("?routine=false")
    async with UnitOfWork(s.db) as uow:
        audited = set((await uow.session.scalars(select(AuditLog.operation))).all())
    assert "job.submit:backup.run" in audited
    assert "job.submit:poll.metrics" not in audited

    # The same kind of job started by a person is not routine.
    device = (await client.get("/api/v1/devices", headers=admin)).json()["items"][0]["id"]
    body = {"type": "collect.vlans", "target_devices": [device]}
    assert (await client.post("/api/v1/jobs", json=body, headers=admin)).is_success
    await s.inline_dispatcher.drain()
    assert "collect.vlans" in await types("?routine=false")

    assert await s.jobs.purge(90) == 0
    async with UnitOfWork(s.db) as uow:
        await uow.session.execute(
            update(Job).values(completed_at=datetime.now(UTC) - timedelta(days=2))
        )
        await uow.commit()
    assert await s.jobs.purge(90) > 0
    assert await types("") == await types("?routine=false")
    assert await s.jobs.purge(1) > 0
    assert await types("") == set()


async def test_ws_ticket_is_audited_only_when_refused(
    client: AsyncClient, app: Any, auth_headers: Any
) -> None:
    async def count() -> int:
        async with UnitOfWork(app.state.services.db) as uow:
            stmt = select(func.count()).where(AuditLog.operation.contains("ws-ticket"))
            return int(await uow.session.scalar(stmt) or 0)

    headers = await auth_headers(Role.OPERATOR)
    assert (await client.post("/api/v1/auth/ws-ticket", headers=headers)).is_success
    assert await count() == 0
    assert (await client.post("/api/v1/auth/ws-ticket")).status_code == 401
    assert await count() == 1


async def test_latest_joins_polls_and_history_reaches_now(
    client: AsyncClient, app: Any, auth_headers: Any
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    dev = await _device(app)
    now = datetime.now(UTC)
    async with UnitOfWork(app.state.services.db) as uow:
        uow.session.add_all(
            MetricSample(ts=now - timedelta(minutes=i), device_id=dev, metric="cpu", value=i)
            for i in range(1, 3001)
        )
        uow.session.add(
            MetricSample(ts=now, device_id=dev, metric="if_oper", interface=PORT, value=1)
        )
        await uow.commit()
    latest = (await client.get(f"/api/v1/devices/{dev}/metrics/latest", headers=headers)).json()
    assert latest == {"cpu": 1, f"if_oper:{PORT}": 1}
    since = (now - timedelta(days=7)).isoformat().replace("+00:00", "Z")
    points = (
        await client.get(f"/api/v1/devices/{dev}/metrics?metric=cpu&since={since}", headers=headers)
    ).json()
    assert 0 < len(points) <= MAX_POINTS
    assert points[-1]["value"] < 5
    assert points[0]["value"] > 2990


def test_thin_out_keeps_ports_apart() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    points = [
        Point(start + timedelta(seconds=i), float(k), name)
        for i in range(100)
        for k, name in enumerate(("a", "b"))
    ]
    thin = thin_out(points, 20)
    assert len(thin) == 20
    assert {(p.interface, p.value) for p in thin} == {("a", 0.0), ("b", 1.0)}
    assert thin_out(points[:5], 20) == points[:5]
    assert thin_out([Point(start, None, None)] * 3, 1)[0].value is None


class Refusing(Recorder):
    async def send(self, note: Notification, destination: dict[str, Any]) -> None:
        raise ChannelError("down")


async def test_nobody_hears_down_after_it_was_resolved(app: Any) -> None:
    alerts = app.state.services.alerts
    device = await _row(app, await _device(app))
    broken, works = Refusing(), Recorder()
    alerts.channels = {"webhook": broken, "telegram": works}

    async def later(_: uuid.UUID) -> None:
        return None

    alerts.deliverer.dispatch = later
    alert = await alerts.open("device_offline", device, "SW-01 is unreachable")
    first = {d.channel: d.id for d in await _deliveries(app, alert.id)}
    assert await alerts.deliver(first["webhook"]) == "RETRY"
    assert await alerts.deliver(first["telegram"]) == "SENT"
    await alerts.resolve_key(alert.dedupe_key)
    alerts.channels = {"webhook": works, "telegram": works}
    for row in await _deliveries(app, alert.id):
        await alerts.deliver(row.id)
    assert [n.payload["state"] for n in works.sent] == ["FIRING", "RESOLVED"]
    assert [(d.channel, d.event) for d in await _deliveries(app, alert.id) if d.status == "SENT"]


async def _deliveries(app: Any, alert_id: uuid.UUID) -> list[AlertDelivery]:
    async with UnitOfWork(app.state.services.db) as uow:
        stmt = select(AlertDelivery).where(AlertDelivery.alert_id == alert_id)
        return list((await uow.session.scalars(stmt)).all())


async def test_rule_switched_on_again_sees_a_port_that_is_still_down(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    s = app.state.services
    device = await _row(app, await _device(app))
    rules = (await client.get("/api/v1/alert-rules", headers=headers)).json()
    rule = next(r for r in rules if r["name"] == "interface-down")
    rule.pop("id")

    async def port(name: str, value: float) -> None:
        await s.alerts.process_sample(device, "if_oper", value, name)

    await port("Gi1", 1)
    await port("Gi1", 0)
    await port("Gi2", 0)  # never used
    assert await _open_types(client, headers) == ["interface_down"]
    for enabled in (False, True):
        body = {**rule, "enabled": enabled}
        assert (await client.put("/api/v1/alert-rules", json=body, headers=headers)).is_success
        assert await _open_types(client, headers) == []
    await port("Gi1", 0)
    await port("Gi2", 0)
    assert await _open_types(client, headers) == ["interface_down"]
    await s.alerts.drain()


async def test_unanswered_column_changes_nothing(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    headers = await auth_headers(Role.NETWORK_ADMIN)
    s = app.state.services
    with SnmpSimulator(huawei_switch_mib(0, port2=UP)) as sim:
        cred = await client.post(
            "/api/v1/credentials",
            json={"name": "snmp", "kind": "snmp_v2c", "community": sim.community},
            headers=headers,
        )
        dev = await _device(
            app, snmp_port=sim.port, snmp_credential_id=uuid.UUID(cred.json()["id"])
        )
        await s.monitoring.poll(None, await _row(app, dev), "interfaces")
        for column in (oids.IF_TABLE_COLUMNS["oper"], oids.IF_TABLE_COLUMNS["admin"]):
            mib = huawei_switch_mib(0, port2=UP)
            sim.load({k: v for k, v in mib.items() if not k.startswith(column + ".")})
            samples = await s.monitoring.poll(None, await _row(app, dev), "interfaces")
            assert not [x for x in samples if x.metric == "if_oper"]
            assert await _open_types(client, headers) == []


async def test_cli_polls_keep_the_stored_ports_current(app: Any) -> None:
    lab = FakeLab()
    lab.add("127.0.0.1")
    install(app, lab)
    s = app.state.services
    cred = await s.credentials.create(
        CredentialCreate(name="cli", kind="cli", username="u", password=SecretStr("p"))
    )
    dev = await _device(app, credential_id=cred.id)
    async with UnitOfWork(s.db) as uow:
        uow.session.add(Interface(device_id=dev, name=PORT, admin_up=True, oper_up=True))
        await uow.commit()
    await s.monitoring.poll(None, await _row(app, dev), "interfaces")
    async with UnitOfWork(s.db) as uow:
        row = (await uow.session.scalars(select(Interface).where(Interface.name == PORT))).one()
        assert row.oper_up is False
    # A session that fails while the port accepts connections is not an outage ...
    lab.down.add("127.0.0.1")
    for port_open, status in ((True, "ONLINE"), (False, "UNREACHABLE")):
        s.connector._probe = lambda *_, answer=port_open: answer
        with pytest.raises(DeviceUnreachable):
            await s.monitoring.poll(None, await _row(app, dev), "interfaces")
        assert (await _row(app, dev)).status.value == status  # ... a closed port is


async def test_users_see_alerts_and_events_of_their_groups_only(
    client: AsyncClient, app: Any, auth_headers: Any, recorder: Recorder
) -> None:
    s = app.state.services
    async with UnitOfWork(s.db) as uow:
        mine, other = DeviceGroup(name="mine"), DeviceGroup(name="other")
        uow.session.add_all([mine, other])
        await uow.commit()
    near = await _device(app, group_id=mine.id)
    far = await _device(app, group_id=other.id, hostname="SW-02", mgmt_ip="127.0.0.2")
    alerts = {
        d: str((await s.alerts.open("device_offline", await _row(app, d), "x")).id)
        for d in (near, far)
    }
    await s.alerts.drain()
    limited = Principal(uuid.uuid4(), "limited", Role.OPERATOR, frozenset({mine.id}))
    page = await s.alerts.search(ListQuery(50, 0, "-last_seen", {}), limited)
    assert [a.device_id for a in page.items] == [near]
    assert await s.alerts.deliveries(uuid.UUID(alerts[near]), limited)
    for call in (s.alerts.acknowledge, s.alerts.resolve):
        with pytest.raises(NotFound):
            await call(limited, uuid.UUID(alerts[far]))
    scope = GroupScope(s, limited)
    for shape in (lambda d: {"device_id": d}, lambda d: {"payload": {"device_id": d}}):
        assert await scope.allows(shape(str(near)))
        assert not await scope.allows(shape(str(far)))
        assert not await scope.allows(shape(str(uuid.uuid4())))
    assert await scope.allows({"type": "alert", "device_id": None})
    everyone = GroupScope(s, Principal(uuid.uuid4(), "all", Role.OPERATOR))
    assert await everyone.allows({"device_id": str(far)})
