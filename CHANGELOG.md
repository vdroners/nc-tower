# Changelog

## [1.19.2] - 2026-12-14

### Fixed

- Tower polling runs one request per task at a time, so a stale response cannot overwrite newer state (alf51-p2-poll).
- Charts keep caller-set dataset colours over the theme default (alf51-p2-chart).
- A keyboard Stop hold is cancelled on window blur and control switch (alf51-p2-stop).
- Table sort: total version order for apt strings, numeric decimals, typed Host package columns (alf51-p2-sort).
- Work board free-lane and dispatch-history detail (nc-tower-tfs-4, tfs-14, tfs-15) and the holds UI screenshot fix (tuholdui-png). Sidecar and collector changes take effect only when the Tower sidecar is recreated.

## [1.19.1] - 2026-12-02

### Fixed

- Show five-hour and weekly Claude usage for p1 and p2 with Pacific reset times and stale readings marked.
- Show launcher queues, Cursor utilization, Composer trial counts, and the SuperGrok paid wait reason.
- Show actual daily and weekly costs from the usage ledger. Missing totals display as a dash.
- Show operational alerts and open questions under Needs Sarge. The Home tile counts those entries when the board supplies them.
- Count paid builders separately from reviews, merge tests, and free lanes. Show when free lanes are paused.
- Attribute Claude p2 activity to the correct job and account.
- Show each item's model family, effort, account, cost, token counts, and latest review verdict when available.
- Display the builder label inferred from live locks and run records.
- Show the stage, reason, and current activity based on merge, review, and launcher evidence.
- Show health for Claude p1, Claude p2, SuperGrok, Codex, and Cursor with block reasons and reset times when available.
- Show free-tier daemon status and the age of the latest digest.

## [1.19.0] - 2026-11-30

Work board v1: one live page for every builder job, lane, gate, merge and cost, fed by a
host collector every 30 s. Plan: ALF-27 (Work board slices A0–G1) plus the free-tier lanes (FT1–FT6).

### Added — Work board
- **A0 / A1–A2 collector data:** launcher run records (A0), line scrubber, done.log parser and
  progress hashes, job locks, usage ledger rows, provider health, and the cost-to-merge roll-up.
- **Collector jobs:** `tools/workboard/collect.py` assembles `workboard.json` from the stage
  machine, percent complete, now-doing templates, honest ETA, FU queue state/resume summary and
  read_at/source stamps; shipped as the `nc-tower-workboard` user service + 30 s timer
  (`make workboard-install`).
- **B — read endpoints:** sidecar + PHP read endpoints with secret masking (fix rounds 4 and 7:
  opaque-run spans, path over-mask, `/ + =` before key prefixes).
- **C1 — Work tab:** board view-model and the Work tab view. **C2 — Usage panel:** health strip,
  $ to merge and $ per passed item.
- **D1 — Home tile:** provider-health dot and problem count by reason; FT6 free-lanes hint.
- **E — command queue:** host runner (`workboard-runner.path/.service`), allowlisted verbs, armed check.
- **F — controls UI.** **G1 — grading** (wb-g1 fix 1).
- **FT1–FT6 — free-tier lanes:** freetier collector (sk- leak guard fix), sidecar allowlist
  (schema 1 additive), collector hook, JS parser + header chips, Free lanes section, Home hint.

### Added — launchers and OpenClaw tools
- `joblock_release`: ccjob, cursorjob and grokjob release the slot lock only if they still own it
  (lw-lock-release).
- `tools/openclaw/reset-openclaw-session.sh`: resets a session in the SQLite session store via
  `openclaw sessions archive`, with no gateway stop (oc-reset-sqlite, ALF-29).

### Fixed
- Workboard user units no longer set `User=`; under the per-user service manager it failed
  with status 216/GROUP, so the collector never ran after a reboot.
- APCu race in the workboard command rate limit (`TowerController`).
- Hard-coded lab paths in the workboard-runner units are now install-time placeholders.
- Sidecar disk stats are mount-aware and flag an unmounted `/media/6TB`.
- Health attention list headline counts unique monitors.

## [1.18.2] - 2026-10-05

### Changed
- Supports Nextcloud 35 (`max-version="35"`); verified on 35.0.1.

## [1.18.1] - 2026-09-09

Fixes a dashboard-wide crash caused by a widget-id mismatch.

### Fixed — dashboard widget id mismatch (crashed the whole Dashboard)
- The frontend registered the dashboard callback as `OCA.Dashboard.register('nc_tower', …)`
  while the backend `NcTowerWidget::getId()` returns `nc_tower-widget`. Nextcloud core's
  `DashboardApp.rerenderPanels()` iterates every registered callback and reads
  `panels[id].id`; with no server-side panel for `nc_tower`, that threw
  `TypeError: Cannot read properties of undefined (reading 'id')` **and aborted the entire
  widget-mount loop**. Because `nc_tower` sorted first, *every* other app's widget after it
  (Deck, Notes, Recommendations, Tasks, **nc_gcs Fleet Status**, nc_print, …) silently failed
  to mount — the Fleet Status panel showed an empty/stuck tile. Aligned the frontend
  registration id to `nc_tower-widget` so it matches the backend and the persisted layout.

