"""Composition root: wires settings, DB, Redis and services once per process."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.crypto import CredentialVault
from app.core.database import Database
from app.core.events import DomainEvent, EventBus
from app.core.rate_limit import RateLimiter
from app.core.security import TokenService
from app.network.factory import DeviceConnectionFactory
from app.services.acl_service import AclService
from app.services.alert_events import EVENTS as ALERT_EVENTS
from app.services.alert_events import AlertEventHandler
from app.services.alert_service import AlertService
from app.services.arp_service import ArpService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.backup_export import BackupExporter
from app.services.backup_service import BackupService
from app.services.change_service import ChangeService
from app.services.coa_service import CoaService
from app.services.collection_service import CollectionService
from app.services.command_service import CommandService
from app.services.confirmation_service import ConfirmationService
from app.services.connection_service import DeviceConnector
from app.services.credential_service import CredentialService
from app.services.device_service import DeviceService
from app.services.discovery_service import DiscoveryService
from app.services.guest_service import GuestService
from app.services.interface_service import InterfaceService
from app.services.job_runner import JobRunner
from app.services.job_service import InlineDispatcher, JobService, celery_dispatcher
from app.services.ldap_directory import LdapDirectory
from app.services.mac_service import MacService
from app.services.monitoring_service import MonitoringService
from app.services.nac_devices import NacDeviceService
from app.services.nac_enforcer import NacEnforcer
from app.services.nac_policy_service import NacPolicyService
from app.services.nac_provisioning import NacProvisioningService
from app.services.nac_service import NacService
from app.services.nac_sync import NacSyncService
from app.services.notifications import default_channels
from app.services.radius_service import RadiusServerService
from app.services.report_service import ReportService
from app.services.routing_service import RoutingService
from app.services.settings_service import SettingsService
from app.services.stp_service import StpService
from app.services.switch_ports import SwitchPortService
from app.services.tacacs_service import TacacsServer
from app.services.terminal_service import TerminalService
from app.services.topology_service import TopologyService
from app.services.user_service import UserService
from app.services.vlan_service import VlanService
from app.services.watch_service import WatchService


async def celery_delivery(delivery_id: Any) -> None:
    from app.workers.celery_app import celery_app

    celery_app.send_task("app.workers.tasks.alerts.deliver", args=[str(delivery_id)])


async def celery_discovery(run_id: Any) -> None:
    from app.workers.celery_app import celery_app

    celery_app.send_task("app.workers.tasks.discovery.run", args=[str(run_id)])


@dataclass(slots=True)
class ServiceContainer:
    settings: Settings
    db: Database
    redis: Redis
    rate_limiter: RateLimiter
    tokens: TokenService
    audit: AuditService
    auth: AuthService
    users: UserService
    vault: CredentialVault
    credentials: CredentialService
    devices: DeviceService
    factory: DeviceConnectionFactory
    connector: DeviceConnector
    confirmations: ConfirmationService
    commands: CommandService
    terminals: TerminalService
    collection: CollectionService
    changes: ChangeService
    vlans: VlanService
    interfaces: InterfaceService
    macs: MacService
    arp: ArpService
    stp: StpService
    acls: AclService
    routing: RoutingService
    events: EventBus
    jobs: JobService
    backups: BackupService
    alerts: AlertService
    monitoring: MonitoringService
    discovery: DiscoveryService
    settings_store: SettingsService
    nac_policies: NacPolicyService
    nac: NacService
    coa: CoaService
    radius: RadiusServerService
    nac_provisioning: NacProvisioningService
    watch: WatchService
    nac_devices: NacDeviceService
    nac_enforcer: NacEnforcer
    nac_sync: NacSyncService
    switch_ports: SwitchPortService
    topology: TopologyService
    ldap: LdapDirectory
    reports: ReportService
    guests: GuestService
    tacacs: TacacsServer
    backup_export: BackupExporter
    inline_dispatcher: InlineDispatcher | None = None

    @classmethod
    def build(
        cls, settings: Settings, db: Database, redis: Redis, *, dispatch: str | None = None
    ) -> ServiceContainer:
        tokens = TokenService(settings)
        audit = AuditService(db)
        vault = CredentialVault(settings.credential_keys, settings.credential_active_key_id)
        ldap = LdapDirectory(settings)
        auth = AuthService(settings, db, redis, tokens, audit, vault, ldap)
        credentials = CredentialService(db, vault)
        devices = DeviceService(db)
        factory = DeviceConnectionFactory(max_sessions_per_device=settings.device_max_sessions)
        connector = DeviceConnector(settings, db, credentials, factory, audit)
        confirmations = ConfirmationService(redis, settings.confirmation_token_ttl_seconds)
        collection = CollectionService(db, connector)
        events = EventBus(redis)
        jobs = JobService(db, redis, devices, confirmations, audit, celery_dispatcher)
        connector.events = events

        async def config_changed(principal: Any, device: Any, operation: str) -> None:
            await events.emit(
                "config_changed",
                device_id=str(device.id),
                hostname=device.hostname,
                operation=operation,
                user=principal.username if principal else None,
            )

        changes = ChangeService(settings, redis, devices, connector, confirmations, audit)
        backups = BackupService(db, vault, devices, collection, changes, events, audit)
        # Mandatory pre-change backup (a failure aborts the change), post-change backup + event.
        changes.pre_change_hooks.append(backups.pre_change_hook)
        changes.post_change_hooks.append(backups.post_change_hook)
        changes.post_change_hooks.append(config_changed)
        alerts = AlertService(db, redis, events, default_channels(settings))
        alert_events = AlertEventHandler(db, alerts)
        for event_name in ALERT_EVENTS:
            events.subscribe(event_name, alert_events.on_event)
        monitoring = MonitoringService(
            settings, db, redis, devices, connector, collection, alerts, events
        )
        discovery = DiscoveryService(settings, db, credentials, devices, audit)
        nac_policies = NacPolicyService(db, audit)
        vlans = VlanService(devices, collection, changes)
        nac_devices = NacDeviceService(db, redis, audit, events)
        collection.mac_hooks.append(nac_devices.observe)

        async def ports_changed(event: DomainEvent) -> None:
            await nac_devices.port_states_changed(
                uuid.UUID(event.payload["device_id"]), event.payload["interfaces"]
            )

        events.subscribe("interfaces_changed", ports_changed)
        topology = TopologyService(db)
        enforcer = NacEnforcer(settings, db, redis, vlans, changes, events)
        radius = RadiusServerService(db, vault)
        container = cls(
            settings=settings,
            db=db,
            redis=redis,
            rate_limiter=RateLimiter(redis),
            tokens=tokens,
            audit=audit,
            auth=auth,
            users=UserService(db, auth),
            vault=vault,
            credentials=credentials,
            devices=devices,
            factory=factory,
            connector=connector,
            confirmations=confirmations,
            commands=CommandService(devices, connector, confirmations, audit),
            terminals=TerminalService(settings, db, devices, connector, audit),
            collection=collection,
            changes=changes,
            vlans=vlans,
            interfaces=InterfaceService(db, devices, collection, changes),
            macs=MacService(db, devices, collection, changes),
            arp=ArpService(db, devices, collection, changes),
            stp=StpService(devices, collection, changes),
            acls=AclService(db, devices, collection, changes),
            routing=RoutingService(db, devices, collection, changes),
            events=events,
            jobs=jobs,
            backups=backups,
            alerts=alerts,
            monitoring=monitoring,
            discovery=discovery,
            settings_store=SettingsService(db, audit),
            nac_policies=nac_policies,
            nac=NacService(settings, db, redis, nac_policies, audit, events),
            coa=CoaService(db, vault, audit),
            radius=radius,
            nac_provisioning=NacProvisioningService(settings, devices, collection, changes, radius),
            watch=WatchService(settings, db, redis, connector, monitoring),
            nac_devices=nac_devices,
            nac_enforcer=enforcer,
            nac_sync=NacSyncService(
                settings, db, redis, collection, monitoring, nac_devices, enforcer, topology
            ),
            topology=topology,
            ldap=ldap,
            reports=ReportService(db),
            tacacs=TacacsServer(settings, db, auth, audit),
            guests=GuestService(db, audit, nac_devices),
            backup_export=BackupExporter(settings, db, redis, vault),
            switch_ports=SwitchPortService(db, audit),
        )
        if (dispatch or settings.job_dispatch) == "inline":
            container.inline_dispatcher = InlineDispatcher(lambda: JobRunner(container))
            jobs.dispatcher = container.inline_dispatcher
        else:
            alerts.deliverer.dispatch = celery_delivery
            discovery.dispatch = celery_discovery
        return container

    async def aclose(self) -> None:
        """Release resources owned by services; wait for in-process jobs to finish."""
        self.terminals.shutdown()
        if self.inline_dispatcher is not None:
            await self.inline_dispatcher.drain()
        await self.alerts.drain()
        await self.discovery.drain()
