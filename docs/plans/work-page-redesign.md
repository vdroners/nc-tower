# NC Tower Work page redesign: review and Claude build plan (WP round)

Written by Grok Bot, Thu Dec 3 2026, 9:32 AM PT, after Sarge's 9:21 AM PT answers (t2347s15851).
**r2, 9:42 AM PT:** applies Sarge's 9:36 and 9:39 AM PT rulings (section 0).
**r3, 9:47 AM PT:** adds Sarge's 9:45 AM PT Free route visuals (section 0.3): a cascade ladder, per-model testing progress, and a Simple-view summary strip. WP-U5 is split (WP-U5b is the ladder). Plan only. Nothing built, merged, deployed or restarted.
Repo state read: `/media/4TB/nc-tower`, main at `8d937f3`, app 1.19.1. Plan lives on branch `docs/work-page-redesign-plan` (this file).
Live data read: `/media/4TB/ops/state/workboard.json` (09:23 PT), `~/claw/freetier/*`, `~/claude-jobs/queue/*`, `~/claude-jobs/triage/*`, `~/.local/state/pushdeploy/*`.
No secrets, tokens or env files were opened or printed.

Sarge's words: the Work page is "not very intuitive for an end user, very stale, and doesn't represent the new structure and statuses of the free route path".

## 0. Decisions already made

### 0.1 First answers (Sarge, 9:21 AM PT)

| Topic | Ruling |
|---|---|
| Users | Both: a **Simple** view and a **Detail** view |
| First screen | Running jobs with model and lane; usage and cost per account (Claude p1 Team, p2 Pro, Codex, Cursor, free lanes); queue and what's next |
| Actions | The page can also **approve push, deploy and overage**. Treated as safety work (section 6) |
| Style | Match NC Tower, more visually pleasing |
| Refresh | Auto refresh about every 30 s plus a manual refresh button |
| Hard limits (server-enforced) | Profile 1 overage never. No gateway restart, no real-aircraft action, no version bump from the page |

### 0.2 Follow-up rulings (Sarge, 9:36 and 9:39 AM PT)

These override any older text in this plan.

| Topic | Ruling |
|---|---|
| Push / deploy approval | **Run-now plus pause/resume** on the existing autonomous pushdeploy. The 10-minute timer is not held for a per-batch gate. Every pushdeploy check stays in force (merge test, gitleaks, no divergence, disarmed, backup, smoke, rollback). This lifts the old board rule "no deploy execution from the UI" for these verbs only. |
| Overage | Each workflow or account that can incur overage gets its own **Approve** button with an **adjustable countdown shut-off timer** next to it (Claude profile 2, Codex credits, Cursor, and any other account where overage exists). **Claude profile 1 (Team) never gets a button and is refused server-side.** When the timer expires, overage turns off automatically and **fails closed**. `ccprofile.py` and the equivalent launch guards read the approval file instead of a hard-coded date. **Max cap: 12 hours.** Every change is logged. |
| Who approves | **Any Nextcloud admin.** The whole app is already admin-only, so there is **no non-admin view** and no extra user-id allowlist. |
| Cost | Show **real usage** (percent, jobs, tokens, real overage dollars) **plus an API-equivalent estimate**, clearly labelled as an estimate. |
| Retired FU queue | **Remove it and its controls entirely** (Start runner, Pause, Save order, drag-reorder). |
| Problems | **Auto-collapse** problems older than 24 h or marked superseded, with a count, expandable. |
| Rollout | **No `?ui=classic` fallback.** The new view replaces the old one outright as the slices land. The **version bump stays Sarge's call.** |

### 0.3 Free route visuals (Sarge, 9:45 AM PT)

These add to the Free route work; they do not change the r2 rulings.

1. **Cascade ladder (WP-U5b).** The Free route tab draws the tiers as a **vertical ladder in rank order**. Each running ftq job is shown at its current rung. **Arrows** follow that job's handoffs from lane to lane, labelled with the reason and whether it waited or handed off. Disabled lanes and lanes in timeout are greyed or marked. **Pure SVG or CSS**, no new heavy dependencies. `mount()` tests required. Split out of WP-U5 so the slice stays within about 6 files and 500 lines.
2. **Per-model testing progress (WP-D1, WP-D5, WP-U5).** For models in the test queue or on probation, show trial progress: jobs done out of the target count, pass/fail so far, and the distance to being ranked, timed out or disabled. Cover the **probe-pending** state too. Collector fields land in WP-D1; sanitizer entries in WP-D5.
3. **Free route summary strip on the Simple view (WP-U1).** Show active lanes, lanes in testing, lanes in timeout, the next reset countdown, and the top-ranked model. Tapping it opens the Free route tab.

## 1. Current-state findings

Evidence: a read-only render of the real `Work.vue` against the live board (screenshots in `assets/`; harness in `assets/harness/`, section 9) plus code review. The harness has no Nextcloud theme, so fonts and greens differ from production; layout, order and content are faithful.

### 1.1 What a user sees (screenshots)

- **F1. The page is about 9,000 px tall on desktop, and the two things that need a human are at about 5,800 px.** 79 free-lane cards render in one column before "Needs Sarge" and "Problems". (`assets/03-desktop-needs-problems-buried.png`, `assets/02-desktop-free-lanes.png`)
- **F2. The header is one run-on line of chips with no hierarchy.** Example: `Slots 2/3 · Reviews 0 · Merge tests 0 · Free lanes 6 · data 92 s old · Queue: 113 left · running pc-sec-simcam-auth · paused · no runner · Free 0/20 busy · OR 75/1000 · OR 75/1000`. The OR chip appears twice. On a phone it is the same sentence wrapped. (`assets/01-desktop-top.png`, `assets/04-phone-top.png`)
- **F3. The usage block is raw data.** Provider timestamps show as `2026-12-03T09:16:13-08:00`. The long SuperGrok HTTP 402 text prints twice. The Cursor line reads `Cursor — · resets Sat Dec 5 09:31 PT (check CheckSubscriptionUsage for the live date) · Stale`. `Composer trial 9/5` shows count above limit with no explanation. Claude p2 shows a red `0/10 ok`. Those last two are **reported, unverified**: they may be real or collector artifacts.
- **F4. The per-slice cost table is mostly empty.** 25 rows (gate reviews, old slices) with "—" in two of three columns. It does not answer "what does each account cost".
- **F5. Free lanes are 79 flat cards, 59 of them disabled.** Counts shown are lifetime built, failed, gate pass and fix. There is no tier rank, no pass rate over the last 10 jobs, no timeout or probe state, no reset time, no cascade handoff.
- **F6. "Free 0/20 busy" contradicts reality.** The same board says `slots.free_lanes_running = 6`, and 4 OpenClaw items are `building` and 2 `stalled`, yet every lane in `freetier.lanes` is `idle` with `job: null`. **Reported, unverified:** most likely the lane to job mapping in `tools/workboard/freetier.py` misses the new ftq job naming. Confirm in code in WP-D1 before fixing.
- **F7. The "Queue" block is the retired FU queue.** `queues[0]` is paused with no runner (`.fu-queue.stop` since Sun Nov 29), 114 rows (68 held, 45 queued). It still offers "Start runner", "Pause" and "Save order". The real queues are not shown as queues: ftq `queue.json` (216 jobs: 6 building, 11 pending, 7 hold_ready, 6 blocked_input, 3 needs_alfred, 1 paid_wait, 181 merged) and the jobadvance chains. "The FU queue is stopped" also sits in Needs Sarge since Sunday as permanent noise. **r2: this block and its controls are removed (ruling), not demoted.**
- **F8. Problems is 102 cards with no grouping.** 346 items: 99 failed, 77 queued, 61 merged, 52 held, 50 "verifying" (27 of them Codex), 5 building, 2 stalled. Each card is about 220 px tall with up to 8 line types. **r2: problems older than 24 h or superseded auto-collapse.**

### 1.2 What the page cannot show at all

The collector (`tools/workboard/collect.py`, `freetier.py`) never reads these (grep: no reference to any of them), so no UI change alone can fix them:

