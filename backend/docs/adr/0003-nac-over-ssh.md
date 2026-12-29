# ADR 0003: VLAN assignment over SSH next to RADIUS

Status: accepted (2026-12-29)

## Context
Operators want one list of devices for all switches and a VLAN that follows a device. RADIUS (MAB)
does this only on switches with 802.1X configured, and it does not work on virtual IOSvL2 images.

## Decision
- The API process reads MAC tables and moves access ports itself (`nac_sync`, `nac_enforcer`).
- `endpoints` stays the single record of a device; `assigned_vlan` is honoured by both ways: the
  port is moved over SSH, or RADIUS answers MAB with the same VLAN.
- A port with 802.1X / MAB in its configuration is left to RADIUS.
- Every move goes through `ChangeService` (classification, lockout guard, verification, audit) as
  the service account `svc-scheduler`.
- Never moved: trunks, uplinks, the management interface, excluded ports, the controller's port,
  ports whose devices need different VLANs.

## Consequences
- Reaction takes seconds, after the device already had access to the old VLAN. MAC addresses can be
  forged. 802.1X remains the strong option.
- At most 6 moves per port in 10 minutes, and growing pauses after errors, so a faulty port cannot
  keep a switch busy.