## [1.18.0] - 2026-08-10

Fixes the remaining audit findings 1.17.0 left open (its "notes" plus the deferred UI).
Investigating one note surfaced a real hardening item, which leads.
Plan: [`docs/plans/nc-tower-1.18-remaining-findings.md`](docs/plans/nc-tower-1.18-remaining-findings.md).

### Security — explicit admin enforcement (hardening, not a live fix)
- NC 34's SecurityMiddleware only enforces admin via `#[AuthorizedAdminSetting]`/
  `SubAdminRequired`; a plain controller method is reachable by any logged-in user. NC Tower's
  `#[AdminRequired]` attribute **does not exist** in NC (it was inert), and `TowerController`
  (host-root sidecar proxy) carried no admin attribute at all — the only gate was the
  boot-time `enableAppForGroups(['admin'])`. Verified that gate does hold today
  (`isEnabledForUser` is false for non-admins, so this was **defence-in-depth, not a live
  hole**), but implicit whole-app gating is wrong for a host-root surface.
- New `ForbiddenMiddleware` enforces `isAdmin` in `beforeController` for every NC Tower
  controller (forget-proof, app-scoped), mapping denial to 403; inert `#[AdminRequired]`
  removed. Functionally proven: admin allowed, non-admin/anonymous denied, 403 JSON, other
  exceptions rethrown. New gate **G36** asserts the middleware is present, registered, and
  enforcing, and that no inert attribute remains.

### Fixed — data correctness
- Host › Security "Logged in" **From** column showed `(login` — the `who` trailing field is
  multi-word (`(login screen)`); now joined. (The fix first introduced a variable that
  shadowed the command-runner and broke the whole posture panel — caught by live check, fixed,
  and locked with a `collect_posture` regression test.)