- ftq tier ranking (`state/test-queue.json` `tier[]`), cascade decisions (`state/cascade-decisions.jsonl`), model timeouts and probes (`state/model-timeouts.json`, `probation.json`), reset times (`state/reset-cache.json`), local auto-merge events.
- jobadvance: `queue/chains.json` (kind build/fix/review, next, in_flight, builder, model), `reviews/` verdicts as a cross-family pair (who built, who reviewed), tier-ladder step.
- `triage/STOP-*.md`, `triage/PUSHDEPLOY-*.md`, `triage/suppressed.jsonl` (the digest, 148 lines today).
- pushdeploy: `~/.local/state/pushdeploy/state.json` (flags, last_run), `~/claude-jobs/pushdeploy.log`, the `~/.config/pushdeploy/ENABLED` flag, commits ahead of origin per repo.
- Per-account concurrency (p1 one job, p2 one job, Codex one, Cursor up to 5). The header still shows the old `slots 1/3` model.

### 1.3 Data and transport

- **F9. 580 KB per poll.** `workboard.json` is 581 KB (items 391 KB for 346 items). The sidecar sanitizes and returns the whole document; `Work.vue` polls it every 15 s and `App.vue` every 30 s on other pages. The collector only refreshes every 30 s (`nc-tower-workboard.timer`, `OnUnitActiveSec=30s`), so 15 s polling reads the same file twice. A 30 s page poll matches Sarge's ask and halves the traffic.
- **F10. The sidecar sanitizer is an allowlist per field** (`sidecar/workboard.py`, `_sanitize_*`). Every new collector field is silently dropped until a sanitizer and a test exist.
- **F11. Timestamps are mixed.** The collector emits `+00:00` and `-08:00` ISO strings and ad-hoc PT text; the UI prints most of them raw.

### 1.4 Controls

- 10 verbs exist (`sidecar/workboard_command.py` `VERBS`): `ack_problem`, `fu_queue_pause`, `fu_queue_resume`, `reorder_queue`, `mark_grade`, `answer_needs_sarge`, `stop_job`, `requeue_findings`, `move_builder`, `approve_deploy`. Admin gate (`requireGroupAccess` + `isAdmin`), CSRF, a per-user rate limit, an idempotency key, a host runner re-validation, an armed probe for C2 and C3, a kill switch (`~/claude-jobs/.workboard-controls.off`) and an audit log (`~/claude-jobs/workboard-audit.log`) are already in place. This is the base to extend, not replace. NC Tower itself is already admin-only.
- **F12. `approve_deploy` is dormant.** The runner appends one line to `~/claude-jobs/workboard-approvals.log`; nothing in `~/claude-jobs/bin`, `~/.local/bin` or the launcher reads it. The header comment of `workboard_command.py` also says "Nothing from 'Never in the UI' is a verb: no merge, push, deploy execution". Sarge's r2 ruling lifts that for **pause, resume and run-now** on the autonomous pushdeploy only. The dormant `approve_deploy` log line is not the path; see section 6.1.
- **F13. There is no overage approval record.** Profile 2 overage is a hard-coded constant in `~/.local/bin/ccprofile.py` and `~/.local/bin/ccguard.py` (`P2_OVERAGE_OK_UNTIL` / `OVERAGE_OK_UNTIL = 2026-12-03 08:00 PT`, already expired) plus env flags in chain scripts. Profile 1 is "never approved" in code. A page approval therefore needs those guards, and any Codex or Cursor equivalents, to read an approval file first (WP-S2).
- **F14. pushdeploy has no approval concept.** It is autonomous: `pushdeploy.timer` every 10 min, live only when `~/.config/pushdeploy/ENABLED` exists, 30 min cadence, per-repo flags in `state.json`. r2 defines the page actions as pause/resume (the ENABLED flag) and run-now (one live run, same checks).
- Move builder and Requeue offer only SuperGrok, Cursor and OpenClaw (`BUILDER_OPTIONS`); no Codex, Claude or free-lane choice. Old model.

### 1.5 Code shape (for slicing)

- `src/views/Work.vue` is 1,800 lines: template, about 400 lines of free-tier view-model helpers (`buildFreePanel`, `cooldownText`, ...) and 600 lines of scoped SCSS. `services/workboard.js` 1,142, `workboardCommands.js` 487, `workUsage.js` 422.
- Components: `WorkHeader`, `WorkUsagePanel`, `FreeLanesPanel`, `WorkControlDialog` (331), plus shared `Section`, `StatusBanner`, `UsageBar`, `SeverityDot`, `Poller`.
- Existing mount tests assert the old DOM: `workView.spec.js` (28 mount calls), `workControls.spec.js` (18), `workSplit.spec.js` (6), `workUsagePanel.spec.js` (2), plus `appNavBadge`, `homeWorkTile`. They must be updated in the slices that replace their UI. There is no classic fallback to keep the old assertions green.
- Stack: Vue 2.7 Options API, `@nextcloud/vue` 8, webpack and vue-loader for production; vitest with a custom SFC plugin (`vitest.config.cjs`) and happy-dom for tests. `package.json` scripts: `test` (vitest run), `lint`, `check:refs`.

## 2. Goals and non-goals

Goals
1. A person who has never seen the pipeline can answer in 10 seconds: is everything fine, what is running and on what, what is waiting for me, what did it cost.
2. A power view with every status the new free-route and jobadvance pipeline has, without scrolling past 79 disabled lanes.
3. Approvals for push/deploy (pause, resume, run-now) and per-account overage (with a countdown) that cannot exceed the hard limits even if the browser is compromised.
4. 30 s refresh with a manual button; small payloads.
5. The new view **replaces** the current Work page. The retired FU queue and its controls are gone.

Non-goals
- Changing how jobs are scheduled, ranked or gated, except that the launch guards start reading approval files (WP-S2). The page shows and requests; hosts decide.
- Version bumps, gateway restarts, aircraft work. Not from this page, not in this round.
- A second, non-admin Work experience. The app is admin-only.
- A `?ui=classic` compatibility mode.

The standing KNOWN-TRAPS 17 rule (do not hide or remove a control to simplify) is satisfied for the FU queue by Sarge's explicit r2 ruling to remove it. Every other existing control and warning stays reachable in Simple or Detail unless a later ruling says otherwise.

## 3. Information architecture

One route, `/apps/nc_tower/work`, with a view switch **Simple | Detail** stored per browser (`localStorage`) and in the URL (`?view=detail&tab=free`) so links and the Home tile can deep-link. Default is Simple. There is no `?ui=classic`.

### 3.1 Simple view (single column, about two screens on a laptop, one scroll on a phone)

1. **Status bar** (sticky). One verdict pill: *All good*, *Needs attention (n)*, *Blocked (n)*. Then "Updated 12 s ago", a Refresh button, the Simple/Detail switch. Replaces the run-on chip line.
2. **Needs you** (hidden when empty). Rows for: Needs Sarge questions, pushdeploy stops or flags, STOP files, overage waiting for approval or about to expire, usage stops. The retired "FU queue is stopped" item is not shown (collector stops emitting it, WP-D2). Each row has one sentence of cause, the age, and the one action that clears it (Answer, Approve, Open detail, Clear flag).
3. **Free route strip** (WP-U1). One tappable summary row: active lanes, lanes in testing, lanes in timeout, the next reset countdown, and the top-ranked model (for example `6 active · 4 testing · 2 in timeout · next reset 42m (gemini) · top: kimi`). Hidden only when the collector has no `freetier.summary` (the strip is omitted, not filled with zeros). A click or Enter opens Detail on the Free route tab (`?view=detail&tab=free`). It is not a live ladder; the ladder lives on that tab (WP-U5b).
4. **Running now.** One compact card per running job. Title (humanized), **model** and **lane** chips (account colour dot: Claude p1, Claude p2, Codex, Cursor, free lane name), a four-step ribbon *Build → Review → Merge test → Merged* with the current step lit, elapsed time, and "attempt 2 · same tier" or "step-up". Reviewer family shown when in review ("reviewing: Codex").
5. **Accounts** (tiles, 3×2 on desktop, stacked on a phone): Claude p1 (Team), Claude p2 (Pro), Codex, Cursor, SuperGrok, Free lanes. Each tile: state dot, plan label, running/limit (p1 1/1, p2 1/1, Codex 1/1, Cursor 2/5, free 6/…), the usage windows with bars and reset times (5 h, weekly), **real** today and week figures (percent, jobs, tokens, overage dollars when the provider reports them) **and** an API-equivalent estimate clearly labelled "estimate". Overage: p1 shows *Overage: never* with no button. Every other account that can incur overage shows Approve or Revoke and the countdown timer (section 6.3). Free lanes have no overage control.
6. **Next up.** The next five jobs across ftq and jobadvance with "why waiting" (queue position, a held reason, "waiting for Claude p1 5 h window, resets 11:40 AM"). A "+n more" link goes to Detail > Queue.
7. **Shipping.** One card: pushdeploy on/off, last run and result, commits waiting per repo (GCS 0, Tower 0), any flag. Pause, Resume and Run now arrive in WP-S4.
8. **Today.** One line from the digest: merged, failed attempts, escalated, blocked.

