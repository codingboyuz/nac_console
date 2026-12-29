# Assumptions and decisions

Each entry: the ambiguity, the choice made (safest reasonable option), and why.

| # | Topic | Decision | Reason |
|---|-------|----------|--------|
| A1 | Build host tooling | The build host has no Docker, `make`, PostgreSQL or Redis. `uv` was installed via pip. Tests run against an **embedded PostgreSQL 16** (`pgserver`, dev dependency) and **fakeredis**. | Keeps tests real-Postgres without Docker. `docker compose` verification could not be executed here and is listed in `HARDWARE_VALIDATION.md` / PROGRESS. |
| A2 | Repository layout | Code lives in `backend/`; the git repo root is the parent so a `frontend/` can sit beside it. | Prompt's directory tree starts with `backend/`. |
| A3 | Packaging | `[tool.uv] package = false` (application, not a library). | No need to build a wheel; Docker copies sources. |
| A4 | SQLite fallback | Models use portable types (`InetType`, `JsonType`, `UtcDateTime`) so tests can fall back to SQLite with `TEST_USE_SQLITE=1`. PostgreSQL-only features (partitioning, append-only trigger) are applied conditionally in migrations. | Fast local runs where pgserver is unavailable; production is PostgreSQL only. |
| A5 | Lint rules | Ruff `N818` (Error suffix) and `PLC0415` (local imports) are disabled. | Domain exceptions (`NotFound`, `Forbidden`) are clearer; heavy blocking network libs are imported lazily inside workers/drivers only. |
| A6 | Proxy headers | The API trusts `X-Forwarded-For` only from `127.0.0.1` (uvicorn `--forwarded-allow-ips`). | Internal endpoint IP allowlists must not be spoofable. Change explicitly when a reverse proxy is deployed. |
| A7 | `/metrics` | Not in OpenAPI, restricted to `INTERNAL_ALLOWED_NETWORKS`. | Prompt: internal endpoints network-restricted. |
| A8 | Display abbreviations | `dis`/`disp` and unambiguous first-word abbreviations of known display topics (`dis ver`) are expanded; anything else unknown stays DANGEROUS. | Operators type abbreviations; display is read-only on VRP. |
| A9 | Config commands via execute-command | WARNING-class configuration lines sent in user view are reclassified DANGEROUS. Configuration goes through typed feature endpoints / jobs. | Keeps execute-command display-oriented. |
| A10 | AAA / RADIUS / VTY | `aaa`, `local-user`, `radius-server`, `user-interface`, `domain` lines are DANGEROUS, so NAC switch provisioning always needs a confirmation token. | Prompt: aaa/user changes are DANGEROUS. |
| A11 | Rollback timers | CE: `commit trial <seconds>` (confirm with `commit`); S/AR have no trial commit, the planned fallback is `schedule reboot delay` without `save` (VRP-VERSION-DEPENDENT). | Only device-side timers survive losing the management path. |
| A12 | SSH host keys | Pre-flight Paramiko key exchange fetches the key; DB-pinned TRUSTED key is then enforced via a temporary known_hosts file (Netmiko) or `hostkey_b64` (ncclient). | Avoids TOCTOU: the session itself is strict. |
| A13 | NETCONF running-only devices | When `:candidate` is missing the driver edits `running` only if `:writable-running` is advertised; automatic rollback is not available there (snapshot is returned for manual restore). | Never assume uniform YANG support. |
| A14 | NETCONF/SNMP and CLI | NETCONF and SNMP adapters raise `unsupported_capability` for CLI operations rather than emulate them. | Clear 422 reasons. |
| A15 | Parser fixtures | Fixtures are hand-written to match documented VRP output, not captured from devices (see HARDWARE_VALIDATION). | No hardware available. |
| A16 | SNMP entity indexes | Huawei fan/power tables use multi-part indexes (`0.1`); they are kept as strings. | Real MIB layout. |
| A17 | Unexpected DHCP server | Detected as DHCP-snooping `trusted` on ports that are not declared uplinks (config audit), plus binding/ARP mismatches. Packet-level rogue server detection needs syslog/trap ingestion. | `display` output has no per-server data. |
| A18 | Interface names in URLs | Routes use `{interface:path}`; clients may URL-encode `/` as `%2F`. | Huawei names contain slashes. |
| A19 | Rollback on verification failure | Builders emit a best-effort inverse plan; for CE the candidate is never committed when the push fails. | Device-side undo for S-series. |
| A20 | Routing capability detection | Probe display commands per feature; "Unrecognized command" means unsupported. Cached until `refresh=true`. | VRP licences/models differ; no YANG on S-series CLI. |
| A21 | BGP/OSPF verification | Post-change checks confirm configuration acceptance and route-table diff; neighbor Established/Full is reported, not required (sessions may take minutes). | Avoids false rollbacks. |
| A22 | ACL desired state | The platform stores the last successfully deployed definition per device; rule CRUD edits that definition and redeploys the diff. ACLs never deployed through the platform are read-only (live view). | Prevents silently overwriting hand-made ACLs. |
| A23 | Bulk DANGEROUS jobs | Confirmation is job-level: a dry-run job produces one token for the exact (type, targets, params); submitting with it marks the job `confirmed` and devices run with `preconfirmed` + reason. | One confirmation per bulk change instead of per device; still bound to user + payload. |
| A24 | Schedules | Stored in `settings['schedules']`, evaluated every 15 s by beat; jobs run as a service account (`is_service_account=true`, created by the CLI). Defaults: daily backup, CPU 30 s, interfaces 60 s, MAC/ARP 15 min. | Configurable from the settings API without restarting beat. |
| A25 | Inline dispatch | `JOB_DISPATCH=inline` runs jobs in the API process (tests/dev). Production uses Celery. | Tests without Redis/Celery. |
| A26 | Backup storage | Masked copy for display/diff; exact copy encrypted (AES-256-GCM) for restore. Configs are treated as sensitive (backups:read is not granted to READ_ONLY). | Prompt: strip or encrypt secrets; treat configs as sensitive. |
| A27 | Restore mechanism | Line-level merge plan pushed through ChangeService (not file replace + reboot). Lines only on the device inside a section are undone; whole extra sections are reported as notes for manual review. | Safest non-disruptive option without file transfer; listed in HARDWARE_VALIDATION. |
| A28 | Interface-down alerts | Only admin-up interfaces produce `if_oper` samples, so shut ports never alert. | Avoids noise. |
| A29 | ICMP in discovery | Uses the system `ping` binary (fixed argv, validated IP, no shell) instead of raw sockets, so the worker needs no extra capabilities beyond NET_RAW for ping itself. | Least privilege. |
| A30 | Telegram/webhook destinations | Destinations live in settings; tokens/secrets only in env. Webhooks must be https unless `allow_http` is set for a lab receiver. | No secrets in DB. |
| A31 | Policy priority order | Ascending: lower number evaluated first; the mandatory default sits at 2147483647 and may not be deleted, disabled, moved or turned into a plain accept. | Matches firewall-style rule ordering; documented in API. |
| A32 | CoA secret | CoA uses the shared secret of the enabled RADIUS server definition (the same template secret the switches use for `radius-server authorization`). | Single secret per deployment; per-NAS secrets can be added later. |
| A33 | 802.1X credentials | Never reach the backend: FreeRADIUS verifies EAP against the directory; the backend authorizes only. | Least privilege. |
| A34 | NAS-Port-Id | Stored raw (Huawei format `slot=0;subslot=0;port=5;vlanid=1` is VRP-VERSION-DEPENDENT). | Avoid wrong parsing. |
| A35 | Platform vs family | `platform` is the dispatch key; `family` stays the Huawei hardware family. For Huawei the family (given or detected) decides VRP V5 vs V8, so old clients that only send `family=CE` keep working. | Backward compatible API. |
| A36 | No rollback timer | Platforms without a device-side rollback timer (`RollbackTimer.NONE`) refuse lockout overrides and timed changes instead of emulating a timer from the controller. | A controller-side timer cannot act once the management path is cut. |
| A37 | Restore across platforms | Restores require the backup's platform to match the device's; pre-0009 backups are treated as Huawei. | Configuration text is not portable between CLI dialects. |
| A38 | TP-Link rollback timer | 'reboot-schedule in N' is the device-side safety net (reboot into the saved configuration); changes are never saved before it is cancelled. | Only timed mechanism documented in the TP-Link CLI guides. |
| A39 | TP-Link fixtures | Parser fixtures for TP-Link are synthetic because the official guides show no output. | No hardware or published captures were available. |
| A40 | Omada switch identity | An Omada-managed switch is registered by its own IP; the credential carries the controller. The driver finds the switch in the site by IP. | devices.mgmt_ip is unique, so the controller address cannot be the device address. |
| A41 | Omada change language | Plans are written as 'vlan ...' / 'port ...' lines, translated to Open API calls only in the driver. | Keeps audit, classification and lockout uniform; unverified REST paths stay in one module. |
| A42 | Omada scope | ACLs, routing, 802.1X, STP, DHCP snooping and static MACs are refused for Omada devices. | They are site-level controller objects; editing them per switch would fight the controller. |
| A43 | Device down | UNREACHABLE needs two independent failures: the SNMP poll and a TCP connection to the management port (a second SNMP poll for SNMP/API devices). AUTH_FAILED is cleared only by a login. | One lost datagram or an SNMP-only fault must not raise a critical alert. |
| A44 | paramiko 4.x | Pinned below 5, which removed SHA-1 key exchange and ssh-rsa. | Older IOS / VRP offer nothing else; modern algorithms are still preferred. Accepts the low-severity advisory PYSEC-2026-2858 (CVE-2026-44405, SHA-1 allowed), excluded in CI. |
| A45 | Unplugged | A device leaves the temporary list when its port is down, another device came to the port after it, or it was silent for 24 h. Ageing out of the MAC table alone is not unplugging. | Idle PCs and printers disappear from MAC tables after 5 minutes. |
| A46 | Isolation spares the present | With an isolation VLAN only devices first seen after it was set are isolated. | Switching it on must not cut a working network. |
| A47 | NAC port changes are not saved | Ports are moved in the running configuration only. | They follow the devices and are applied again after a restart; flash is not worn. |
| A48 | One VLAN per access port | Devices on one port that need different VLANs leave the port untouched. | Per-MAC VLANs need RADIUS or voice VLAN support on the switch. |
| A49 | Map without LLDP / CDP | A port that sees the interface MAC of exactly one other switch is taken as the cable to it; drawn as a guess. | MAC tables cannot tell a direct cable from one through an unmanaged switch. |
| A50 | LDAP names | A name without a local account is lower-cased; local accounts always win. | Directories ignore case; a second spelling must not give an account without two-step login. |