- Host watched-path mounts labelled `/` as `overlay` (the container's root); now reads the
  host mount table (`/hostproc/1/mounts`), so `/` shows `/dev/nvme0n1p2 ext4`.

### Changed — cleanup
- Removed 5 dead upstream Admin Cockpit routes with no caller (`/appsasc`, `/updateapp`,
  `/islogcleaner`, `/widgetinfo`, `/userlist` GET+POST) plus their controller methods and the
  `userlist` template. Kept `/isnoti` (used by the Users notify gate). Assessed each for
  intent first — all were relics, not unfinished features.
- Removed the stray `#[NoCSRFRequired]`/`#[FrontpageRoute(POST,'/')]` on the non-routed
  `Helper` class (the latter a phantom route) and an unreachable `elif` in `docker_image_remove`.
- `info.xml` `min-version` 31 → 34: the app's only app-update path is the NC≥34 OCS API and
  `max-version` was already 34, so the manifest now matches reality.

### Added — UI (the 1.17.0 deferrals)
- Ops "Host and storage" gains mem/swap **UsageBars**; GPU **temperature sparkline** (in-memory
  ring buffer like container CPU); and a per-fan **RPM sparkline** in FanPanel fed by
  `/tower/chassis-fan/history` — the consumer that was missing, so that endpoint (a genuine
  unfinished feature, unlike the discarded relics) now earns its place rather than being dropped.

### Still deferred
- Moving the container Stats / SMART-attribute panels inline under the clicked row (#11) —
  the one item that genuinely needs a browser to verify; held again rather than shipped blind.

### Verification
- Preflight 88, api-gates 90, route-gates 22, vitest 72, sidecar unittests 28 — all green.
  Sidecar rebuilt + recreated from the host shell; no container crashed; no `nc_tower` log errors.

## [1.17.0] - 2026-08-10

Verification-driven fix pass. A five-inspector read-only audit (each claimed defect
adversarially re-checked) found the deployed 1.16.0 sound at the plumbing level but showing
several wrong or misleading values; this release fixes them and lands the deferred UI polish.
Plan: [`docs/plans/nc-tower-1.17-verify-fix-improve.md`](docs/plans/nc-tower-1.17-verify-fix-improve.md).

### Fixed — data the UI displayed wrong
- **SMART sector counters were dropped**, so a degrading drive was invisible: `/dev/sda`
  reports **1072 reallocated sectors** yet the summary emitted only health/temp/hours. The
  sidecar now emits reallocated/pending/uncorrectable, and the health rule surfaces them on
  any drive (pending/uncorrectable = critical) independent of age
- **GPU per-fan rows never rendered** — FanPanel read `status.fans`; the sidecar emits
  `gpu_fans`
- **Every NIC link chip showed warn** — Ops read `nic.link`; ethtool reports `link_detected`
- **Container Inspect summary was all dashes** — `docker inspect` returns an array; the
  formatter read `.Config` off the array instead of `[0]`
- **The temperatures 24 h chart plotted 1970** — `/host/temperatures/history` emits epoch
  seconds, fed to `new Date()` as milliseconds
- **The Ops/Widget verdict could never show app updates** — it polled the `/appupdates`
  stub; it now uses the same OCS source as Home

### Fixed — sidecar read the wrong namespace (host inventory)
- Network depth (routes, 73 interfaces, listeners), interface **addresses**, and the
  **hostname** showed the sidecar's own container view, not the host's. `_host_cmd` and
  `_interfaces` now enter the host mount+uts+net namespaces (`nsenter --target 1`), and the
  image adds `iproute2`. Requires a sidecar image rebuild + recreate (done on this host)
- ethtool `firmware`/`bus-info` captured the next line on empty values (`\s` newline bug,
  same class as the 1.8.2 SMART regex) — parsers are line-anchored with horizontal-only
  whitespace

### Added — UI/UX
- Ops **jump bar** with per-section severity dots (its section anchors resolve now that
  `Section` carries an `id`); a single page-level **sidecar-down banner** replaces ~25
  duplicate 502s; `DataTable` **loading** state instead of a false "No containers"; phone
  card-mode **sort control** and the per-section summary now **wraps** instead of hiding
- Home **updates rollup** card (apt + apps + core) and connectivity notices moved above the
  fold; Host reordered so Updates/Services precede reference hardware; FanPanel moved off
  `window.confirm()` onto the themed `ConfirmDialog`; UsageBar gains `role=progressbar` +
  a non-colour cue; ConfirmDialog autofocuses its phrase field; OutputDialog's Copy gives
  feedback
- Global status/chip classes (`--ok/--warn/--crit`, `nc-tower-good/bad/warn`) promoted out
  of per-component scope so they actually apply everywhere; the redundant Docker-df bar
  chart dropped in favour of a reclaimable UsageBar in the table

### Changed — App Store readiness + hardening
- `make appstore` roots the tarball at `nc_tower/` (was `nc_tower-<version>/`, which
  Nextcloud rejects)
- Lab identity (`gcs_*` allowlist, `openclaw`, `vdroners`, `veterandroners/*`, the Ollama
  IP) removed from shipped sidecar **source defaults** and moved to this deployment's compose
  env — the live box is byte-for-byte unchanged in behaviour, verified
- Token comparison uses `hmac.compare_digest`; the cron-editor guard rejects control
  characters (the old "shell metacharacter" guard was cosmetic and wrong-headed — cron
  commands are shell); the exec dialog's copy no longer overclaims the denylist as a sandbox
- Gates: **G28** (tarball folder name + no lab identity in source), extended **G25** for the
  job routes, and regression tests for the SMART sector rule and the ethtool parser.
  Preflight 88, api-gates 86, route-gates 22, vitest 72, sidecar unittests 27 — all green

### Deferred
- Mem/swap UsageBars, a GPU-temp sparkline, and moving the container Stats panels inline
  (improvements #9b/#9c/#11) — visual-polish items held for a pass with a browser to verify
  against

## [1.16.0] - 2026-08-04

### Added
- Host visualizations: TempStrip heat bars, 24 h package-temp history, DIMM slot map, CPU topology chips, storage capacity map, PCIe class badges, NIC link chips
- Ops containers: Portainer-style project groups, state filter chips, inline quick actions, UsageBars, clickable ports, parsed stats + inspect summary
- Sidecar per-container `health`/`uptime`, `/host/temperatures/history`, ops-inbox `active_warnings`/`active_critical`, `POST /ops/inbox/archive-stale`
- AttentionList 7-day snooze; System payload `nc_loglevel` + debug-logging health rule
- Preflight G33/G34/G35; plan [`docs/plans/host-viz-containers-attention.md`](docs/plans/host-viz-containers-attention.md)

### Changed
- CPU package temp thresholds 70/85; SMART age no longer nags when PASS + clean sectors
- Ops inbox health uses 24 h deduped active warnings; Tools merges Absorbed + Break-glass into **Legacy consoles — superseded by Tower**
- Docs [`docs/OPS_PANELS.md`](docs/OPS_PANELS.md) and [`docs/CAPABILITY_MATRIX.md`](docs/CAPABILITY_MATRIX.md)

### Fixed (ops)
- Nextcloud `loglevel` reset from 0→2 and log truncated; upgraded `linux-libc-dev` / `linux-tools-common`

## [1.15.0] - 2026-08-04

### Added
- Host inventory: hardware (DMI/DIMM/PCIe/USB + Markdown/JSON export), storage topology, temperatures, posture, kernel log
- SMART 10-min trend history and Ops network depth (routes / DNS / listeners / ethtool)
- System tab Nextcloud admin depth: log viewer, setup checks, jobs health, bruteforce, share audit, sessions, data-dir bloat
- Health rules for RAID degraded, cert expiry, NTP, MCE/OOM, cron stale, setup errors, bruteforce spike, passwordless shares
- Sidecar capabilities `hardware`, `storage-topology`, `temperatures`, `network-depth`, `posture`, `kernel-log`, `smart-history`
- Plan [`docs/plans/host-inventory-observability.md`](docs/plans/host-inventory-observability.md); preflight G31/G32

### Changed
- Docs [`docs/OPS_PANELS.md`](docs/OPS_PANELS.md) and [`docs/CAPABILITY_MATRIX.md`](docs/CAPABILITY_MATRIX.md) for Host + System panels

## [1.14.1] - 2026-08-04

### Fixed
- Restore Nextcloud after 1.14.0 provenance scrub left unterminated `/**` file headers (`ParseError` / Internal Server Error)
- Preflight G16 expects sole Sarge authorship in `info.xml`; G30 runs `php -l` on all app PHP

### Removed
- Ops › Fans history gauges / charts (`FanCharts`) — clipping and not needed; keep profile/PWM/GPU controls. Tools › Break-glass unchanged.

## [1.14.0] - 2026-08-04

### Added
- Chassis PWM fan control with profiles, 5-point curves, pump safety, reboot-survival config, and 30 s trend sampler
- Fan visualizations (`FanPanel` / `FanCharts`): RPM/temp history, gauges, live operating point on the curve
- Container rename, recreate env/memory/CPU overrides, live stats, guarded image remove
- Detached `docker-cleanup` job (curated host script; no prune routes)
- Package hold/unhold, root cron editor with backups, SMART per-attribute detail, backup inventory + delete
- Ops Network (ZeroTier/WireGuard/interfaces/ddclient/public IP), Ollama manager, Audit log viewer
- Sidecar `/health` capabilities + version for UI feature-gating
- Operator guide [`docs/OPS_PANELS.md`](docs/OPS_PANELS.md); plan [`docs/plans/webmin-portainer-parity.md`](docs/plans/webmin-portainer-parity.md)
- API gates G28 (parity) and G29 (provenance scrub)

### Changed
- Tools break-glass: Webmin/Portainer optional second opinion; SMART/Backup/Fans/Network/Ollama absorbed into Ops
- Sole authorship in `info.xml` / README heritage section; Admin Cockpit credit confined to CREDITS.md

### Fixed
- Host network interfaces table uses `interfaces.items` from the sidecar payload

### Added
- Live App Store update listing/action via client `appstore` OCS (`appstoreOcs.js`)
- Checked-in plan: `.cursor/plans/nc-tower-live-apps-ocs.md`

### Fixed
- Apps/System/User read GETs: `NoCSRFRequired` + resilient `appsinfo` lists
- Widget no longer shows false “All clear” when sidecar fetches fail
- System tab: per-endpoint errors; sections still render partial data
- `saveuser` compares/sets resolved quota; password failure returns `{ok: false}`
- Home banners non-sidecar NC API failures; Ops mutate requires `ok === true`
- Users Notify gated on `/isnoti`; dashboard widget URL → Ops

### Changed
- PHP `/appupdates` remains a legacy stub; Vue no longer polls it for live data

## [1.12.3] - 2026-08-03

### Fixed
- App icon redrawn as single-ink `currentColor` radio-tower silhouette for Nextcloud nav/Settings tinting
- Licence string normalized to `AGPL-3.0-or-later`
- Navigation gained unique `<order>83</order>`; dropped nonstandard nav `<id>`/`<type>`


## [1.12.2] - 2026-08-03

### Fixed
- Honest Apps/Home/System stub UX for App Store update listing and NC core
  update check (`updateCheckAvailable`); no more fake “0 updates”
- Flatten `appsfull` display names; enable/disable return JSON `{ok}`
- Users/Groups mutators return JSON `{ok}`; stop echoing passwords; UI checks `ok`
- Home/Ops attention counts warn+crit inbox rows; TimescaleDB backup title
- Tools empty-state + “no probe configured” (no perpetual checking…)
- Ops Trend column wires Sparkline; dashboard widget URL + notifier link
- Disk age attention copy notes SMART still PASS when health is PASS

### Ops (host, not in git)
- `/media/4TB/ops/bin/webmin/backup-enhanced.sh` uses TimescaleDB `gcs` role,
  rejects empty dumps, clears stale backup warn markers on success

## [1.12.1] - 2026-08-03

### Changed

- Display name **Control Tower** → **NC Tower** (app id `nc_tower` unchanged).

## [1.12.0] - 2026-08-03

App Store readiness. Plan: `docs/plans/nc-tower-v1.12-appstore.md`.

### Changed
- **OCP-only PHP.** Removed private `OC\Installer`, `OC\App\*`, `OC_App`, and
  `OC\Updater\VersionCheck`. App enable/disable stays on `OCP\App\IAppManager`.
  In-app App Store update listing/install is stubbed — use Nextcloud Apps.
  NC update check is stubbed the same way (Settings → Overview remains authoritative).
  Replaced raw `$_SERVER` with `OCP\IRequest` headers / PHP SAPI
- **Configurable deep links.** Tools/Services URLs live in admin appconfig with
  **empty defaults**; unset tiles are hidden. Sidecar base URL is an admin setting
  defaulting to `http://nc_tower_sidecar:18765` (Docker DNS), with legacy
  `config.php` `nc_tower_sidecar_url` still honoured
- **Sidecar packaging.** `sidecar/Dockerfile`, generic `docker-compose.yml`
  (env-driven, no `/media/4TB` defaults), lab mounts moved to
  `docker-compose.lab.yml`. `app.py` defaults for compose dirs, disk paths,
  service targets, and host jobs dir are empty/env/`/ops/jobs`
- **info.xml** 1.12.0: nested documentation, screenshots, privacy/sidecar
  disclosure, admin settings registration; Admin Cockpit author credit retained

### Added
- Admin Settings → NC Tower (sidecar URL + tool URLs)
- `make appstore` / `appstore-sign`, CI + release workflows
- `docs/PRIVACY.md`, `docs/plans/nc-tower-v1.12-appstore.md`
- `make test` runs vitest; `sidecar-up-generic` for the stock compose

## [1.11.0] - 2026-08-03

Job runner, host updates brought in-house, and the first visualisations.
Plan: `docs/plans/control-tower-jobs-and-visuals.md`.

### Added
- **Detached job runner.** Long operations are handed to the host's systemd and their
  state lives in `/ops/jobs`, so they survive both this request and the sidecar itself.
  Proven: a job was started, the sidecar restarted underneath it, and it still completed
  and stayed readable. This is a prerequisite for updates — every pending package on this
  host is `docker-ce`, and upgrading it restarts the daemon that runs the sidecar
- **Host → Updates.** Pending packages, whether any restart Docker, whether a reboot is
  required, a dry run, and an **Install updates** action behind a typed confirmation.
  `apt-get` is invoked with a fixed argv; nothing an operator types reaches the command.
  Control Tower never reboots — that stays deliberate and manual
- `TowerChart.vue` (chart.js, modelled on nc-wireguard's RateChart) and `Sparkline.vue`
  (canvas, modelled on nc-print's TemperatureSparkline) — the estate's two chart patterns
- Visualisations: per-container CPU sparkline and share bar, SMART drive-life bars against
  the 7-year mark, Docker used-vs-reclaimable, host memory trend from the 6,202 samples the
  host already records, a 24 h ops-alert timeline on Home, and a top-10 storage bar on Users
- Gates **G27** (jobs detached, argv fixed, no reboot ever issued) and G20 payload cases for
  the new endpoints, including that a service answering 404 counts as reachable

### Changed
- **Tools is now Services**: live reachability per console, grouped into absorbed into
  Tower / break-glass / external, with each break-glass entry stating what it is still for.
  OrcaSlicer was down and the old flat link grid gave no hint
- Backup, image pull and stack actions can move onto the job path, which fixes their
  existing habit of timing out in the browser while succeeding on the host

## [1.10.0] - 2026-08-03

Continuity test of front end against backend, plus alignment with the other Nextcloud
apps in this estate. Plan: `docs/plans/control-tower-continuity-house-style.md`.

### Fixed
- **Container Exec and Recreate never worked.** `/tower/containers/{name}/{action}` was
  declared ahead of the specific `/exec` and `/recreate` routes, so the router matched the
  generic one first and `containerAction()` rejected both with `400 invalid_action`. The
  placeholder is now constrained to `start|stop|restart|kill` and the specific routes come
  first. Unknown actions are refused by the router instead of reaching the controller
- `fmt.years(null)` rendered `0 y` — a drive of unknown age looked brand new. Caught by the
  new test suite on its first run
- Removed the `tower#stackUp` / `tower#stackDown` aliases, which `stackAction` shadowed

### Added
- **`NcTowerIcon.vue`** — inline-SVG registry matching the estate convention set by
  `GcsIcon.vue` and `NcPrintIcon.vue` (Tabler paths, 24 viewBox, `stroke="currentColor"`,
  name-keyed with a dot fallback). No icon library, as everywhere else in the estate
- Icons on the seven nav tabs, section disclosure and refresh, table sort carets, and every
  container / stack / user row action
- **User editing is back.** The 1.9.0 rebuild dropped it while `edituser`, `saveuser` and
  `userexists` stayed in PHP with no UI. Create now checks `userexists` before POSTing
- vitest + happy-dom matching nc-print's setup; 40 tests covering every triage rule
  threshold in `health.js` and the payload shapes `format.js` has to absorb
- Gate **G25** resolves contested URLs through the real Nextcloud router — the only check
  that catches route shadowing, since grepping `routes.php` cannot. Gate **G26** asserts the
  house style: icon component present, no Unicode glyphs, `nc-tower-` prefix, tests present

### Changed
- CSS classes renamed `tower-*` → `nc-tower-*`, matching `nc-print-`, `nc-roomba-`,
  `nc-litter-` and `nc-wg-`. Control Tower was the last app off-pattern
- New `img/app.svg`: a Control Tower mark replacing upstream Admin Cockpit's generic window
  glyph, which had never been rebranded

### Removed
- `img/app-dark.svg` and `img/infoLogCleaner.png`, both dead upstream leftovers.
  `img/dummy.svg` stays — `AppsController` serves it for apps with no icon

## [1.9.2] - 2026-08-02

Fixes found by auditing the deployed app against live data — every column of every
table checked against the payload that feeds it.

### Fixed
- **Users → Used was always `—`** while 15 of 126 accounts held real data (521 GB,
  66 GB, 63 GB…). `quotaUsedLabel()` depended on `IUser::getQuotaUsage()`, which does
  not exist on Nextcloud 31–34, so every account fell through to a dash. Replaced with
  a single `filecache`⋈`storages` join covering all users at once — no per-user
  filesystem setup, so it does not reintroduce the 1.4.1 hang. Sorts on raw bytes
- **System → "data dir" showed a filesystem path where a size belongs.** `/storage`
  returns the datadirectory *path* in `folder`; the byte counts are in `folder4`/`folder3`.
  Now renders used / free / total with a usage bar
- **Ops → Docker events was 100% healthcheck noise** — every event in the last hour was
  `exec_create`/`exec_start`/`exec_die`, and the 100-row cap evicted real lifecycle
  events before anyone saw them. The sidecar now filters probes before capping, so
  start/die/pull/health_status are visible; a switch restores them

### Changed
- Host → Mounts hides container and pseudo filesystems by default (213 rows → 9 here)
  and Host → Network hides docker veth/bridge interfaces (70 → 9). Both show the total
  and a toggle, so nothing is filtered silently
- The verdict banner now covers Nextcloud's own health: pending Nextcloud update,
  oversized `nextcloud.log`, and app updates
- Ops opens Containers, Stacks, Host and storage, and Backup / Ops inbox by default
- System labels its filesystem and network figures as the Nextcloud container's view —
  the Host tab reports the physical host, and the two legitimately differ

### Added
- Gate G24 (user storage no longer depends on an absent API) and a G20 case asserting
  Docker events are not exclusively healthcheck probes

## [1.9.1] - 2026-08-02

### Fixed
- Ops failed to render: the template read `stackRows`, which no component ever
  declared, so the whole flagship view died on a TypeError. Found by the new
  reference checker, not by the build — webpack compiles such templates happily
- Host → Top processes listed the *lowest* CPU first: the table re-sorted the
  sidecar's `--sort=-pcpu` output ascending. `DataTable` gained `default-desc`
- Confirmation dialogs received their callback through `v-bind`, so Vue
  stringified a function onto the DOM as an `action` attribute; the pending
  callback is now held separately from the dialog's props
- Opening logs for a second container left the first container's 2 s follow
  timer running, overwriting the new dialog's contents
- The app never mounted if its script landed after `DOMContentLoaded`, leaving a
  blank page; both entries now check `document.readyState`

### Changed
- The `Poller` moved out of `data()`. Vue was observing its Map and timer
  handles for a value that is never rendered; templates call a `refresh()` method
- Sortable table headers are keyboard reachable and expose `aria-sort`

### Added
- `scripts/check-template-refs.mjs` — compiles every SFC template and asserts each
  name it uses is declared in data / computed / methods / props / components.
  Runs from `prebuild` and as preflight gate G23

## [1.9.0] - 2026-08-01

Full Vue rebuild of all seven tabs. Plan: `docs/plans/control-tower-vue-rebuild.md`.

### Added
- Vue 2.7 + `@nextcloud/vue` front end for Home, Ops, Host, Apps, System, Users, Tools
  and the dashboard widget, built with the same toolchain as nc_gcs
- **Status-first Ops**: verdict banner (all clear / needs attention / critical) over an
  attention list, with every detail section collapsed behind it. Triage rules live in
  `src/services/health.js` — unhealthy/exited containers, disk pressure, SMART health,
  drive age, temperatures, critical ops alerts, stale backups, pending updates
- Home is now an overview: the same verdict plus one tile per area
- Sortable tables that reflow into stacked cards below 720 px; row actions collapse into
  an overflow menu instead of six inline buttons
- Gate G19 (build + every template mounts the bundle), G20 (payload shape asserted
  against the live sidecar), G21 (no `#[NoAdminRequired]` in any controller),
  G22 (prebuilt bundles gone)
- `scripts/fix-vue-demi.mjs`, run from `prebuild`, so the build is reproducible where
  npm blocks dependency install scripts

### Changed
- Per-section refresh intervals replace the 12 s blanket tick: containers 10 s, host 15 s,
  GPU/events 30 s, engine/fans/inbox/stacks 60 s, images/volumes/networks 120 s,
  **SMART and packages 300 s**. Polling pauses while the tab is hidden and catches up on
  return. 1.8 re-ran a five-disk `smartctl` sweep every twelve seconds
- `confirm()` / `prompt('Type RECREATE')` replaced by a themed dialog that keeps the
  typed-confirmation gate but works with a keyboard and on a phone
- Compose previews moved out of table cells into a dialog
- `make build` now compiles from `src/`; the "prebuilt assets" shortcut is gone

### Removed
- The four prebuilt Admin Cockpit bundles (~14 MB of minified JS with no source in this
  repo) plus the hand-rolled Ops UI, subnav partial and legacy stylesheets. The app now
  ships a 1.16 MB bundle with lazily loaded dialog chunks
- Hardcoded light-mode colours (`#fff3cd`, `#222`, `#b00020`); everything uses Nextcloud
  theme variables, so dark mode is correct

### Notes
- New UI strings are English only; the upstream `l10n/` catalogues are retained but no
  longer cover the rebuilt views

## [1.8.2] - 2026-08-01

### Fixed
- SMART power-on-hours reported the next attribute row's ID instead of the raw value
  (`\s` spanned newlines) — `/dev/sda` read as 10 h against a true 60404 h. ATA temp
  and hours patterns are now line-anchored; added SCSI hours fallback
- Host → Top processes returned nonsense keys: `ps aux` output (~110 KB / 792 procs)
  exceeded the truncation cap and `_run` kept the tail, discarding the header row and
  the highest-CPU entries. Fixed `-o` columns, `--no-headers`, and head-side truncation
- SMART NAS mounts always rendered red "down" — rows carried no reachability flag;
  sidecar now emits `ok` and a flat `fstype`
- Host → Package updates showed a blank Version column (`new_version` vs `version`)
- GPU process list showed no memory (`used_memory_mib` vs `used_memory`)

### Changed
- `_run` takes `keep="head"|"tail"` so listings sorted most-important-first survive truncation

## [1.8.1] - 2026-08-01

### Fixed
- Ops Containers table crash when `ports` is a string (fmtPorts)
- Docker engine chips empty — unwrap `{info:{…}}` payload
- GPU power column uses `power_draw_w`; Host iface chips format address objects
- GPU fan helper via host python3 + nsenter (pynvml on host)
- ATA SMART temperature parse; package temp prefers x86_pkg_temp / skips 0°C noise
- Log follow uses tail-only poll (no duplicate since-append)

### Changed
- Selective Ops refresh: fan form / backup button not fully rebuilt every 12s
- Volume and network Inspect buttons; event times localized
- Align sidecar default CONTAINER_ALLOW / IMAGE_PULL_ALLOW with compose

## [1.8.0] - 2026-08-01

### Added
- **Host** tab — mounts, package updates, top processes, systemd allowlisted restart, cron RO, network glance
- Portainer day-ops close: docker info/df/events, images list+pull, volumes/networks RO, live log follow (2s poll), redacted inspect, allowlisted kill/recreate/exec
- Stack restart / pull / rebuild on pinned compose dirs (incl. nc-tower, nc-print, ollama)
- Backup **run now** via allowlisted `/ops/bin/webmin/backup-enhanced.sh`; CRITICAL inbox surface
- Chassis fan RO; richer host summary (CPU%, temp, swap, ifaces, unhealthy containers); SMART model/temp/hours + NAS
- Sidecar audit log volume; `docs/plans/control-tower-standalone.md`

### Changed
- Sidecar privileged host agent with device/sysfs mounts for GPU/SMART
- Default container allow includes sitl/simcam/adsb patterns; optional RO-log tier
- CAPABILITY_MATRIX rewritten with Webmin + Portainer disposition tables
- Version jump 1.5 → 1.8 covers Portainer parity + Webmin custom close + Host hybrid

### Security
- Rotated sidecar token off `changeme`; PHP default empty (fail closed); compose loads `sidecar/.env`
- Deny-first allowlists unchanged for `cloud_*` / sidecar / portainer / openclaw
- Explicit never: host shell, system/volume prune, unrestricted docker mutate
- Removed leftover `docker.sock` RO mount from host `cloud` compose (`cloud_app`) — Docker only via sidecar

## [1.5.0] - 2026-07-27

### Added
- **Ops** tab — host disks, GPU, SMART, GPU fan, containers (stats/ports/logs), per-file stacks, backup summary, ops inbox
- **Tools** tab — full deep-link set (Portainer, Webmin modules, Kuma, Caddy, Guac, WebODM, Orca, ADSB, MediaMTX, NC); WireGuard → NC WireGuard app note
- Sidecar mutators: allowlisted container start/stop/restart; pinned compose up/down; GPU fan set-auto / set-all-speeds (clamp ≥20%)
- Shared Apps|System|Users|Ops|Tools subnav
- docs/plans/control-tower-ops-ui.md

### Changed
- Sidecar `docker.sock` mounted read-write (sidecar only; `cloud_app` still sock-free)
- CAPABILITY_MATRIX synced for 1.5 UI + fan helper; VPN/Ollama marked N/A
- Dashboard widget title → Control Tower

### Security
- Container default allow `gcs_*` / `mavlink_gateway`; hard deny `cloud_*`, sidecar, portainer, wg-easy, talk_*, openclaw*
- Mutators require sidecar token + Nextcloud CSRF; refuse mutators if token empty

## [1.4.2] - 2026-07-27

### Fixed
- System tab forever-spinners: `/storage` no longer runs `du -sb` on the whole datadirectory (blocked sequential load of sqlinfo + systeminfo). Uses filesystem free/total only; `getFolderSize` also capped with `timeout 5`.

## [1.4.1] - 2026-07-27

### Fixed
- Forever loading spinner / empty Apps sidebar: `/usercount` no longer recursively walks every user home (`folderSize`) or JSON-encodes raw `IUser` objects — was hanging on large Nextcloud datadirs (~126 users)

## [1.4.0] - 2026-07-27

### Added
- Rebrand as **Control Tower** (`nc_tower`) — fork of Admin Cockpit 1.3.2
- CREDITS.md + README attribution / fork lineage
- Read-only sidecar (containers, stacks, host summary, ops inbox)
- TowerController proxy routes + Tools deep-links
- Makefile ship / gate-preflight (nc-print style)

### Changed
- Admin-only page controllers (removed NoAdminRequired)
- CSRF required again on notify user/group
- Dual authors in info.xml (Wolfgang Tödt + Sarge)

### Security
- No docker.sock in Nextcloud PHP; sidecar-only Docker access

## 1.3.2

### Fixed
- Undefined array key 'model1' for some systems ([#16](https://github.com/zomtec2311/admincockpit/issues/16)) @ggwashburn

## 1.3.1

### Changed
- swedish language files new translated by @Leffe64

### Fixed
- bug in editing users for Nextcloud > 32

## 1.3.0

### Added
- Nextcloud 34 compatibility
- display current version at dashboard widget

## 1.2.9

### Fixed
- too long GET request for large number of user accounts ([#12](https://github.com/zomtec2311/admincockpit/issues/12)) @ArmelClo

## 1.2.8

### Added
- checks if direct Nextcloud update is allowed and webupdater is enabled
- direct update possible if allowed

## 1.2.7

### Changed
- view of dashboard widget
- update language files

### Fixed
- getAppInfo returns null  ([#11](https://github.com/zomtec2311/admincockpit/issues/11)) @manymane

## 1.2.6

### Fixed
- Dashbord Widget bug fixed

## 1.2.5

### Changed
- LogCleaner box due to LogCleaner changes

### Added
- Dashboard widget displaying available nextcloud and app updates

## 1.2.3

### Fixed
- some code cleanup due to deprecated methods

## 1.2.2

### Added
-new functions for some information boxes

### Fixed
- some code cleanup

## 1.2.1

### Added
- Information about additional functions


## 1.2.0

### Added
- Information about additional functions

### Fixed
- **l10n:** Correction of Czech translations  ([#9](https://github.com/zomtec2311/admincockpit/issues/9)) @onacilam

### Added
- Information about type of Nextcloud update channel

### Changed
- some css cleanups
- update language files

## 1.1.8

### Fixed
- displayed number of cpu threads was wrong ([#8](https://github.com/zomtec2311/admincockpit/issues/8)) @onacilam

### Added
- new function displaying network informations

### Changed
- update language files

## 1.1.7

### Added
- informations about logfile

### Changed
- update language files

### Fixed
- Additional settings error ([#7](https://github.com/zomtec2311/admincockpit/issues/7)) @onacilam

## 1.1.6

### Added
- New function to detect the type of web server and a possible proxy server

### Changed
- update language files

### Fixed
- some css cleanups

## 1.1.5

### Fixed
- added 'nowrap' to some containers within css file because of unwanted line breaks

### Added
- New function to detect the nextcloud installation method (local, docker etc.)

## 1.1.4

### Added
- loading-spinner appears in navigation as long as it checks for app updates

### Changed
- **l10n:** Correction of Czech translations  ([#5](https://github.com/zomtec2311/admincockpit/issues/5)) @onacilam
- **main.css** Changed width for boxes displaying long paths or words ([#6](https://github.com/zomtec2311/admincockpit/issues/6)) @onacilam

## 1.1.3

### Fixed
- Bugs fixed in "overview" and "system" while deleting duplicates from logfile

## 1.1.2

### Changed
- new features for overview and system

### Fixed
- some code cleanup

## 1.1.1

### Changed
- **l10n:** Critical correction of Russian translations ([#3](https://github.com/zomtec2311/admincockpit/pull/3)) and ([#4](https://github.com/zomtec2311/admincockpit/pull/4)) @drsmoll
- **l10n:** Critical correction of Czech translations  ([#1](https://github.com/zomtec2311/admincockpit/issues/2)) @onacilam

## 1.1.0

### Fixed
- Bug fixed for apps list in Nextcloud 31.x

## 1.0.9

### Fixed
- Bug fixed sending notifications

## 1.0.8

### Fixed
- deprecated method getInstalledApps() exchanged for getEnabledApps()
- check only enabled apps for upgrades

### Added
- LogCleaner integration if installed

## 1.0.7

### Changed
- update language files

### Fixed
- some code changes

## 1.0.6

### Added
- Nextcloud 33 compatibility

## 1.0.5

### Fixed
- Some bugs fixed

### Added
- send notifications to group members

## 1.0.4

### Added
- send notifications to users

## 1.0.3

### Added
- Update button for Apps if update available

## 1.0.2

### Fixed
- fixed undefined array key warnings

### Changed
- App update view

## 1.0.1

### Changed
- **l10n:** Critical correction of French translations  ([#1](https://github.com/zomtec2311/admincockpit/pull/1)) @Jerome-Herbinet

## 1.0.0

### Release
