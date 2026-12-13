# Operator guide — Ops / Host / System panels (1.16.0)

NC Tower covers day-to-day ops that used to require Webmin or Portainer.
Webmin and Portainer stay as optional second opinions under Tools ›
**Legacy consoles — superseded by Tower**.

## Attention list (1.16)

- Findings can be **Snoozed** for 7 days (CRIT cannot). Banner severity uses
  unsnoozed items only. Expand the `N snoozed` chip to unsnooze.
- Inbox warnings count only **active** alerts (last 24 h, one per monitor).
  **Archive stale (>48h)** moves old non-critical inbox files to `inbox/archive/`.
- CPU package warn/crit is 70°C / 85°C. Healthy aged disks (SMART PASS) no longer
  appear as attention items. Debug Nextcloud logging (`loglevel` &lt; 2) is warned.

## Host — hardware inventory (1.15 + 1.16 viz)

- **Hardware** — board / BIOS / product+serial, CPU topology chips, DIMM slot map,
  OS/kernel, taint, PCIe/USB with class badges. Markdown/JSON export unchanged.
- **Storage** — capacity map (segmented partition bars + RAID badges) above the
  `lsblk` tree; NVMe temps.
- **Temperatures** — TempStrip heat bars + 24 h package-temp chart (capability
  `temperatures-history`); raw table in details.
- **Security / Kernel log** — unchanged from 1.15.

## Ops — Containers (1.16)

- Grouped by compose project with collapse persistence; stack actions on the
  group header when a compose file matches.
- State chips: All / running / exited / unhealthy / restarting.
- Inline Logs / Restart / Stop|Start; overflow for Kill / Recreate / Rename /
  Exec / Inspect / Stats. Parsed stats + inspect summary preamble.
- Docker disk usage remains under **Docker engine** (`/tower/docker/df`).

## Ops — Network

- NIC link chips (speed / duplex / driver) above routes / DNS / listeners tables.

## System — Nextcloud admin depth (1.15)

- **Log viewer** — tail `nextcloud.log` with level chips + reqId/text filter;
  maintenance-mode **status chip only** (no toggle — enabling maintenance would
  block the request needed to turn it off; use `occ` on the host).
- **Setup checks** — same data as Settings → Overview (`ISetupCheckManager`).
- **Background jobs** — cron mode, last-cron age (stale > 15 min), job count.
- **Security** — bruteforce attempts (24 h by IP/action) + active sessions/devices
  (no token material).
- **Share audit** — public links missing password / expiry / expired.
- **Storage bloat** — trashbin / versions / previews aggregates from `oc_filecache`.

## Fans

- **GPU fans** — set-all % / set-auto / per-fan speed (20–100%).
- **Chassis PWM** — per-header mode (Manual / Thermal Cruise / BIOS auto),
  manual %, named profiles (`silent` / `balanced` / `performance`), and
  live RPM / PWM chips on each fan card (no history gauges).
- **Safety** — mode 0 (fan off) is refused; headers with role `pump` stay at
  PWM 255; every mutate re-asserts the pump floor.
- **fancontrol.service** — if active, Tower warns when a PWM is also managed by
  `/etc/fancontrol`. Prefer one writer.
- **Reboot survival** — last applied profile / per-header state is stored in
  `/ops/state/fan-config.json` and re-applied when the sidecar starts. Use
  **Apply saved state** after a host reboot if needed.

## Containers / images

- Rename, recreate with env/memory/CPU/restart overrides, live stats, image
  remove (refused while any container references the image).
- **Cleanup** runs `/ops/bin/webmin/docker-cleanup.sh prune` as a detached job
  (dangling images, stopped >7d, unused networks — never volumes).

## Container recreate (sidecar)