### 3.2 Detail view (tabs; each tab is a set of `Section`s)

| Tab | Content |
|---|---|
| **Pipeline** | Dense table (not tall cards) of jobs: stage, title, builder to reviewer, model, attempt and ladder step, elapsed, verdict. Filters: account, stage, family, problems only, text search. **Problems grouped by cause** (usage stop, no commits, gate fail, stalled, timeout) with counts, oldest first, bulk Acknowledge for superseded items. **Problems older than 24 h, or marked superseded, start collapsed** under a count ("14 older / superseded") and expand on click. Row expand shows attempts timeline, review verdicts, checklist (today's card content). |
| **Free route** | **Cascade ladder** (WP-U5b): a vertical ladder of tiers in rank order (pure SVG or CSS). Each running ftq job sits on its current rung; arrows show that job's handoffs from lane to lane, labelled with the reason and whether it waited or handed off. Disabled and timeout lanes are greyed or marked; a text alternative (ordered list) sits beside or under the drawing for accessibility. **Testing progress** (WP-U5): for each model in the test queue or on probation, jobs done out of the target, pass/fail so far, distance to ranked / timed out / disabled, and probe-pending. Tier ranking table: rank, lane, model, family, pass rate over the last 10 jobs, status (active, idle, 12 h timeout until HH:MM, probe pending, probation, disabled). Disabled lanes collapsed under one row ("59 disabled"). Cascade event list (last 20) remains as a readable log under the ladder. Reset strip per provider with countdowns. Local auto-merge feed. Catalog changes. OR quota and daily floors. |
| **Accounts** | Per account: windows, concurrency, **real** cost (percent, jobs, tokens, overage dollars) and the **estimate**, per-model breakdown, provider health (replaces `WorkUsagePanel`), overage timer and controls where allowed. |
| **Queue** | ftq queue by state; jobadvance queue and chains in flight; held items with reason. **The retired FU queue is not shown and has no controls.** |
| **Ship** | pushdeploy: ENABLED, timer, per-repo commits ahead, last result, flags and STOP files, scrubbed log tail, last backup path, Pause / Resume / Run now (WP-S4). |
| **Digest** | `suppressed.jsonl` feed grouped by level (ACT, OK, ...) with the 30 min digest line. |
| **Audit** | Approvals and command history (who, what, when, outcome) from the audit log. The whole app is admin-only, so this is just another tab. |

Phone: Simple only by default (a layout choice, not a permission); Detail tabs become a horizontal scroll list; tables become cards below 600 px.

### 3.3 Refresh behaviour

- `Poller` task `work-summary` at 30 s (+/- 2 s jitter), paused while the tab is hidden (existing behaviour), one in-flight request at a time.
- Refresh button forces an immediate run, sharing the same in-flight guard; disabled with a spinner while loading.
- "Updated Ns ago" ticks every second from `generated_at`; turns amber over 90 s and red over 180 s (three missed collector runs) with the existing stale banner.
- Detail tabs fetch only their own slice, on first open and on each poll while open.
- `App.vue`'s 30 s problem-count poll on other pages stays; it must keep reading the small summary, not the whole board.

## 4. Data sources and API

Principle: **one sanitized document, additive fields, sliced responses.** Collector blocks are optional; an older collector must not break the page (hide the panel, never throw).

### 4.1 Collector additions (`tools/workboard/`, schema stays 1, new top-level blocks)

| Block | Source files | Content (bounded) |
|---|---|---|
| `accounts[]` | `claude.profiles`, `providers`, `ledger`, `pools`, items, ftq lanes, approval files, a checked-in rate table | id, label, plan, concurrency `{used,max}`, `windows[]` `{label,pct,resets_at,source,stale}`, `overage` `{capable, state: never/off/on/expiring, until, remaining_s}`, `usage` `{pct, jobs, tokens, overage_usd}` (real, `null` when the provider does not report it), `cost` `{today_usd, week_usd, overage_usd, estimate_usd, estimate_label: "estimate", basis, as_of}`, `tokens`, `jobs` `{today,ok,failed}`, `state`. Cursor and Codex percents stay `null` where no source exists; jobs and tokens still show. |
| `freetier.tiers[]` | `state/test-queue.json` | lane, rank, rate, passes, jobs (last 10), model, enabled |
| `freetier.cascade[]` | `state/cascade-decisions.jsonl` (last 20) | t, event, action, lane, job, kind, reset_s, source, reason |
| `freetier.timeouts[]` | `state/model-timeouts.json`, `probation.json` | lane, until, probe_pending, consec_fail, last_kind |
| `freetier.testing[]` | `state/test-queue.json`, `state/probation.json`, `state/model-timeouts.json`, ftq rules | Per model in the test queue or on probation (and any lane with `probe_pending`): `lane`, `model`, `state` (`testing` / `probation` / `probe_pending` / `timeout` / `disabled`), `jobs_done`, `jobs_target` (10 unless ftq says otherwise), `passes`, `fails`, `distance` `{to_ranked, to_timeout, to_disabled}` (remaining jobs or remaining failures, or `null` if not applicable), `probe_pending`, `probe_job`, `timeout_until`, `consec_fail`, `consec_ok`, `timeouts_in_7d`. The collector applies the existing ftq rules (rank after the target window; 2 consecutive real failures then a 12 h timeout and a probe; a 3rd timeout within 7 days then disabled) so the UI does not reimplement policy. |
| `freetier.summary` | derived from the blocks above | For the Simple strip and the `view=summary` payload: `active`, `testing`, `timeout`, `next_reset` `{provider, until, remaining_s, source}`, `top_ranked` `{lane, model, rate}`. Bounded and small. |
| `freetier.ladder` | `tiers`, `cascade`, running ftq jobs | Bounded join for the ladder: `rungs[]` `{lane, model, rank, status}` in rank order, plus `jobs[]` `{id, lane, handoffs[]}` each with `{from, to, action: wait or handoff, reason, t}`. No job bodies. |
| `freetier.resets[]` | `state/reset-cache.json` | provider:model, kind, until, source |
| `freetier.queue` | `~/claw/freetier/queue.json` | counts by state, next 10 with reason; no job bodies |
| `freetier.lanes[].job` fix | ftq jobs | job mapping so busy counts match (F6) |
| `pipeline` | `claude-jobs/queue/queue.json`, `chains.json`, `reviews/` | counts by status and builder, in-flight chain entries (kind, builder, model, next), latest verdict per item with builder family and reviewer family, ladder step; a `superseded` flag and `ended_at` so the UI can auto-collapse |
| `triage` | `triage/STOP-*`, `PUSHDEPLOY-*` (uncleared), `suppressed.jsonl` tail (30) | flags and digest rows, ids and one-line reasons only. Stop emitting `fu-queue-stopped`. |
| `pushdeploy` | `state.json`, `pushdeploy.log` tail (scrubbed), ENABLED stat, `git rev-list --count origin/main..main` per repo (no fetch) | enabled, last_run, per-repo ahead, last result, flags, blocked_since |
| queues | — | Do not promote the retired FU queue. If `queues[]` still exists for compatibility, the new views ignore `fu` / `queue` / `fu-queue` and never render its controls. |

The collector must never read `.env`, token files or `config.php`, and must pass every free-text field through the existing `scrub.py` / `mask_secrets`.

Cost figures reuse the existing `cost_kind` vocabulary in `tools/workboard/cost_rollup.py` (`free`, `api_equiv`, `estimate`). Real overage dollars are only shown when a provider reading supplies them; they are never inferred from the estimate. The estimate uses a checked-in rate table (model × $/token, with an `as_of` date) and is always labelled "estimate". A missing rate is `null`, not zero.

### 4.2 Sidecar and PHP endpoints

- Keep `GET /tower/workboard` as the default full document (Home tile, nav badge). The new page prefers sliced views; old tests that read the full document stay valid for the sidecar, not for the replaced UI.
- Add query views on the same sidecar route, whitelisted in PHP: `GET /tower/workboard?view=summary` (about 30 KB: header facts, accounts, running[], next[], attention[], pushdeploy summary, today line), `view=pipeline&stage=&limit=&cursor=`, `view=freeroute`, `view=queue`, `view=ship`, `view=digest`, `view=accounts`. Anything outside the whitelist returns 400.
- ETag from `generated_at`; `If-None-Match` returns 304 so the 30 s poll costs almost nothing when the collector has not run.
- Every new field gets a sanitizer entry in `sidecar/workboard.py` and a sanitizer test (F10).
- Approvals (section 6): extend `POST /tower/workboard/command` and `GET /tower/workboard/command/{id}`; add `GET /tower/workboard/preview?kind=...` (read-only, no side effects); add `GET /tower/workboard/audit?limit=`. Every state-changing route keeps the house admin gate and CSRF (trap 74).

## 5. Visual direction

Match NC Tower, then raise the polish:

- **Chrome**: keep the Tower header and pill nav, `Section` cards (rounded `--border-radius-large`, 1 px `--color-border`), Nextcloud CSS variables only. Both light and dark themes must work with no hard-coded colours.
- **Hierarchy**: one verdict at the top; cards in a 12-column grid (Running 8 / Accounts 4 on wide screens); big numbers for the few facts that matter, small muted text for the rest.
- **Status language**: four semantic states (ok, warn, crit, idle) mapped to `--color-success`, `--color-warning`, `--color-error`, `--color-text-maxcontrast`; used the same way for dots, ribbons, bars and chips. Never colour alone: every state has a text or icon too.
- **Account identity**: a small fixed dot per account (p1, p2, Codex, Cursor, SuperGrok, free) reused on running cards, tiles, queue rows and tables.
- **Stage ribbon**: four segments with the current one lit, a stall or failure turning it amber or red.
- **Cascade ladder**: a vertical SVG or CSS drawing, Nextcloud colours only, no new libraries (no D3, mermaid, or npm dependency). Rank 1 at the top. A running job is a labelled token on its rung. Handoff arrows are solid; a wait is a dashed or annotated arrow. Disabled and timeout rungs use muted colour **and** a text mark (`disabled`, `timeout until 8:50 PM`), never colour alone. A visually hidden or adjacent ordered list is the accessible equivalent. On a phone the drawing may scroll vertically in a capped-height pane; arrows remain readable as a short list (from, to, reason, waited or handed off).
- **Free route strip**: one compact row, same card chrome as the rest of Simple, clearly a button or link (focus ring, a real button or anchor), not a dead summary.
- **Numbers**: tabular figures, one time format (PT, `9:16 AM`, relative "4 min ago", tooltip with full timestamp), one money format. Estimates always carry the word "estimate".
- **Overage timer**: a compact countdown (`1h 42m`) next to the Approve / Revoke control, with a stepper or typed duration to adjust it. Expired reads "Off". p1 has no timer.
- **Density**: Simple is airy (24 px card padding, 16 px base); Detail is dense (tables, 8 px grid, 32 px rows).
- **Motion**: only a 150 ms fade on refresh values and the spinner; no animation that moves layout. The countdown ticks once a second, locally, and is cleaned up on destroy.
- **Icons**: `NcTowerIcon` set only. No emoji, no external fonts, no CDN (CSP).
- **Accessibility**: 44 px touch targets (existing rule), focus rings, `aria-live="polite"` on the "Updated" text and on live countdowns, ribbon steps as an ordered list with text labels, tables with real `th scope`.
- **Empty and failure states** are designed: nothing running ("Idle. Next: ..."), no data from an older collector ("Not reported yet"), stale and error banners.

## 6. Approval actions (safety design)

### 6.1 What "approve push and deploy" means (r2)

pushdeploy stays autonomous. The page does not invent a second pipeline and does not hold the 10-minute timer for a per-batch gate. It gives Sarge manual control over that flow:

| Action | Verb | Effect on the host | Class |
|---|---|---|---|
| Pause auto push/deploy | `pushdeploy_pause` | Host runner removes `~/.config/pushdeploy/ENABLED`. Pause is immediate and needs one confirm. | C1 |
| Resume auto push/deploy | `pushdeploy_resume` | Host runner recreates ENABLED. Needs the typed confirm. | C3 |
| Run now (per repo, push, deploy or both) | `pushdeploy_run_now` | Host runner runs `pushdeploy.py run --live --repo <gcs\|tower>` with fixed argv (optional `--push-only` / `--deploy-only` as allowlisted args). **Every existing pushdeploy check still applies.** | C3 |
| Clear a pushdeploy flag or STOP file | `pushdeploy_clear_flag` | Renames the file to `.cleared-<ts>` (the convention already used). | C2 |

The dormant `approve_deploy` verb is retired from the UI. A held flag is cleared, then Run now (or the timer) proceeds through the ordinary checks. The verb may be removed from the allowlist in WP-S1 so a forged request 400s.

### 6.2 Overage (r2)

| Action | Verb | Effect on the host | Class |
|---|---|---|---|
| Approve or extend overage | `approve_overage` | Writes `~/claude-jobs/approvals/overage-<account>.json` `{account, user, at, until, duration_s, reason}`. `account` is an allowlisted id (`p2`, `codex`, `cursor`, and any other overage-capable account the host advertises). **`p1` is not a legal value and is refused at every layer.** `until` must be in the future and at most **12 hours** from now. One active file per account; a new approval replaces the previous one and both writes are logged. | C3 |
| Adjust the remaining time | same verb, new `until` | Same file replace, typed confirm if the new `until` is later than the current one; one confirm if it is sooner. Logged either way. | C3 / C1 |
| Revoke overage | `revoke_overage` | Deletes that account's file. Immediate, one confirm. Logged. | C1 |

**Expiry:** the launch guards (`ccprofile.py`, `ccguard.py`, and the Codex / Cursor equivalents wired in WP-S2) are the authority. They treat overage as allowed only while the file exists, parses, names that account, and `until` is strictly in the future. When the timer expires, overage is off with no further UI action. A missing, malformed, stale or p1 file is a **refusal** (fail closed). The 5 h 98% and weekly 98% stops in those guards still apply and cannot be overridden by an approval.

**UI:** each capable account tile has Approve (or Revoke when on) and a countdown / duration control next to it. Recommended default duration is **2 hours**, in 15-minute steps, min 15 minutes, max 12 hours (open question in section 10). p1 shows "Overage: never" with no control, even if a forged board says otherwise.

**Does not exist as a verb, and the server rejects it even if the request is forged:** profile 1 overage in any form, gateway or container restart, anything touching real aircraft or arming, version bump, force push, merge, rebase, Opus launch, gate skip, reading a secret, the retired FU-queue verbs once S1 drops them.

### 6.3 Layers (all must pass; the UI is only the first)

1. **UI**: buttons disabled with a plain reason when a known blocker applies (p1, not capable, kill switch, already at the 12 h cap). This is a convenience, never the control.
2. **PHP**: `requireGroupAccess()` plus `isAdmin` (the house gate; trap 74: no `#[NoCSRFRequired]` on any state-changing route), CSRF, per-user rate limit (exists), user id taken from the session, never the body. Any Nextcloud admin may approve; there is no extra user-id allowlist.
3. **Sidecar**: strict allowlist validation (`VERBS` is the single source; the runner imports it), id and duration regexes, free text capped at 500 chars and never a shell argument. A hard-limit table in code (not config) lists the never-verbs and the never-accounts (`p1`); tests assert each is refused. `approve_overage` with `account=p1` is refused even if it is otherwise well-formed.
4. **Preview then confirm**: `GET preview` computes server-side what would happen (for run-now: repo, commits ahead, apps to deploy, current armed state, open flight session, maintenance mode, flags, last gitleaks result; for overage: account, plan, current state, requested until, cap remaining) and returns a **preview hash** over those facts (and the head SHA for run-now). The confirm POST must carry that hash. If anything changed, it is refused as `stale_preview` and the UI shows the new preview. A preview expires in 10 minutes.
5. **Typed confirmation**: the dialog requires typing a phrase generated by the server (for example `deploy gcs 5.0.134`, `overage p2 until 5:00 PM`, `resume pushdeploy`). Button copy states the effect. No keyboard shortcut or default-focus on the confirm button.
6. **Host runner (authoritative)**: re-validates the allowlist, checks the kill switch, runs the armed probe for C2 and C3 (`assert-safe-to-rebuild.sh`; refuse if any aircraft or sim is armed or a flight session is open — especially for run-now), re-checks the preview hash, then performs one fixed function. Fail closed: a missing probe result is a refusal with a visible reason (trap 16). It never runs a shell string. Overage file writes are atomic (write temp, fsync, rename).
7. **Idempotency and replay**: one UUID key per confirm click; the same key retried returns the original result; a lock is held across prune, lookup and insert (trap 68).
8. **Audit**: every request, refusal, execution, adjustment and expiry-visible revoke appends one line to `~/claude-jobs/workboard-audit.log` (user, verb, args, preview hash, outcome, reason; free text masked). The Audit tab renders it. A wake notice goes to Alfred on every approval and every refusal of a C3 verb. Sarge is messaged only for failures, per the existing builder-job-finished routine.
9. **Kill switch**: `~/claude-jobs/.workboard-controls.off` disables every verb; the page shows a "Controls are off" banner.
10. **Honest status**: the UI shows an outcome only from the runner's result (`done`, `refused: <reason>`, `unknown`), never optimistically (trap 15). A refused or unknown outcome stays on screen until dismissed. The countdown is computed from the server's `until`, not from the time the button was clicked.

## 7. Build slices (Claude Sonnet)

Conventions for every slice
- Own branch `feat/wp-<id>` from local main of nc-tower, "Push allowed: NO", Co-authored-by trailer, progress file `docs/plans/wp-<id>.progress.md` with checkboxes and commit shas (trap 75).
- Size limit for Sonnet: at most about 6 files and 500 changed lines excluding tests and fixtures. A slice that needs more is split before it starts.
- Tests: every UI slice needs real `mount()` tests (happy-dom, the repo's vitest setup), not view-model-only tests. Python slices need unittest cases with fail-first coverage. Run `npx vitest run`, the `tools/workboard` unittest discovery, and the sidecar tests, then gitleaks, before "done".
- Gate: cross-family review (Codex or Composer 2.5; never GPT on Cursor), then the merge test and gitleaks under the merge lock. Tower has no auto-merge step, so Alfred merges by hand.
- Do not run `npm install` anywhere (trap 25).
- Builders target Claude Sonnet on profiles 1 and 2 in tandem, one job per profile. Safety slices (S) run Sonnet only after the data slices land, stop at round 3 of the tier ladder, and never go to a free lane.

Common traps (every slice must list the ones that apply in its progress file; numbers refer to `~/claude-jobs/plans/KNOWN-TRAPS.md` unless marked WT)
- **WT-1 Sanitizer allowlist (F10).** A new collector field that the sidecar sanitizer does not list is silently dropped. Add field, sanitizer and test together.
- **WT-2 Optional blocks.** Every new block may be absent (old collector, partial write). Hide the panel or show "Not reported yet"; never throw, never show a fake zero (traps 15, 16).
- **WT-3 Do not hide to simplify (trap 17), except the FU queue.** Sarge's r2 ruling removes the retired FU queue and its controls. Every other existing control and warning must stay reachable and be tested. The progress file must cite that ruling when FU UI or verbs are deleted.
- **WT-4 Existing contracts.** Keep `problem-count` emitted by `Work.vue` for `App.vue`, and the board shape used by `workboardTile.js` and `homeWorkTile.spec.js`. There is no classic fallback: when a slice replaces a control or a DOM contract, it updates the matching mount tests in the same slice and says so in the progress file.
- **WT-5 Vue 2.7 only.** Options API, `this.$set` for new reactive keys, no `<script setup>`, no Vue 3 syntax. Scoped styles: use `::v-deep`, and remember the vitest plugin does not scope them.
- **WT-6 Poller hygiene.** Timers and listeners cleaned in `beforeDestroy`; guard `this._isDestroyed` after awaits; the manual refresh, the 30 s tick and any countdown share cleanup; no second poll for the same data (App.vue already polls problem count).
- **WT-7 Time.** One helper formats every time in PT (America/Los_Angeles); inputs are ISO with any offset, or epoch seconds from the freetier state files (floats). Never display raw ISO. Countdowns use the server `until`.
- **WT-8 No raw HTML.** Text interpolation only, no `v-html`, for every board string (job titles, reasons, log lines) (trap 15 family).
- **WT-9 Theme.** Nextcloud CSS variables only; test that no hex colour appears in the new SCSS except as a documented fallback; check dark mode with the harness.
- **WT-10 mask_secrets collisions.** Long opaque-looking ids and full SHAs can be masked by `mask_secrets`. Use 7-character short SHAs and keep ids under the existing pattern `^[a-z0-9][a-z0-9._-]{0,79}$`; add a test with a realistic id.
- **WT-11 Payload size.** Summary view at most 40 KB with today's 346 items; add a test that fails above 60 KB on the fixture.
- **WT-12 Fixture parity.** The page fixture is derived from a sanitized copy of the real board (no secrets, ids kept). One shared fixture file feeds the sidecar tests, the collector tests and the mount tests (trap 28).
- **WT-13 Free-lane honesty.** "Busy" counts come from running jobs, not lane status alone (F6). Disabled lanes are counted, not listed, in Simple.
- **WT-14 Safety UI only shows server truth** (trap 15) and every approval path is enumerated in a write-path table in the S slices' progress files (trap 29).
- **WT-15 Estimates and real dollars are never mixed.** An estimate is labelled "estimate". A missing real figure is "—" or "not reported", never a silent substitute of the estimate. p1 never renders an overage control.

### 7.1 Slice list

| ID | Title | Kind | Depends | Size |
|---|---|---|---|---|
| WP-D1 | Collector: free-route block (tiers, cascade, timeouts, resets, ftq queue, lane job fix) **plus** `testing[]`, `summary`, and `ladder` joins | data (Python) | none | M |
| WP-D2 | Collector: pipeline and triage blocks (chains, reviews, STOP/PUSHDEPLOY, digest); stop emitting `fu-queue-stopped`; mark superseded / ended_at | data (Python) | none | M |
| WP-D3 | Collector: `accounts[]` with real usage and a labelled estimate; overage state from approval files | data (Python) | D1 | M |
| WP-D4 | Collector: `pushdeploy` block | data (Python) | none | S |
| WP-D5 | Sidecar sanitizers (including `testing[]`, `summary`, `ladder`) and `?view=` slices, ETag, PHP whitelist, payload test | data (Python + PHP) | D1–D4 | M |
| WP-U0 | Work shell: split `Work.vue`, Simple/Detail switch, 30 s poll + refresh button + "updated" text, design tokens. **No classic fallback.** Old sections remain temporarily until later slices replace them. | UI | none (uses current `GET /tower/workboard` until D5) | L, split in two if over limit |
| WP-U1 | Simple: status bar, Needs you strip (no FU-queue item), **and the tappable Free route summary strip** | UI | U0, D1, D2 | M |
| WP-U2 | Simple: Running now cards with stage ribbon | UI | U0, D2 | M |
| WP-U3 | Simple: Accounts tiles (real + estimate, p1 has no overage control); Detail: Accounts tab | UI | U0, D3 | M |
| WP-U4 | Simple: Next up; Detail: Queue tab. **Remove the FU queue and its controls**; update or drop the mount tests that asserted them. | UI | U0, D1, D2 | M |
| WP-U5 | Detail: Free route tab (ranking table, **per-model testing progress**, resets, catalog, OR, auto-merge). Ladder is WP-U5b. | UI | U0, D1 | M |
| WP-U5b | Detail: **cascade ladder** (SVG or CSS, running jobs, handoff arrows, greyed timeout/disabled rungs, text alternative, mount tests) | UI | U0, D1, U5 | M |
| WP-U6 | Detail: Pipeline tab (dense table, problem grouping, auto-collapse older than 24 h or superseded, expand) | UI | U0, D2, D5 | L |
| WP-U7 | Simple Shipping card; Detail: Ship (read-only until S4) and Digest tabs | UI | U0, D2, D4 | M |
| WP-S1 | **SAFETY** Host: approval store, new verbs (pause/resume/run-now, overage approve/revoke), retire FU and dormant `approve_deploy` verbs, preview and audit endpoints, hard-limit table including p1 | host Python + PHP | D5 | L |
| WP-S2 | **SAFETY** Host: `ccprofile.py` and `ccguard.py` (and Codex / Cursor equivalents) read the overage approval file; expiry fail-closed; p1 never; pushdeploy already honours ENABLED and is wired for run-now | host Python | S1 | M |
| WP-S3 | **SAFETY** UI: approval dialog (preview, typed confirm, honest outcome), overage duration stepper, Audit tab | UI | S1, U0 | L |
| WP-S4 | **SAFETY** UI: wire pushdeploy Pause / Resume / Run now and per-account overage controls (not p1) into Needs you, Shipping, Accounts | UI | S2, S3, U1, U3, U7 | M |
| WP-U8 | Polish: responsive, dark mode, a11y pass, empty and error states, before/after screenshots, docs and CHANGELOG. **No version bump.** | UI | all U | M |

Suggested rounds: **Round 1** D1 D2 D4 and U0 in parallel (two Claude profiles plus Codex or Composer reviews), then D3 D5. **Round 2** U1 to U4 (Needs you and the Free route strip move to the top; FU queue comes out). **Round 3** U5, U5b, U6, U7 (U5 then U5b). **Round 4** S1 to S4 (sequential, Alfred line-by-line review). **Round 5** U8; Sarge chooses the release version. The new view is the Work page as soon as each slice merges; there is no compatibility URL.

### 7.2 Slice details

Each block lists scope, files, mount() or test requirement, and the traps to list in the progress file (WT = section 7 list, numbers = KNOWN-TRAPS).

**WP-D1 Free-route block.**
Scope: read the ftq state files listed in 4.1, bounded and read-only; emit `freetier.tiers/cascade/timeouts/resets/queue`; **also emit `freetier.testing[]`, `freetier.summary`, and `freetier.ladder`** (r3). Derive testing progress from the existing ftq rules (target window, usually 10 jobs; 2 consecutive real failures then a 12 h timeout and a probe; a 3rd timeout within 7 days then disabled) so the UI does not reimplement policy. Include probe-pending lanes even when they are not otherwise in the test queue. `summary` is small enough for `view=summary`. `ladder` is a bounded join of rungs plus running jobs and their handoff lists, no job bodies. Fix the lane to job mapping after confirming the cause in code (F6) and say so in the progress file.
Files: `tools/workboard/freetier.py`, `collect.py` (wiring), tests under `tools/workboard/tests/`. If this exceeds about 500 lines excluding tests, split the testing / summary / ladder derivation into `tools/workboard/freetier_testing.py` in the same slice only if it still fits; otherwise stop and cut a WP-D1b before merge.
Tests: unittest with fixtures copied from the live files (secrets absent): tiers sorted by rank; epoch floats to ISO; missing file gives block absent, not zero; busy count equals running jobs; a probation lane with 8/10 passes reports `jobs_done=8`, `jobs_target=10`, `distance.to_ranked=2`; a lane with one consecutive real failure reports `distance.to_timeout=1`; a lane with two timeouts in 7 days reports `distance.to_disabled=1`; `probe_pending: true` appears in `testing[]`; `summary.active/testing/timeout` and `top_ranked` match the fixtures; `ladder.jobs` handoffs preserve wait versus handoff and the reason; a missing cascade file yields empty handoffs, not an error.
Traps: WT-1 WT-2 WT-7 WT-10 WT-12, 16.

**WP-D2 Pipeline and triage blocks.**
Scope: summarise `queue/queue.json`, `chains.json`, newest verdict per item from `reviews/` with builder and reviewer family, `STOP-*.md` and `PUSHDEPLOY-*.md` without `.cleared-*`, `suppressed.jsonl` last 30 rows. Emit `superseded` and `ended_at` for auto-collapse. **Stop emitting the `fu-queue-stopped` Needs Sarge item.**
Files: new `tools/workboard/pipeline.py`, `collect.py`, tests.
Tests: unittest; STOP files with a `.cleared-` suffix are excluded; `fu-queue-stopped` is absent even when `.fu-queue.stop` exists; bounded reads (the 3 MB ftq queue and 1,119 triage files must not be fully parsed each run: stat-only listing plus targeted reads); a performance test that a collector pass stays under its current budget.
Traps: WT-1 WT-2 WT-3 WT-10 WT-12, 16, 17 (cite the r2 ruling).

**WP-D3 `accounts[]`.**
Scope: derive the six accounts from profiles, providers, ledger, pools, items and approval files; **real** usage (percent, jobs, tokens, overage dollars when reported) and a labelled **estimate** from the checked-in rate table; concurrency from lock counts against the rules (p1 one, p2 one, Codex one, Cursor five); overage `{capable, state, until, remaining_s}` with p1 hard-coded `capable: false, state: never`.
Files: new `tools/workboard/accounts.py`, `collect.py`, a rate-table fixture, tests.
Tests: unittest; Cursor and Codex percents are `null` with `stale: true` when no source exists, never 0; a missing rate yields `estimate_usd: null`, not 0; estimate and real figures are separate keys; a p1 approval file (if somehow present) still yields `state: never`; cost basis string is one of a fixed set.
Traps: WT-1 WT-2 WT-12 WT-15, 15, 16.

**WP-D4 pushdeploy block.**
Scope: read `state.json`, tail the log (scrubbed through `scrub.py`), stat ENABLED, per-repo `git rev-list --count origin/main..main` without fetching, and a git lock timeout.
Files: new `tools/workboard/pushdeploy_state.py`, `collect.py`, tests.
Tests: unittest with a temp git repo; a missing state file gives `enabled: false, last_run: null`; nothing read from `.env` or config; token-looking strings in the log are masked.
Traps: WT-1 WT-2 WT-10, 16.

**WP-D5 Sidecar slices and PHP whitelist.**
Scope: sanitizers for every D1–D4 field, **including r3 `freetier.testing[]`, `freetier.summary`, and `freetier.ladder`**; `?view=` slicing; ETag and 304; PHP query whitelist and pass-through of `If-None-Match`; payload size test. `view=summary` carries `freetier.summary` only (not the full lane list or ladder). `view=freeroute` carries tiers, testing, ladder, cascade, resets, catalog, and OR quota.
Files: `sidecar/workboard.py`, `sidecar/app.py`, `lib/Controller/TowerController.php`, `appinfo/routes.php` (only if a route changes), `sidecar/test_workboard.py`, `tests/unit` PHP test.
Tests: sanitizer drops unknown keys and keeps known ones for every new block, including `testing[].distance` and ladder handoffs; a bad `action` or `state` is dropped or nulled, not passed through; 400 on an unknown view; 304 round trip; summary under 60 KB on the fixture and does not include `ladder` or the full `lanes` list; the unsliced `GET /tower/workboard` still returns a schema-1 document for the Home tile and nav badge.
Traps: WT-1 WT-10 WT-11 WT-12, 70, 74.

**WP-U0 Shell.**
Scope: extract the view-model helpers out of `Work.vue` into `services/workFree.js`; add `WorkShell.vue` (status bar slot, view switch, tab router via `?view=&tab=`), 30 s tick with jitter, manual refresh, "updated" ticker, stale colours, SCSS tokens partial `src/styles/work-tokens.scss`. **No `?ui=classic`.** The current sections still render under the new shell until U1–U7 replace them, so the page never has two modes. Switch the poll to `view=summary` once D5 lands; until then it reads the whole board.
Files: `src/views/Work.vue` (shrinks), new `src/components/work/WorkShell.vue`, `src/services/workFree.js`, `src/styles/work-tokens.scss`, `Poller` use, tests.
mount() tests: mount `Work` with a mocked `fetchBoard`; assert Simple is default; switch persists in `localStorage` and URL; fake timers: one poll per 30 s, none while hidden, none after destroy; the refresh button triggers one load and is disabled while loading; "Updated 12 s ago" and the amber and red thresholds; `problem-count` still emitted; there is no classic query that restores the old chrome.
Traps: WT-3 WT-4 WT-5 WT-6 WT-9, 17.

**WP-U1 Status bar, Needs you, and Free route strip.**
Scope: verdict pill from attention items, Needs you rows (Needs Sarge answers reuse the current Answer dialog; pushdeploy and STOP rows are read-only until S4), each with cause, age and the single clearing action or "Open detail". The `fu-queue-stopped` item is not rendered even if an old board still sends it. **Free route summary strip** (r3): from `freetier.summary`, show active count, testing count, timeout count, the next reset countdown (PT, cleaned up on destroy), and the top-ranked model. The whole strip is a button or link that sets `?view=detail&tab=free` (the same switch WP-U0 already owns). Omit the strip when `freetier` or `summary` is absent. No ladder drawing in this slice.
mount() tests: empty board shows "All good" and no Needs you section; a Needs Sarge ask, a STOP and a pushdeploy flag each render; a `fu-queue-stopped` fixture row is ignored; Answer still posts `answer_needs_sarge` with the right args; verdict severity ordering; phone width. Strip: a fixture with `active=6`, `testing=4`, `timeout=2`, a `next_reset`, and `top_ranked` renders those facts; clicking or pressing Enter on the strip emits or performs the Detail / Free route navigation; a 1 s reset countdown ticks with fake timers and stops on destroy; the strip is absent when `summary` is missing.
Traps: WT-2 WT-3 WT-4 WT-6 WT-7 WT-8, 15, 17.

**WP-U2 Running now.**
Scope: running card with title, model chip, lane or account chip, four-step ribbon, elapsed, attempt and ladder text, reviewer family. Stalled items show amber and "no output for N min".
mount() tests: a build, a review, a merge test and a stalled item each light the right step; free-lane, p1, p2, Codex and Cursor fixtures show the right chip; nothing running shows the empty state with the next job; long titles truncate with a tooltip.
Traps: WT-2 WT-7 WT-8 WT-13, 15.

**WP-U3 Accounts (Simple tiles, Detail tab).**
Scope: six tiles; windows with `UsageBar`; concurrency; **real** percent, jobs, tokens and overage dollars; the **estimate** on a separate line labelled "estimate"; p1 badge "Overage: never" with no button and no timer; provider health moved into the Detail tab with plain-language states and no raw ISO times. Overage controls themselves arrive in S4; this slice only renders state.
mount() tests: p1 never shows an overage action, even if the fixture says `overage: true`; Cursor null renders "not reported" not "0"; the estimate is labelled and is not used in place of a missing real figure; `Composer trial 9/5` wording is pinned; `WorkUsagePanel.spec` equivalents migrated.
Traps: WT-2 WT-7 WT-9 WT-12 WT-15, 15, 16.

**WP-U4 Next up and Queue tab.**
Scope: merged next-five list with reasons; Queue tab shows ftq counts, jobadvance queue, held reasons. **Remove the FU queue section and the Start runner, Pause, Save order and drag-reorder controls.** Update or delete the mount tests in `workControls.spec.js` / `workView.spec.js` that asserted those controls, and cite the r2 ruling in the progress file.
mount() tests: no element with `data-verb` of `fu_queue_pause`, `fu_queue_resume` or `reorder_queue`; no "Start runner" / "Save order" text; "why waiting" text for usage stop, held and queue position; "+n more" opens the Queue tab; a fixture that still includes a FU `queues[]` entry is ignored.
Traps: WT-3 WT-4 WT-8, 17 (cite the r2 ruling).

**WP-U5 Free route tab (no ladder).**
Scope: the Free route tab chrome and everything except the cascade ladder (that is WP-U5b). Tier ranking table with disabled lanes collapsed ("59 disabled", expandable); status chips including `timeout until 8:50 PM`, `probe pending`. **Per-model testing progress** (r3): a compact row or card per `freetier.testing[]` entry showing jobs done out of the target (for example `8 / 10`), pass/fail so far, the distance to ranked, timed out or disabled ("2 more jobs to rank", "1 more fail to timeout", "1 more timeout in 7 d to disable"), and a probe-pending mark when `probe_pending` is true. Reset countdowns (a 1 s ticker local to the tab, cleaned on destroy); the cascade event list as a readable log (the drawing is U5b); auto-merge feed; catalog and OR quota. Leave a named slot or mount point in the tab (`FreeRouteLadder` or an empty `data-ladder` region) for U5b to fill; U5 must render cleanly with that slot empty.
Files (keep to about 6): `src/components/work/FreeRouteTab.vue`, `src/components/work/TestingProgress.vue`, a small view-model helper if needed, the tab styles, and the specs. If this would exceed about 500 lines excluding tests, stop and split before merge.
mount() tests: 79-lane fixture renders under 200 DOM rows with the collapsed group; tiers sorted by rank; a timeout lane shows its end time in PT; a testing row shows `8 / 10`, pass/fail, and the three distance phrases from the fixture; a `probe_pending` row is marked as such; countdown ticks with fake timers and stops on destroy; absent `tiers` hides the table and shows "Not reported yet"; absent `testing` hides the progress panel, not the tab; the ladder slot is present and empty (U5b fills it).
Traps: WT-2 WT-6 WT-7 WT-13, 15.

**WP-U5b Cascade ladder.**
Scope: one presentational component, **pure SVG or CSS**, no new heavy dependencies and no `npm install` (trap 25). Draw `freetier.ladder.rungs` as a **vertical ladder in rank order** (rank 1 at the top). Show each running ftq job from `ladder.jobs` as a token on its current rung. Draw arrows for that job's `handoffs`, from lane to lane, labelled with the reason and whether it waited or handed off (solid arrow for a handoff, dashed or annotated for a wait). Disabled and timeout rungs are greyed **and** marked with text (`disabled`, `timeout until 8:50 PM`). Include a text alternative (an ordered list of rungs and a list of "job: from → to · reason · waited/handed off") so the drawing is not the only representation. Phone: the drawing sits in a capped-height pane that scrolls vertically; the text alternative stays visible. Colours are Nextcloud CSS variables only. No D3, mermaid, canvas library, or icon font. Mount into the slot U5 reserved; if U5 is not yet merged, the component must still be testable in isolation.
Files: `src/components/work/FreeRouteLadder.vue`, its scoped styles (in the SFC or a small adjacent scss file), `src/__tests__/freeRouteLadder.spec.js`, plus a fixture. Stay under about 6 files and 500 lines excluding tests.
mount() tests: a three-rung fixture with one running job renders rungs in rank order; the job token is on the current lane; a handoff arrow is labelled with the reason and "handed off"; a wait arrow is labelled "waited" (or the agreed wording) and is visually distinct in a way the test can assert (a class or `data-action`); a disabled rung and a timeout rung have a muted class **and** the text mark; the text alternative lists the same rungs and handoffs; an empty `jobs` list draws the ladder with no tokens or arrows; a missing `ladder` block renders nothing (or a "Not reported yet" from the parent, not a throw); no import of a chart or graph library.
Traps: WT-2 WT-5 WT-8 WT-9 WT-13, 15, 25.

**WP-U6 Pipeline tab.**
Scope: dense table with filters (account, stage, family, problems only, search), problem groups by cause with counts and bulk Acknowledge for superseded items, **auto-collapse of problems older than 24 h or marked superseded** under a count that expands on click, expand row with timeline, review verdicts and checklist (reuse today's markup), existing per-row actions kept (Stop, Mark grade, Requeue, Move builder).
mount() tests: 346-item fixture groups problems by cause; items older than 24 h and superseded items are not in the open list and appear after expand; filters combine; expand shows attempts and checklist; each remaining action still opens its dialog and posts the same verb; bulk Acknowledge posts one `ack_problem` per id with distinct idempotency keys; virtual or paged rendering keeps DOM under a stated bound.
Traps: WT-2 WT-3 WT-4 WT-8 WT-11, 17.

**WP-U7 Shipping card, Ship and Digest tabs (read-only until S4).**
Scope: pushdeploy summary card, Ship tab (ENABLED, timer, ahead counts, last result, flags, log tail), Digest feed grouped by level. No action buttons yet.
mount() tests: disabled shows "Auto push/deploy is off" with the reason; ahead counts and a flag render; log lines render as text (no HTML); empty digest state.
Traps: WT-2 WT-7 WT-8 WT-10, 16.

**WP-S1 (SAFETY) Host approvals.**
Scope: approval store under `~/claude-jobs/approvals/`; verbs `pushdeploy_pause`, `pushdeploy_resume`, `pushdeploy_run_now`, `pushdeploy_clear_flag`, `approve_overage`, `revoke_overage`; retire `fu_queue_pause`, `fu_queue_resume`, `reorder_queue` and the dormant `approve_deploy` from the allowlist (they 400); preview endpoint with hash; audit read endpoint; hard-limit table (never-verbs and never-account `p1`) and its tests; runner handlers using list-form subprocess only; atomic file writes for approvals.
Files: `sidecar/workboard_command.py`, `sidecar/app.py`, `tools/workboard/runner.py`, `lib/Controller/TowerController.php`, `appinfo/routes.php`, tests.
Tests (fail-first): every never-verb and every forged argument (`account: p1`, extra args, unknown verb, over-long text, path characters, `until` more than 12 h, `until` in the past) is refused at PHP, at sidecar and at the runner; stale preview hash refused; replay with the same key returns the original; armed or open flight session refuses run-now with a visible reason; kill switch refuses; a missing armed result refuses (fail closed); the audit line is written for success, refusal, adjustment and unknown; free text never reaches argv; retired FU verbs 400.
Traps: 1, 2, 16, 28, 29, 46, 68, 74, WT-1 WT-3 WT-14. Reviewer checks every write path in the table.

**WP-S2 (SAFETY) Host guard integration.**
Scope: `ccprofile.py` and `ccguard.py` read `approvals/overage-p2.json` (valid only when `until` is in the future, at most 12 h from the `at` stamp, written by the runner, account is p2) in place of `P2_OVERAGE_OK_UNTIL` / `OVERAGE_OK_UNTIL`. p1 ignores any file and stays blocked. The 5 h 98% and weekly 98% stops remain. Codex and Cursor (and any other overage-capable account) get the same reader in their launch guards; WP-S2 first records the actual files it will change (today: `codexjob` already maps a usage cap to `paid_wait`; Cursor's equivalent must be found or added, fail closed). `pushdeploy.py` already keys live runs on ENABLED and on `--live`; run-now uses that path, no second door. Changes to these host scripts live outside the nc-tower repo, on a branch with the existing backups convention; Alfred reviews line by line.
Tests: unit tests on each guard: expired file ignored, missing or malformed JSON fails closed, p1 with a file still blocked, a file for another account ignored, a file past 12 h from `at` ignored, run-now still refuses when ENABLED is absent unless `--live` is used by the runner itself.
Traps: 2, 16, 25, 68, WT-14.

**WP-S3 (SAFETY) Approval dialog, duration stepper and Audit tab.**
Scope: `ApprovalDialog` (fetch preview, show the facts and blockers, show the server phrase, require typing it, disable confirm until it matches, send the preview hash and a fresh key, poll the command to its true outcome), an overage duration control (default 2 h, 15-minute steps, max 12 h, live countdown from server `until`), `AuditTable`.
mount() tests: confirm disabled until the exact phrase is typed; a changed preview shows `stale_preview` and re-renders; refused and unknown outcomes stay visible and never show success styling; double click sends one request; a duration above 12 h cannot be submitted; the countdown ticks from `until` and reads "Off" once expired; Escape cancels without a request; focus does not start on Confirm.
Traps: 14, 15, 16, WT-4 WT-6 WT-7 WT-8 WT-14 WT-15.

**WP-S4 (SAFETY) Wire controls.**
Scope: Pause / Resume and Run now (per repo) on the Shipping card and Ship tab; Clear flag on flag rows; Approve / Revoke and the timer on every overage-capable account tile except p1; Needs you rows get the same actions.
mount() tests: p1 tile has no overage control in any state (including a forged board saying `overage: true` or `capable: true`); each action opens `ApprovalDialog` with the right verb and args; the kill-switch banner disables all; the board is never mutated optimistically; a countdown of 0 shows "Off" and the Approve button, not Revoke.
Traps: 15, 16, 17, WT-14 WT-15.

**WP-U8 Polish and release prep.**
Scope: responsive pass at 360, 600, 1024 and 1440 px; dark mode; keyboard and screen-reader pass; empty, stale and error states; before and after screenshots with the harness; `CHANGELOG.md` entry and `docs/` note. **No version bump** in `appinfo/info.xml` or `package.json` (Sarge approves the release number).
mount() tests: width matrix; `aria-live` text; every section has an empty state; snapshot of key class names only (no brittle full snapshots).
Traps: WT-3 WT-5 WT-9.

## 8. Test and verification plan

- Per slice: targeted vitest or unittest during work, full suite once before "done" (`fasttest --full` on the worktree), gitleaks, cross-family review, merge test.
- Round gates: after Round 2 and Round 3, render the real page through the harness against a fresh copy of the live board and attach screenshots to the progress file. Compare to `assets/01-04` for the before and after.
- Safety slices: Alfred's own line-by-line review plus a Codex or Composer gate; a dry-run on the host with `--dry-run` and the preview endpoint before any live action; the first live approval is performed by Sarge, with Alfred watching the audit log.
- Rollout: the new view is the Work page. There is no compatibility URL. Deploy only through the existing pushdeploy flow when Sarge approves the release version.

## 9. Screenshot harness (read-only, reproducible)

`assets/harness/` holds the five small files used for the screenshots. They build `Work.vue` with the repo's own vite and SFC plugin into a single JS file, stub `@nextcloud/axios` with a local board JSON, and render with headless Chrome. Nothing in the repo or on the live site was touched; the build ran in `/tmp/wp-shot` on the vdroners host.

```
cd /tmp/wp-shot            # node_modules symlinked to the live checkout, src copied
node_modules/.bin/vite build -c vite.config.cjs
google-chrome --headless=new --no-sandbox --allow-file-access-from-files \
  --virtual-time-budget=8000 --window-size=1440,2600 --screenshot=desk.png file:///tmp/wp-shot/index.html
```

Limits: no Nextcloud theme or dark mode; fonts differ from production; the board was the live 09:23 PT snapshot. WP-U0 should turn this into a committed dev-only script (`scripts/work-shot.sh`, not shipped in the app bundle).

## 10. Remaining question

The 9:36 and 9:39 AM PT answers close the previous seven questions. One choice still affects WP-S3 and WP-S4:

**Default overage duration.** The plan uses a **2 hour** default, adjustable in **15-minute** steps, minimum 15 minutes, maximum **12 hours**. Is 2 hours the right default, or do you want a different starting value?

A related scope note, only if you want to tighten it: SuperGrok is currently blocked on an exhausted paid balance (HTTP 402), which is not the same as a timed overage window. The plan does **not** give SuperGrok an overage button unless you say it should have one. Codex is treated as overage-capable via `codexjob`'s existing `paid_wait` usage-cap path; Cursor's equivalent will be found or added, fail closed, in WP-S2.
