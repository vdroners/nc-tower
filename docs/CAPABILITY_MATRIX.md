# NC Tower — capability matrix

Source of truth for Webmin custom modules + Portainer CE + `/media/4TB/ops` (heritage: Admin Cockpit — see CREDITS.md).

Disposition: **IN** · **EXPAND** · **DEEP_LINK** · **SKIP** · **Never** · **Debt**

Program target (v1.16): standalone **day-ops** — Portainer/Webmin optional second opinion for Never/SKIP rows only.

Last verified: 2026-12-05. Defaults and permission scope below are checked against
the shipped fallbacks in [`sidecar/app.py`](../sidecar/app.py) (`CONTAINER_ALLOW`,
`CONTAINER_DENY`, `CONTAINER_LOG_ALLOW`, `COMPOSE_FILES`, `SYSTEMD_ALLOW`). Values
an administrator sets in the sidecar environment override every default; a stock
install grants nothing until those variables are set.

## A. Nextcloud admin surfaces

| Item | Status | Notes |
|------|--------|-------|
| Admin home / users / apps / system | IN | Subnav Ops/Host/Tools |
| NC log viewer / setup checks / jobs / bruteforce / shares / sessions / bloat | IN (1.15) | `NcAdminController` OCP/DB RO; maintenance status chip only |
| Notifications | IN | CSRF on notify* |
| Dashboard widget | IN | Title “NC Tower” |
| GET mutators (enableapp, deleteuser, …) | **Debt** | Admin-only; not Ops |
| Stub API | IN | |

## B. Custom Webmin modules

| Module | Status | Tower |
|--------|--------|-------|
| system-health | IN | `/host/summary` CPU%/temp/swap/ifaces/unhealthy |
| nvidia-gpu | IN | `/host/gpu` (+ processes/power when available) |
| docker | IN | Allowlisted mutate + logs/inspect/exec |
| docker-stacks | IN | pinned up/down/restart/pull/rebuild |
| smart-health | IN | model/temp/hours + NAS + per-attribute detail + 10-min trend |
| backup-mgr | IN | inventory + run + delete; restore stays manual |
| fan-control | IN | GPU + chassis PWM (profiles/curves/pump safety; no history gauges) |
| network-vpn | IN | ZT/WG/ifaces/ddclient/public IP + routes/DNS/listeners/ethtool (RO) |
| host inventory | IN (1.15–1.16) | DMI/DIMM/PCIe/USB, lsblk/RAID, temps+history, posture, kernel log; 1.16 viz |
| containers UX | IN (1.16) | project groups, health/uptime fields, inline actions, active inbox |
| ollama-mgr | IN | models list/pull/delete + VRAM |

### Pinned Compose files

Set `NC_TOWER_COMPOSE_FILES` in the sidecar environment to a comma-separated list
of exact, canonical absolute paths to administrator-managed Compose files. The
sidecar must be able to see those paths, and detached jobs use the same paths on
the host. Protect the pinned files, their parent directories and any configuration
they reference from untrusted writes.

This setting replaces `NC_TOWER_COMPOSE_DIRS` for stack inventory and authorization.
The inventory lists existing regular files from the pins. There is no direct
sidecar Compose action handler. The two current action paths are detached stack
jobs (`stack-action`) and Compose-backed container recreates. Both require an
exact pin to an existing, non-symlinked file. An empty pin list disables those actions. A missing or invalid
pin returns HTTP 403 with `forbidden_or_missing_file`.

### Stock container allow / deny (default)

Stock defaults, as shipped (source: `sidecar/app.py`):

- `NC_TOWER_CONTAINER_ALLOW` — **empty**, so a stock install can mutate no container.
- `NC_TOWER_CONTAINER_DENY` — `nc_tower_sidecar,cloud_*,portainer,wg-easy,talk_*` (deny wins).
- `NC_TOWER_CONTAINER_LOG_ALLOW` — empty, and falls back to `NC_TOWER_CONTAINER_ALLOW`.
- `NC_TOWER_COMPOSE_FILES` — **empty**, which disables the Compose-backed stack actions.
- `NC_TOWER_SYSTEMD_ALLOW` — **empty**, so no unit can be restarted until it is set.

Deny is always evaluated first, so widening the allow list can never re-enable a
denied container. Keep the shipped default-deny behaviour: do not add entries to
the deny list in source, and do not treat the lab example below as a default.

### Lab example (installation-specific, not a default)

This host's lab Compose env sets, for example:

- Allow: `gcs_*`, `mavlink_gateway`, `gcs_sitl`, `gcs_simcam`, `gcs_adsb*`
- Deny additions: `*openclaw*`

Those patterns live in the lab compose env, not in shipped source. Any other
installation must set its own `NC_TOWER_CONTAINER_ALLOW` / `NC_TOWER_CONTAINER_DENY`.

Optional `NC_TOWER_CONTAINER_LOG_ALLOW` widens RO logs/inspect only.

## C. Ops scripts (`/media/4TB/ops`)

| Script / signal | Status |
|-----------------|--------|
| inbox / state visibility | IN |
| backup parse + run (`backup-enhanced.sh`) | IN |
| CRITICAL inbox surface | IN (RO) |
| action-executor queue | **SKIP** |
| prune / security-update | curated cleanup job IN / package hold IN |

## D. Portainer CE (2.39.5)

| Cap | Status |
|-----|--------|
| Container list/stats/ports/project | IN |
| start/stop/restart/kill | IN (allowlist) |
| recreate | IN (allowlist + env/memory/CPU overrides) |
| logs tail + follow (2s poll) | IN |
| inspect (Env redacted) | IN |
| exec (one-shot argv) | IN (allowlist) |
| Stacks up/down/restart/pull/rebuild | IN (pinned files) |
| Images list + pull (pattern allow) | IN |
| Image remove (in-use guarded) | IN |
| Volumes / networks RO | IN |
| Events RO | IN |
| docker info / system df | IN |
| Env/resource editors | IN (via recreate overrides) |
| rename | IN (allowlist) |
| duplicate | **SKIP** |
| prune / registries / templates / Swarm | curated cleanup job IN / **SKIP** |
| Host shell | **Never** |

## E. Stock Webmin (hybrid Host tab)

| Cap | Status |
|-----|--------|
| Mounts / package-updates / proc RO | IN |
| Hardware / storage / temps / posture / kernel log | IN (1.15) |
| systemd status + allowlisted restart | IN |
| cron RO list + root crontab write | IN |
| package hold/unhold | IN |
| net glance + VPN status + network depth | IN |
| useradmin / passwd / firewall editors / filemin / shell | **SKIP** (optional `:10000`) |

## F. Tools deep-links

Portainer `:9443`, Webmin `:10000` modules, Kuma `:3100`, Caddy `:3080`, Guac `:8081`, WebODM `:8001`, Orca `:3030`, ADSB `:8087`, MediaMTX `:8889`, NC `:8080`. WireGuard → NC WireGuard app.

## Hard rules

- No `docker.sock` in `cloud_app` (sidecar only)
- No host shell endpoint
- No `docker system prune` / volume prune routes
- Sidecar token required (not `changeme`); rotate via `sidecar/.env` + `occ config:system:set nc_tower_sidecar_token`
- CSRF on all Tower POSTs from NC UI
- Audit every mutate (stdout + audit log volume)