Recreate is done by the sidecar (`container_recreate` in `sidecar/app.py`).
There are two methods. **Compose** is used when the container has Compose
labels (`com.docker.compose.*`) and no override is requested: the sidecar
reads the project, every config file, and the service from the labels and
runs `compose up -d --force-recreate --no-deps <service>` for those files
only. If that label metadata is incomplete, invalid, or points at a file
that is not allowed, the recreate is refused before anything is touched.
**Reconstructed `docker run`** is used when overrides are given (env,
memory, CPU, restart policy) or there are no Compose labels: the sidecar
rebuilds a `docker run -d --name <name> ...` command from the container's
inspect data (restart policy, mounts, ports, devices, env, user, workdir,
entrypoint/cmd), applies any overrides, and runs that.

On the reconstructed path the previous container is stopped and renamed
aside to `<name>-nctower-prev-<previous-id12>` and kept stopped there until
the replacement is proven running; only then is the previous one removed.
If that final removal fails, the recreate still succeeds but the response
warns that the previous container is kept stopped under the backup name
and must be removed by hand. The Compose path does not rename the previous
container aside: Compose recreates it in place, so if Compose has already
removed the previous container there is nothing to restore.

After a replacement is created, the sidecar waits 3 seconds
(`RECREATE_SETTLE_SECONDS`) and then inspects the name once. The check
passes only if a container with a different id is running under that name
(not restarting). It does not wait for Docker health checks.

Failure reasons in the response: `replacement_missing` (no container under
the name after the settle wait), `replacement_not_created` (the container
under the name is still the previous one), and `replacement_not_running`
(a new container is there but is not running, or is restarting). If the
`compose up` or `docker run` itself fails, the reason is
`compose_up_failed` or `replacement_run_failed` instead. In those cases the
sidecar tries to bring the previous container back under its name and
reports `error` as `replacement_failed` when that worked, or
`replacement_failed_previous_down` when it did not. `previous_running`
means exactly that: the previous container is running again under its
name. If the previous container no longer exists (for example Compose
already removed it), the failed replacement is left in place for the
operator rather than deleted.

Known limits:

- A container started with `--rm` is deleted by `docker stop`, so renaming
  it aside fails (`backup_rename_failed`); the sidecar then tries to
  restart the previous container by id and reports what happened in
  `previous_running`.
- A Compose timeout can leave an orphan container named `<id12>_<name>`;
  the sidecar does not sweep orphans (the Compose call has no
  `--remove-orphans`).
- The PHP proxy (`containerRecreate`) waits 180 s, but the sidecar allows
  longer for its steps (Compose up to 240 s, an image pull up to 600 s),
  so a slow recreate can outlive the PHP request even though the sidecar
  finishes (or rolls back) afterwards.
- Name lookups during a recreate are container-typed and exact:
  `docker inspect --type container <name>` must return a row whose name is
  exactly the requested name, otherwise it is treated as nothing under
  that name (`name_mismatch`). A same-named image, network, or volume, or
  a container matched only by an id prefix, never counts as the container.

## Cron

- Root crontab is editable (full-text replace) after a typed confirmation.
- A timestamped backup lands in `/ops/state/cron-backups/` before every save.
- `/etc/cron.d` remains **read-only** — those files are owned by packages and
  the ops monitor install path.

## Packages / SMART / Backup

- Hold / unhold packages that appear in the upgradable or held lists.
- Expand a SMART disk row for per-attribute detail (`smartctl -x -j`).
- **SMART trend** — min/now/max temp (and latest realloc/pending) from a 10-min
  sidecar sampler (`/host/smart/history`).
- Backup inventory lists `/media/4TB/backups`; delete is typed-confirm.
  **Restore is manual** — do not one-click restore a Nextcloud backup from
  Tower. Typical restore: stop `cloud_app`, restore DB + data from the chosen
  tarball per the estate backup runbook, then start and `occ upgrade`.

## Network / Ollama / Audit

- Network is status-only (ZeroTier, WireGuard peers with redacted keys,
  interfaces, ddclient, public IP) plus **routes / DNS / listening TCP /
  NIC ethtool detail** when capability `network-depth` is present.
  Joining networks stays a CLI operation.
- Ollama lists models, pull (job-backed), delete (refuses while running unless
  forced).
- Audit tails the sidecar audit log so every Tower mutator is visible in one
  place.
