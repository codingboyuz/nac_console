"""NAC device lists, per-switch settings, automatic rules, switch groups and the port view."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.schemas.common import ApiModel

GROUP_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"


class CandidateOut(ApiModel):
    id: uuid.UUID
    mac: str
    device_id: uuid.UUID
    interface: str
    vlan: int | None
    ip: str | None
    hostname: str | None
    vendor: str | None
    device_type: str | None
    os: str | None
    profile_reasons: list[str]
    enforce_state: str | None
    enforce_message: str | None
    first_seen: datetime
    last_seen: datetime


class NacAddIn(ApiModel):
    macs: list[str] = Field(min_length=1, max_length=2000)
    vlan: int = Field(ge=1, le=4094)
    endpoint_group: str | None = Field(default=None, pattern=GROUP_PATTERN)
    description: str | None = Field(default=None, max_length=255)


class NacAddOut(ApiModel):
    added: list[str]
    blocked: list[str]


class NacRuleIn(ApiModel):
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    mac_pattern: str | None = Field(default=None, max_length=32)
    vendor: str | None = Field(default=None, max_length=64)
    os: str | None = Field(default=None, max_length=64)
    vlan: int = Field(ge=1, le=4094)
    endpoint_group: str | None = Field(default=None, pattern=GROUP_PATTERN)


class NacRuleOut(ApiModel):
    id: uuid.UUID
    name: str
    enabled: bool
    mac_pattern: str | None
    vendor: str | None
    os: str | None
    vlan: int
    endpoint_group: str | None


class NacSwitchIn(ApiModel):
    enabled: bool
    isolation_vlan: int | None = Field(default=None, ge=1, le=4094)
    excluded_ports: list[str] = Field(default_factory=list, max_length=500)
    bounce_port: bool = True
    create_vlans: bool = True
    identify: bool = True


class NacSwitchOut(NacSwitchIn):
    device_id: uuid.UUID
    hostname: str
    mgmt_ip: str
    status: str
    candidates: int
    members: int
    last_sync: datetime | None
    last_error: str | None


class SwitchGroupIn(ApiModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=255)
    device_ids: list[uuid.UUID] = Field(default_factory=list, max_length=1000)


class SwitchGroupOut(SwitchGroupIn):
    id: uuid.UUID


class PortDeviceOut(ApiModel):
    mac: str
    ip: str | None
    hostname: str | None
    vendor: str | None
    os: str | None
    device_type: str | None
    vlan: int | None
    in_nac: bool
    blocked: bool
    assigned_vlan: int | None = None
    enforce_state: str | None = None


class SwitchPortOut(ApiModel):
    name: str
    description: str | None
    admin_up: bool | None
    oper_up: bool | None
    vlan: int | None
    link_type: str | None
    is_uplink: bool
    mac_count: int
    devices: list[PortDeviceOut]


class SwitchPortsOut(ApiModel):
    device_id: uuid.UUID
    hostname: str
    mgmt_ip: str
    vendor: str
    model: str | None
    status: str
    nac_enabled: bool
    ports: list[SwitchPortOut]
