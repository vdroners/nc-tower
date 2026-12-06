# NC Tower — capability matrix

Source of truth for Webmin custom modules + Portainer CE + `/media/4TB/ops` (heritage: Admin Cockpit — see CREDITS.md).

Disposition: **IN** · **EXPAND** · **DEEP_LINK** · **SKIP** · **Never** · **Debt**

Program target (v1.16): standalone **day-ops** — Portainer/Webmin optional second opinion for Never/SKIP rows only.

Last verified: 2026-12-06. Container permissions and pinned Compose files below
are checked against the shipped fallbacks in [`sidecar/app.py`](../sidecar/app.py)
(`CONTAINER_ALLOW`, `CONTAINER_DENY`, `CONTAINER_LOG_ALLOW`, `COMPOSE_FILES`,
`SYSTEMD_ALLOW`) and the unset-variable defaults in
[`sidecar/docker-compose.yml`](../sidecar/docker-compose.yml). An administrator
environment variable overrides both. No live host configuration was read.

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

Stock default: **empty**. `COMPOSE_FILES` in `sidecar/app.py` is `""`, and both
`sidecar/docker-compose.yml` and `sidecar/docker-compose.lab.yml` default
`NC_TOWER_COMPOSE_FILES` to empty. An empty list disables stack actions. There
is no shipped Compose-directory list.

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

Deny is always evaluated first (`_name_denied` before `_name_allowed` in
`sidecar/app.py`). A name on the deny list stays denied if it is also allowed.
An empty allow list mutates no container. That default-deny behaviour is the
shipped policy. The lab overlay further down is an installation-specific example.

**Python fallbacks** (variable unset in the process environment; source:
`sidecar/app.py`):

- `NC_TOWER_CONTAINER_ALLOW` — **empty**, so a stock process can mutate no container.
- `NC_TOWER_CONTAINER_DENY` — `nc_tower_sidecar,cloud_*,portainer,wg-easy,talk_*` (deny wins).
- `NC_TOWER_CONTAINER_LOG_ALLOW` — empty, and falls back to `NC_TOWER_CONTAINER_ALLOW`.
- `NC_TOWER_COMPOSE_FILES` — **empty**, which disables the Compose-backed stack actions.
- `NC_TOWER_SYSTEMD_ALLOW` — **empty** in Python. The generic Compose file below sets its own default.

**Generic Compose file** (`sidecar/docker-compose.yml`, no lab paths). These
values apply when the matching host variable is unset:

- `NC_TOWER_CONTAINER_ALLOW` — empty.
- `NC_TOWER_CONTAINER_LOG_ALLOW` — empty.
- `NC_TOWER_CONTAINER_DENY` — `nc_tower_sidecar` only. This is narrower than the Python fallback above.
- `NC_TOWER_COMPOSE_FILES` — empty.
- `NC_TOWER_SYSTEMD_ALLOW` — `docker.service,ssh.service`.

### Lab example (installation-specific, not a default)

[`sidecar/docker-compose.lab.yml`](../sidecar/docker-compose.lab.yml) is the GCS
lab overlay. When its variables are unset, that file sets:

- Allow: `gcs_*`, `mavlink_gateway`, `gcs_sitl`, `gcs_simcam`, `gcs_adsb*`
- Deny: `nc_tower_sidecar,cloud_*,portainer,wg-easy,talk_*,*openclaw*` (`*openclaw*` is on this lab overlay only)
- `NC_TOWER_SYSTEMD_ALLOW`: `docker.service,openclaw-gateway.service,fancontrol.service,cron.service,ssh.service`

Those patterns live in the lab compose file. Any other installation sets its
own `NC_TOWER_CONTAINER_ALLOW` / `NC_TOWER_CONTAINER_DENY`.

Optional `NC_TOWER_CONTAINER_LOG_ALLOW` widens RO logs/inspect only. Both
Compose files leave it empty, so logs follow the allow list and deny still wins.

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
