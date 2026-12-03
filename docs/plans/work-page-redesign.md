# NC Tower Work page redesign: review and Claude build plan (WP round)

Written by Grok Bot, Thu Dec 3 2026, 9:32 AM PT, after Sarge's 9:21 AM PT answers (t2347s15851).
Status: **plan only. Nothing built, merged, deployed or restarted.** Repo state read: `/media/4TB/nc-tower`, main at `8d937f3`, app 1.19.1.
Live data read: `/media/4TB/ops/state/workboard.json` (09:23 PT), `~/claw/freetier/*`, `~/claude-jobs/queue/*`, `~/claude-jobs/triage/*`, `~/.local/state/pushdeploy/*`.
No secrets, tokens or env files were opened or printed.

Sarge's words: the Work page is "not very intuitive for an end user, very stale, and doesn't represent the new structure and statuses of the free route path".

## 0. Decisions already made (Sarge, 9:21 AM PT)

| Topic | Ruling |
|---|---|
| Users | Both: a **Simple** view and a **Detail** view |
| First screen | Running jobs with model and lane; usage and cost per account (Claude p1 Team, p2 Pro, Codex, Cursor, free lanes); queue and what's next |
| Actions | The page can also **approve push, deploy and overage**. Treated as safety work (section 6) |
| Style | Match NC Tower, more visually pleasing |
| Refresh | Auto refresh about every 30 s plus a manual refresh button |
| Hard limits (server-enforced) | Profile 1 overage never. No gateway restart, no real-aircraft action, no version bump from the page |

## 1. Current-state findings

Evidence: a read-only render of the real `Work.vue` against the live board (screenshots in `assets/`; harness in `assets/harness/`, section 9) plus code review. The harness has no Nextcloud theme, so fonts and greens differ from production; layout, order and content are faithful.

### 1.1 What a user sees (screenshots)

- **F1. The page is about 9,000 px tall on desktop, and the two things that need a human are at about 5,800 px.** 79 free-lane cards render in one column before "Needs Sarge" and "Problems". (`assets/03-desktop-needs-problems-buried.png`, `assets/02-desktop-free-lanes.png`)
- **F2. The header is one run-on line of chips with no hierarchy.** Example: `Slots 2/3 · Reviews 0 · Merge tests 0 · Free lanes 6 · data 92 s old · Queue: 113 left · running pc-sec-simcam-auth · paused · no runner · Free 0/20 busy · OR 75/1000 · OR 75/1000`. The OR chip appears twice. On a phone it is the same sentence wrapped. (`assets/01-desktop-top.png`, `assets/04-phone-top.png`)
- **F3. The usage block is raw data.** Provider timestamps show as `2026-12-03T09:16:13-08:00`. The long SuperGrok HTTP 402 text prints twice. The Cursor line reads `Cursor — · resets Sat Dec 5 09:31 PT (check CheckSubscriptionUsage for the live date) · Stale`. `Composer trial 9/5` shows count above limit with no explanation. Claude p2 shows a red `0/10 ok`. Those last two are **reported, unverified**: they may be real or collector artifacts.
- **F4. The per-slice cost table is mostly empty.** 25 rows (gate reviews, old slices) with "—" in two of three columns. It does not answer "what does each account cost".
- **F5. Free lanes are 79 flat cards, 59 of them disabled.** Counts shown are lifetime built, failed, gate pass and fix. There is no tier rank, no pass rate over the last 10 jobs, no timeout or probe state, no reset time, no cascade handoff.
- **F6. "Free 0/20 busy" contradicts reality.** The same board says `slots.free_lanes_running = 6`, and 4 OpenClaw items are `building` and 2 `stalled`, yet every lane in `freetier.lanes` is `idle` with `job: null`. **Reported, unverified:** most likely the lane to job mapping in `tools/workboard/freetier.py` misses the new ftq job naming. Confirm in code in WP-D1 before fixing.
- **F7. The "Queue" block is the retired FU queue.** `queues[0]` is paused with no runner (`.fu-queue.stop` since Sun Nov 29), 114 rows (68 held, 45 queued). It still offers "Start runner", "Pause" and "Save order". The real queues are not shown as queues: ftq `queue.json` (216 jobs: 6 building, 11 pending, 7 hold_ready, 6 blocked_input, 3 needs_alfred, 1 paid_wait, 181 merged) and the jobadvance chains. "The FU queue is stopped" also sits in Needs Sarge since Sunday as permanent noise.
- **F8. Problems is 102 cards with no grouping.** 346 items: 99 failed, 77 queued, 61 merged, 52 held, 50 "verifying" (27 of them Codex), 5 building, 2 stalled. Each card is about 220 px tall with up to 8 line types.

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

- 10 verbs exist (`sidecar/workboard_command.py` `VERBS`): `ack_problem`, `fu_queue_pause`, `fu_queue_resume`, `reorder_queue`, `mark_grade`, `answer_needs_sarge`, `stop_job`, `requeue_findings`, `move_builder`, `approve_deploy`. Admin gate (`requireGroupAccess` + `isAdmin`), CSRF, a per-user rate limit, an idempotency key, a host runner re-validation, an armed probe for C2 and C3, a kill switch (`~/claude-jobs/.workboard-controls.off`) and an audit log (`~/claude-jobs/workboard-audit.log`) are already in place. This is the base to extend, not replace.
- **F12. `approve_deploy` is dormant.** The runner appends one line to `~/claude-jobs/workboard-approvals.log`; nothing in `~/claude-jobs/bin`, `~/.local/bin` or the launcher reads it. The header comment of `workboard_command.py` also says "Nothing from 'Never in the UI' is a verb: no merge, push, deploy execution". Sarge's new ask partly reverses that rule, so it needs his explicit confirmation (open question Q1).
- **F13. There is no overage approval record.** Profile 2 overage is a hard-coded constant in `~/.local/bin/ccprofile.py` (`P2_OVERAGE_OK_UNTIL = 2026-12-03 08:00 PT`, already expired) plus env flags in chain scripts. Profile 1 is "never approved" in code. A page approval therefore needs a host-side change first (WP-S2).
- **F14. pushdeploy has no approval concept.** It is autonomous: `pushdeploy.timer` every 10 min, live only when `~/.config/pushdeploy/ENABLED` exists, 30 min cadence, per-repo flags in `state.json`. "Approve push/deploy" has to be defined against that (section 6.1).
- Move builder and Requeue offer only SuperGrok, Cursor and OpenClaw (`BUILDER_OPTIONS`); no Codex, Claude or free-lane choice. Old model.

### 1.5 Code shape (for slicing)

- `src/views/Work.vue` is 1,800 lines: template, about 400 lines of free-tier view-model helpers (`buildFreePanel`, `cooldownText`, ...) and 600 lines of scoped SCSS. `services/workboard.js` 1,142, `workboardCommands.js` 487, `workUsage.js` 422.
- Components: `WorkHeader`, `WorkUsagePanel`, `FreeLanesPanel`, `WorkControlDialog` (331), plus shared `Section`, `StatusBanner`, `UsageBar`, `SeverityDot`, `Poller`.
- Existing mount tests assert the old DOM: `workView.spec.js` (28 mount calls), `workControls.spec.js` (18), `workSplit.spec.js` (6), `workUsagePanel.spec.js` (2), plus `appNavBadge`, `homeWorkTile`. They will need deliberate updates.
- Stack: Vue 2.7 Options API, `@nextcloud/vue` 8, webpack and vue-loader for production; vitest with a custom SFC plugin (`vitest.config.cjs`) and happy-dom for tests. `package.json` scripts: `test` (vitest run), `lint`, `check:refs`.

## 2. Goals and non-goals

Goals
1. A person who has never seen the pipeline can answer in 10 seconds: is everything fine, what is running and on what, what is waiting for me, what did it cost.
2. A power view with every status the new free-route and jobadvance pipeline has, without scrolling past 79 disabled lanes.
3. Approvals for push, deploy and overage that cannot exceed the hard limits even if the browser is compromised.
4. 30 s refresh with a manual button; small payloads.

Non-goals
- Changing how jobs are scheduled, ranked or gated. The page shows and requests; hosts decide.
- Removing any existing control or warning (KNOWN-TRAPS 17). Anything demoted stays reachable (Detail view) unless Sarge rules otherwise (Q6).
- Version bumps, gateway restarts, aircraft work. Not from this page, not in this round.

## 3. Information architecture

One route, `/apps/nc_tower/work`, with a view switch **Simple | Detail** stored per browser (`localStorage`) and in the URL (`?view=detail&tab=free`) so links and the Home tile can deep-link. Default is Simple.

### 3.1 Simple view (single column, about two screens on a laptop, one scroll on a phone)

1. **Status bar** (sticky). One verdict pill: *All good*, *Needs attention (n)*, *Blocked (n)*. Then "Updated 12 s ago", a Refresh button, the Simple/Detail switch. Replaces the run-on chip line.
2. **Needs you** (hidden when empty). Rows for: Needs Sarge questions, pushdeploy stops or flags, STOP files, overage waiting for approval, usage stops. Each row has one sentence of cause, the age, and the one action that clears it (Answer, Approve, Open detail).
3. **Running now.** One compact card per running job. Title (humanized), **model** and **lane** chips (account colour dot: Claude p1, Claude p2, Codex, Cursor, free lane name), a four-step ribbon *Build → Review → Merge test → Merged* with the current step lit, elapsed time, and "attempt 2 · same tier" or "step-up". Reviewer family shown when in review ("reviewing: Codex").
4. **Accounts** (six tiles, 3×2 on desktop, stacked on phone): Claude p1 (Team), Claude p2 (Pro), Codex, Cursor, SuperGrok, Free lanes. Each tile: state dot, plan label, running/limit (p1 1/1, p2 1/1, Codex 1/1, Cursor 2/5, free 6/…), the usage windows with bars and reset times (5 h, weekly), today and week cost, overage badge (*never* on p1, *off/approved until 5 PM* on p2).
5. **Next up.** The next five jobs across ftq and jobadvance with "why waiting" (queue position, a held reason, "waiting for Claude p1 5 h window, resets 11:40 AM"). A "+n more" link goes to Detail > Queue.
6. **Shipping.** One card: pushdeploy on/off, last run and result, commits waiting per repo (GCS 0, Tower 0), any flag. Buttons arrive in WP-S4.
7. **Today.** One line from the digest: merged, failed attempts, escalated, blocked.

### 3.2 Detail view (tabs; each tab is a set of `Section`s)

| Tab | Content |
|---|---|
| **Pipeline** | Dense table (not tall cards) of jobs: stage, title, builder to reviewer, model, attempt and ladder step, elapsed, verdict. Filters: account, stage, family, problems only, text search. **Problems grouped by cause** (usage stop, no commits, gate fail, stalled, timeout) with counts, oldest first, bulk Acknowledge for superseded items. Row expand shows attempts timeline, review verdicts, checklist (today's card content). |
| **Free route** | Tier ranking table: rank, lane, model, family, pass rate over last 10 jobs, status (active, idle, 12 h timeout until HH:MM, probe pending, probation, disabled). Disabled lanes collapsed under one row ("59 disabled"). Cascade timeline (last 20 handoffs: lane to lane, reason, wait or hand off, reset source log/probe). Reset strip per provider with countdowns. Test queue (untested models first). Local auto-merge feed. Catalog changes. OR quota and daily floors. |
| **Accounts** | Per account: windows, concurrency, cost today and week (basis labelled), tokens, jobs ok/failed, per-model breakdown, provider health (replaces `WorkUsagePanel`). |
| **Queue** | ftq queue by state; jobadvance queue and chains in flight; held items with reason; legacy FU queue in a collapsed "Legacy FU queue (stopped since Nov 29)" section that keeps today's controls. |
| **Ship** | pushdeploy: ENABLED, timer, per-repo commits ahead, last result, flags and STOP files, scrubbed log tail, last backup path, controls (WP-S4). |
| **Digest** | `suppressed.jsonl` feed grouped by level (ACT, OK, ...) with the 30 min digest line. |
| **Audit** | Approvals and command history (who, what, when, outcome) from the audit log. Admin only. |

Phone: Simple only by default; Detail tabs become a horizontal scroll list; tables become cards below 600 px.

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
| `accounts[]` | `claude.profiles`, `providers`, `ledger`, `pools`, items, ftq lanes | id, label, plan, concurrency `{used,max}`, `windows[]` `{label,pct,resets_at,source,stale}`, `overage` `{state: never/off/on, until}`, `cost` `{today_usd,week_usd,basis}`, `tokens`, `jobs` `{today,ok,failed}`, `state`. Cursor and Codex numbers stay `null` where no source exists. |
| `freetier.tiers[]` | `state/test-queue.json` | lane, rank, rate, passes, jobs (last 10), model, enabled |
| `freetier.cascade[]` | `state/cascade-decisions.jsonl` (last 20) | t, event, action, lane, job, kind, reset_s, source, reason |
| `freetier.timeouts[]` | `state/model-timeouts.json`, `probation.json` | lane, until, probe_pending, consec_fail, last_kind |
| `freetier.resets[]` | `state/reset-cache.json` | provider:model, kind, until, source |
| `freetier.queue` | `~/claw/freetier/queue.json` | counts by state, next 10 with reason; no job bodies |
| `freetier.lanes[].job` fix | ftq jobs | job mapping so busy counts match (F6) |
| `pipeline` | `claude-jobs/queue/queue.json`, `chains.json`, `reviews/` | counts by status and builder, in-flight chain entries (kind, builder, model, next), latest verdict per item with builder family and reviewer family, ladder step |
| `triage` | `triage/STOP-*`, `PUSHDEPLOY-*` (uncleared), `suppressed.jsonl` tail (30) | flags and digest rows, ids and one-line reasons only |
| `pushdeploy` | `state.json`, `pushdeploy.log` tail (scrubbed), ENABLED stat, `git rev-list --count origin/main..main` per repo (no fetch) | enabled, last_run, per-repo ahead, last result, flags, blocked_since |

The collector must never read `.env`, token files or `config.php`, and must pass every free-text field through the existing `scrub.py` / `mask_secrets`.

### 4.2 Sidecar and PHP endpoints

- Keep `GET /tower/workboard` as is (Home tile, nav badge, old tests).
- Add query views on the same sidecar route, whitelisted in PHP: `GET /tower/workboard?view=summary` (about 30 KB: header facts, accounts, running[], next[], attention[], pushdeploy summary, today line), `view=pipeline&stage=&limit=&cursor=`, `view=freeroute`, `view=queue`, `view=ship`, `view=digest`, `view=accounts`. Anything outside the whitelist returns 400.
- ETag from `generated_at`; `If-None-Match` returns 304 so the 30 s poll costs almost nothing when the collector has not run.
- Every new field gets a sanitizer entry in `sidecar/workboard.py` and a sanitizer test (F10).
- Approvals (section 6): extend `POST /tower/workboard/command` and `GET /tower/workboard/command/{id}`; add `GET /tower/workboard/preview?kind=...` (admin, read-only, no side effects); add `GET /tower/workboard/audit?limit=` (admin).

## 5. Visual direction

Match NC Tower, then raise the polish:

- **Chrome**: keep the Tower header and pill nav, `Section` cards (rounded `--border-radius-large`, 1 px `--color-border`), Nextcloud CSS variables only. Both light and dark themes must work with no hard-coded colours.
- **Hierarchy**: one verdict at the top; cards in a 12-column grid (Running 8 / Accounts 4 on wide screens); big numbers for the few facts that matter, small muted text for the rest.
- **Status language**: four semantic states (ok, warn, crit, idle) mapped to `--color-success`, `--color-warning`, `--color-error`, `--color-text-maxcontrast`; used the same way for dots, ribbons, bars and chips. Never colour alone: every state has a text or icon too.
- **Account identity**: a small fixed dot per account (p1, p2, Codex, Cursor, SuperGrok, free) reused on running cards, tiles, queue rows and tables.
- **Stage ribbon**: four segments with the current one lit, a stall or failure turning it amber or red.
- **Numbers**: tabular figures, one time format (PT, `9:16 AM`, relative "4 min ago", tooltip with full timestamp), one money format.
- **Density**: Simple is airy (24 px card padding, 16 px base); Detail is dense (tables, 8 px grid, 32 px rows).
- **Motion**: only a 150 ms fade on refresh values and the spinner; no animation that moves layout.
- **Icons**: `NcTowerIcon` set only. No emoji, no external fonts, no CDN (CSP).
- **Accessibility**: 44 px touch targets (existing rule), focus rings, `aria-live="polite"` on the "Updated" text, ribbon steps as an ordered list with text labels, tables with real `th scope`.
- **Empty and failure states** are designed: nothing running ("Idle. Next: ..."), no data from an older collector ("Not reported yet"), stale and error banners.

## 6. Approval actions (safety design)

### 6.1 What "approve push, deploy and overage" means here

pushdeploy is autonomous today (Sarge approved the scripted flow on Dec 3). So the page does not invent a second pipeline; it gives Sarge manual control over that flow:

| Action | Verb (new unless noted) | Effect on the host | Class |
|---|---|---|---|
| Pause or resume auto push/deploy | `pushdeploy_pause`, `pushdeploy_resume` | Host runner removes or recreates `~/.config/pushdeploy/ENABLED`. Pause is immediate and needs one confirm; resume needs the typed confirm. | C1 / C3 |
| Run now (per repo, push, deploy or both) | `pushdeploy_run_now` | Host runner runs `pushdeploy.py run --live --repo <gcs\|tower>` with fixed argv. **Every pushdeploy check still applies** (merge test, gitleaks, no divergence, disarmed, backup, smoke, rollback). | C3 |
| Approve a held batch (when a flag or STOP is waiting) | `approve_deploy` (existing, made real) | Writes `approvals/deploy-<repo>-<sha>.json` bound to the exact head SHA; pushdeploy reads it only for flags that are marked human-clearable. | C3 |
| Clear a pushdeploy flag or STOP file | `pushdeploy_clear_flag` | Renames the file to `.cleared-<ts>` (the convention already used). | C2 |
| Approve profile 2 overage until a time | `approve_overage_p2` | Writes `approvals/overage-p2.json` `{user, at, until, reason}`; `ccprofile.py` reads it instead of the hard-coded date (WP-S2). | C3 |
| Revoke overage | `revoke_overage_p2` | Deletes that file. Immediate, one confirm. | C1 |

**Does not exist as a verb, and the server rejects it even if the request is forged:** profile 1 overage in any form, gateway or container restart, anything touching real aircraft or arming, version bump, force push, merge, rebase, Opus launch, gate skip, reading a secret.

### 6.2 Layers (all must pass; the UI is only the first)

1. **UI**: buttons disabled with a plain reason when a known blocker applies. This is a convenience, never the control.
2. **PHP**: `requireGroupAccess()` plus `isAdmin` (the house gate; trap 74: no `#[NoCSRFRequired]` on any state-changing route), CSRF, per-user rate limit (exists), user id taken from the session, never the body. Optional: restrict approvals to an explicit user-id allowlist from app config (Q3).
3. **Sidecar**: strict allowlist validation (`VERBS` is the single source; the runner imports it), id and version regexes, free text capped at 500 chars and never a shell argument. `profile` is not an argument anywhere; `approve_overage_p2` is p2 by name. A hard-limit table in code (not config) lists the never-verbs; tests assert each is refused.
4. **Preview then confirm**: `GET preview` computes server-side what would happen (repo, commits ahead, apps to deploy, current armed state, open flight session, maintenance mode, flags, last gitleaks result) and returns a **preview hash** over those facts and the head SHA. The confirm POST must carry that hash. If anything changed, it is refused as `stale_preview` and the UI shows the new preview. A preview expires in 10 minutes.
5. **Typed confirmation**: the dialog requires typing a phrase generated by the server (for example `deploy gcs 5.0.134`, `overage p2 until 5:00 PM`). Button copy states the effect. No keyboard shortcut or default-focus on the confirm button.
6. **Host runner (authoritative)**: re-validates the allowlist, checks the kill switch, runs the armed probe (`assert-safe-to-rebuild.sh`; refuse if any aircraft or sim is armed or a flight session is open), re-checks the preview hash, then performs one fixed function. Fail closed: a missing probe result is a refusal with a visible reason (trap 16). It never runs a shell string.
7. **Idempotency and replay**: one UUID key per confirm click; the same key retried returns the original result; a lock is held across prune, lookup and insert (trap 68).
8. **Audit**: every request, refusal and execution appends one line to `~/claude-jobs/workboard-audit.log` (user, verb, args, preview hash, outcome, reason; free text masked). The Audit tab renders it. A wake notice goes to Alfred on every approval and every refusal of a C3 verb. Sarge is messaged only for failures, per the existing builder-job-finished routine.
9. **Kill switch**: `~/claude-jobs/.workboard-controls.off` disables every verb; the page shows a "Controls are off" banner.
10. **Overage specifics**: p2 only; `until` must be in the future and at most 12 h away; it cannot extend past the weekly 98% stop or the 5 h 98% stop (both stay in `ccprofile.py`); one active approval at a time; auto-expiry is enforced by the reader (`ccprofile.py`) comparing `until`, not by a cleanup job.
11. **Honest status**: the UI shows an outcome only from the runner's result (`done`, `refused: <reason>`, `unknown`), never optimistically (trap 15). A refused or unknown outcome stays on screen until dismissed.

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
- **WT-3 Do not hide to simplify (trap 17).** Removing or demoting a control or warning needs a ruling. The Simple view hides detail, but every existing control and every warning must stay reachable in Detail and be tested there.
- **WT-4 Existing contracts.** Keep `problem-count` emitted by `Work.vue` for `App.vue`, the board shape used by `workboardTile.js` and `homeWorkTile.spec.js`, and the `data-verb` attributes used by the control tests. Change a test only on purpose and say so in the progress file.
- **WT-5 Vue 2.7 only.** Options API, `this.$set` for new reactive keys, no `<script setup>`, no Vue 3 syntax. Scoped styles: use `::v-deep`, and remember the vitest plugin does not scope them.
- **WT-6 Poller hygiene.** Timers and listeners cleaned in `beforeDestroy`; guard `this._isDestroyed` after awaits; the manual refresh and the 30 s tick share one in-flight guard; no second poll for the same data (App.vue already polls problem count).
- **WT-7 Time.** One helper formats every time in PT (America/Los_Angeles); inputs are ISO with any offset, or epoch seconds from the freetier state files (floats). Never display raw ISO.
- **WT-8 No raw HTML.** Text interpolation only, no `v-html`, for every board string (job titles, reasons, log lines) (trap 15 family).
- **WT-9 Theme.** Nextcloud CSS variables only; test that no hex colour appears in the new SCSS except as a documented fallback; check dark mode with the harness.
- **WT-10 mask_secrets collisions.** Long opaque-looking ids and full SHAs can be masked by `mask_secrets`. Use 7-character short SHAs and keep ids under the existing pattern `^[a-z0-9][a-z0-9._-]{0,79}$`; add a test with a realistic id.
- **WT-11 Payload size.** Summary view at most 40 KB with today's 346 items; add a test that fails above 60 KB on the fixture.
- **WT-12 Fixture parity.** The page fixture is derived from a sanitized copy of the real board (no secrets, ids kept). One shared fixture file feeds the sidecar tests, the collector tests and the mount tests (trap 28).
- **WT-13 Free-lane honesty.** "Busy" counts come from running jobs, not lane status alone (F6). Disabled lanes are counted, not listed, in Simple.
- **WT-14 Safety UI only shows server truth** (trap 15) and every approval path is enumerated in a write-path table in the S slices' progress files (trap 29).

### 7.1 Slice list

| ID | Title | Kind | Depends | Size |
|---|---|---|---|---|
| WP-D1 | Collector: free-route block (tiers, cascade, timeouts, resets, ftq queue, lane job fix) | data (Python) | none | M |
| WP-D2 | Collector: pipeline and triage blocks (chains, reviews, STOP/PUSHDEPLOY, digest) | data (Python) | none | M |
| WP-D3 | Collector: `accounts[]` | data (Python) | D1 | M |
| WP-D4 | Collector: `pushdeploy` block | data (Python) | none | S |
| WP-D5 | Sidecar sanitizers and `?view=` slices, ETag, PHP whitelist, payload test | data (Python + PHP) | D1-D4 | M |
| WP-U0 | Work shell: split `Work.vue`, Simple/Detail switch, 30 s poll + refresh button + "updated" text, design tokens, `?ui=classic` fallback | UI | none (uses current `GET /tower/workboard` until D5) | L, split in two if over limit |
| WP-U1 | Simple: status bar, Needs you strip | UI | U0, D2 | M |
| WP-U2 | Simple: Running now cards with stage ribbon | UI | U0, D2 | M |
| WP-U3 | Simple: Accounts tiles; Detail: Accounts tab | UI | U0, D3 | M |
| WP-U4 | Simple: Next up; Detail: Queue tab (legacy FU collapsed, controls kept) | UI | U0, D1, D2 | M |
| WP-U5 | Detail: Free route tab | UI | U0, D1 | L |
| WP-U6 | Detail: Pipeline tab (dense table, problem grouping, expand) | UI | U0, D2, D5 | L |
| WP-U7 | Simple Shipping card; Detail: Ship (read-only) and Digest tabs | UI | U0, D2, D4 | M |
| WP-S1 | **SAFETY** Host: approval store, new verbs, preview and audit endpoints, hard-limit table | host Python + PHP | D5 | L |
| WP-S2 | **SAFETY** Host: `ccprofile.py` reads the overage approval file; p1 never; pushdeploy reads clearable flags | host Python | S1 | M |
| WP-S3 | **SAFETY** UI: approval dialog (preview, typed confirm, honest outcome) and Audit tab | UI | S1, U0 | L |
| WP-S4 | **SAFETY** UI: wire pushdeploy and overage controls into Needs you, Shipping, Accounts | UI | S2, S3, U1, U3, U7 | M |
| WP-U8 | Polish: responsive, dark mode, a11y pass, empty and error states, before/after screenshots, docs and CHANGELOG | UI | all U | M |

Suggested rounds: **Round 1** D1 D2 D4 and U0 in parallel (two Claude profiles plus Codex/free-lane reviews), then D3 D5. **Round 2** U1 to U4. **Round 3** U5 to U7. **Round 4** S1 to S4 (sequential, Alfred line-by-line review). **Round 5** U8 and the release decision. The new view ships behind `?ui=classic` for the old page until Sarge signs off.

### 7.2 Slice details

Each block lists scope, files, mount() or test requirement, and the traps to list in the progress file (WT = section 7 list, numbers = KNOWN-TRAPS).

**WP-D1 Free-route block.**
Scope: read the five ftq state files listed in 4.1, bounded and read-only; emit `freetier.tiers/cascade/timeouts/resets/queue`; fix the lane to job mapping after confirming the cause in code (F6) and say so in the progress file.
Files: `tools/workboard/freetier.py`, `collect.py` (wiring), tests under `tools/workboard/tests/`.
Tests: unittest with fixtures copied from the live files (secrets absent): tiers sorted by rank; epoch floats to ISO; missing file gives block absent, not zero; busy count equals running jobs.
Traps: WT-1 WT-2 WT-7 WT-10 WT-12, 16.

**WP-D2 Pipeline and triage blocks.**
Scope: summarise `queue/queue.json`, `chains.json`, newest verdict per item from `reviews/` with builder and reviewer family, `STOP-*.md` and `PUSHDEPLOY-*.md` without `.cleared-*`, `suppressed.jsonl` last 30 rows.
Files: new `tools/workboard/pipeline.py`, `collect.py`, tests.
Tests: unittest; STOP files with a `.cleared-` suffix are excluded; bounded reads (the 3 MB ftq queue and 1,119 triage files must not be fully parsed each run: stat-only listing plus targeted reads); a performance test that a collector pass stays under its current budget.
Traps: WT-1 WT-2 WT-10 WT-12, 16, 17.

**WP-D3 `accounts[]`.**
Scope: derive the six accounts from profiles, providers, ledger, pools and items; labelled cost basis; concurrency from lock counts against the rules (p1 one, p2 one, Codex one, Cursor five).
Files: new `tools/workboard/accounts.py`, `collect.py`, tests.
Tests: unittest; Cursor and Codex quota are `null` with `stale: true`, never 0; cost basis string is one of a fixed set.
Traps: WT-1 WT-2 WT-12, 15, 16.

**WP-D4 pushdeploy block.**
Scope: read `state.json`, tail the log (scrubbed through `scrub.py`), stat ENABLED, per-repo `git rev-list --count origin/main..main` without fetching, and a git lock timeout.
Files: new `tools/workboard/pushdeploy_state.py`, `collect.py`, tests.
Tests: unittest with a temp git repo; a missing state file gives `enabled: false, last_run: null`; nothing read from `.env` or config; token-looking strings in the log are masked.
Traps: WT-1 WT-2 WT-10, 16.

**WP-D5 Sidecar slices and PHP whitelist.**
Scope: sanitizers for every D1-D4 field; `?view=` slicing; ETag and 304; PHP query whitelist and pass-through of `If-None-Match`; payload size test.
Files: `sidecar/workboard.py`, `sidecar/app.py`, `lib/Controller/TowerController.php`, `appinfo/routes.php` (only if a route changes), `sidecar/test_workboard.py`, `tests/unit` PHP test.
Tests: sanitizer drops unknown keys and keeps known ones for every new block; 400 on an unknown view; 304 round trip; summary under 60 KB on the fixture; the old `GET /tower/workboard` response is byte-compatible for existing tests.
Traps: WT-1 WT-10 WT-11 WT-12, 70, 74.

**WP-U0 Shell.**
Scope: extract the view-model helpers out of `Work.vue` into `services/workFree.js`; add `WorkShell.vue` (status bar slot, view switch, tab router via `?view=&tab=`), `WorkRefresh` behaviour (30 s tick with jitter, manual refresh, "updated" ticker, stale colours), SCSS tokens partial `src/styles/work-tokens.scss`, `?ui=classic` renders the current page unchanged. Switch to `view=summary` once D5 lands; until then it reads the whole board.
Files: `src/views/Work.vue` (shrinks), new `src/components/work/WorkShell.vue`, `src/services/workFree.js`, `src/styles/work-tokens.scss`, `Poller` use, tests.
mount() tests: mount `Work` with a mocked `fetchBoard`; assert Simple is default; switch persists in `localStorage` and URL; fake timers: one poll per 30 s, none while hidden, none after destroy; the refresh button triggers one load and is disabled while loading; "Updated 12 s ago" and the amber and red thresholds; `?ui=classic` mounts the old page (existing `workView.spec.js` stays green against it); `problem-count` still emitted.
Traps: WT-3 WT-4 WT-5 WT-6 WT-9, 17.

**WP-U1 Status bar and Needs you.**
Scope: verdict pill from attention items, Needs you rows (Needs Sarge answers reuse the current Answer dialog; pushdeploy and STOP rows are read-only until S4), each with cause, age and the single clearing action or "Open detail".
mount() tests: empty board shows "All good" and no Needs you section; a Needs Sarge ask, a STOP and a pushdeploy flag each render; Answer still posts `answer_needs_sarge` with the right args; verdict severity ordering; phone width.
Traps: WT-2 WT-3 WT-4 WT-8, 15, 17.

**WP-U2 Running now.**
Scope: running card with title, model chip, lane or account chip, four-step ribbon, elapsed, attempt and ladder text, reviewer family. Stalled items show amber and "no output for N min".
mount() tests: a build, a review, a merge test and a stalled item each light the right step; free-lane, p1, p2, Codex and Cursor fixtures show the right chip; nothing running shows the empty state with the next job; long titles truncate with a tooltip.
Traps: WT-2 WT-7 WT-8 WT-13, 15.

**WP-U3 Accounts (Simple tiles, Detail tab).**
Scope: six tiles, windows with `UsageBar`, concurrency, cost with the basis label, overage badge (p1 "never", no button), provider health moved into the Detail tab with plain-language states and no raw ISO times.
mount() tests: p1 never shows an overage action; Cursor null renders "not reported" not "0"; Composer `9/5` renders as "over trial limit by 4" or as the collector sends it, and a test pins the chosen wording; `WorkUsagePanel.spec` equivalents migrated.
Traps: WT-2 WT-7 WT-9 WT-12, 15, 16.

**WP-U4 Next up and Queue tab.**
Scope: merged next-five list with reasons; Queue tab shows ftq counts, jobadvance queue, held reasons; the legacy FU queue becomes a collapsed section that keeps Start runner, Pause, Save order and drag-reorder exactly as today (Q6).
mount() tests: legacy section collapsed by default and its three controls still dispatch the same verbs; drag/Up/Down reorder still works; "why waiting" text for usage stop, held and queue position; "+n more" opens the Queue tab.
Traps: WT-3 WT-4 WT-8, 17.

**WP-U5 Free route tab.**
Scope: tier ranking table with disabled lanes collapsed ("59 disabled", expandable); status chips including `timeout until 8:50 PM`, `probe pending`; cascade timeline; reset countdowns (a 1 s ticker local to the tab, cleaned on destroy); test queue; auto-merge feed; catalog and OR quota.
mount() tests: 79-lane fixture renders under 200 DOM rows with the collapsed group; tiers sorted by rank; a timeout lane shows its end time in PT; cascade rows show hand-off versus wait; countdown ticks with fake timers and stops on destroy; absent `tiers` hides the table and shows "Not reported yet".
Traps: WT-2 WT-6 WT-7 WT-13, 15.

**WP-U6 Pipeline tab.**
Scope: dense table with filters (account, stage, family, problems only, search), problem groups by cause with counts and bulk Acknowledge for superseded items, expand row with timeline, review verdicts and checklist (reuse today's markup), existing per-row actions kept (Stop, Mark grade, Requeue, Move builder).
mount() tests: 346-item fixture groups problems by cause; filters combine; expand shows attempts and checklist; each existing action still opens its dialog and posts the same verb; bulk Acknowledge posts one `ack_problem` per id with distinct idempotency keys; virtual or paged rendering keeps DOM under a stated bound.
Traps: WT-2 WT-3 WT-4 WT-8 WT-11, 17.

**WP-U7 Shipping card, Ship and Digest tabs (read-only).**
Scope: pushdeploy summary card, Ship tab (ENABLED, timer, ahead counts, last result, flags, log tail), Digest feed grouped by level.
mount() tests: disabled shows "Auto push/deploy is off" with the reason; ahead counts and a flag render; log lines render as text (no HTML); empty digest state.
Traps: WT-2 WT-7 WT-8 WT-10, 16.

**WP-S1 (SAFETY) Host approvals.**
Scope: approval store under `~/claude-jobs/approvals/`; verbs `pushdeploy_pause`, `pushdeploy_resume`, `pushdeploy_run_now`, `pushdeploy_clear_flag`, `approve_overage_p2`, `revoke_overage_p2`, and a real `approve_deploy`; preview endpoint with hash; audit read endpoint; hard-limit table and its tests; runner handlers using list-form subprocess only.
Files: `sidecar/workboard_command.py`, `sidecar/app.py`, `tools/workboard/runner.py`, `lib/Controller/TowerController.php`, `appinfo/routes.php`, tests.
Tests (fail-first): every never-verb and every forged argument (`profile: p1`, extra args, unknown verb, over-long text, path characters) is refused at PHP, at sidecar and at the runner; stale preview hash refused; replay with the same key returns the original; armed or open flight session refuses with a visible reason; kill switch refuses; a missing armed result refuses (fail closed); the audit line is written for success, refusal and unknown; free text never reaches argv.
Traps: 1, 2, 16, 28, 29, 46, 68, 74, WT-1 WT-14. Reviewer checks every write path in the table.

**WP-S2 (SAFETY) Host guard integration.**
Scope: `ccprofile.py` reads `approvals/overage-p2.json` (valid only when `until` is in the future, at most 12 h, written by the runner, p2 only) in place of `P2_OVERAGE_OK_UNTIL`; p1 ignores the file; the 5 h 98% and weekly 98% stops remain; `pushdeploy.py` consumes `deploy-<repo>-<sha>.json` only for flags marked human-clearable. Changes to `ccprofile.py` and `pushdeploy.py` live outside the nc-tower repo and are made on a branch with the existing backups convention; Alfred reviews line by line.
Tests: unit tests on both scripts: expired file ignored, p1 with a file still blocked, a file for another SHA ignored, malformed JSON fails closed.
Traps: 2, 16, 25, 68, WT-14.

**WP-S3 (SAFETY) Approval dialog and Audit tab.**
Scope: `ApprovalDialog` (fetch preview, show the facts and blockers, show the server phrase, require typing it, disable confirm until it matches, send the preview hash and a fresh key, poll the command to its true outcome), `AuditTable` (admin).
mount() tests: confirm disabled until the exact phrase is typed; a changed preview shows `stale_preview` and re-renders; refused and unknown outcomes stay visible and never show success styling; double click sends one request; non-admin 403 shows "Admin only" and no buttons render; Escape cancels without a request; focus does not start on Confirm.
Traps: 14, 15, 16, WT-4 WT-8 WT-14.

**WP-S4 (SAFETY) Wire controls.**
Scope: Pause or Resume and Run now on the Shipping card and Ship tab; Clear flag on flag rows; Approve and Revoke overage on the p2 tile only; p1 tile shows "Overage: never" with no control; Needs you rows get the same actions.
mount() tests: p1 tile has no overage control in any state (including a forged board saying `overage: true`); each action opens `ApprovalDialog` with the right verb and args; the kill-switch banner disables all; the actions are absent for non-admins; the board is never mutated optimistically.
Traps: 15, 16, 17, WT-14.

**WP-U8 Polish and release prep.**
Scope: responsive pass at 360, 600, 1024 and 1440 px; dark mode; keyboard and screen-reader pass; empty, stale and error states; before and after screenshots with the harness; `CHANGELOG.md` entry and `docs/` note. **No version bump** (Sarge approves the release number).
mount() tests: width matrix; `aria-live` text; every section has an empty state; snapshot of key class names only (no brittle full snapshots).
Traps: WT-3 WT-5 WT-9.

## 8. Test and verification plan

- Per slice: targeted vitest or unittest during work, full suite once before "done" (`fasttest --full` on the worktree), gitleaks, cross-family review, merge test.
- Round gates: after Round 2 and Round 3, render the real page through the harness against a fresh copy of the live board and attach screenshots to the progress file. Compare to `assets/01-04` for the before and after.
- Safety slices: Alfred's own line-by-line review plus a Codex or Composer gate; a dry-run on the host with `--dry-run` and the preview endpoint before any live action; the first live approval is performed by Sarge, with Alfred watching the audit log.
- Rollout: old page stays at `?ui=classic` for one release. Deploy only through the existing pushdeploy flow when Sarge approves the release version.

## 9. Screenshot harness (read-only, reproducible)

`assets/harness/` holds the five small files used for the screenshots. They build `Work.vue` with the repo's own vite and SFC plugin into a single JS file, stub `@nextcloud/axios` with a local board JSON, and render with headless Chrome. Nothing in the repo or on the live site was touched; the build ran in `/tmp/wp-shot` on the vdroners host.

```
cd /tmp/wp-shot            # node_modules symlinked to the live checkout, src copied
node_modules/.bin/vite build -c vite.config.cjs
google-chrome --headless=new --no-sandbox --allow-file-access-from-files \
  --virtual-time-budget=8000 --window-size=1440,2600 --screenshot=desk.png file:///tmp/wp-shot/index.html
```

Limits: no Nextcloud theme or dark mode; fonts differ from production; the board was the live 09:23 PT snapshot. WP-U0 should turn this into a committed dev-only script (`scripts/work-shot.sh`, not shipped in the app bundle).

## 10. Open questions only Sarge can answer

1. **Does "approve push and deploy" mean run-now and pause/resume on the existing autonomous flow (recommended), or a manual gate that holds the 10 min timer until you approve each batch?** The first also needs you to lift the old board rule "no deploy execution from the UI". Either way every pushdeploy check, the disarmed check and the backup and rollback stay in force.
2. **Overage: p2 only, time-boxed to at most 12 h with a typed confirm, and OK to change `ccprofile.py` (the launch guard) to read an approval file instead of the expired date constant?** That file is safety-adjacent, so it gets the line-by-line review.
3. **Who may approve: any Nextcloud admin (today's gate) or only your account(s)?** Recommended: an explicit allowlist of user ids.
4. **What should "cost" mean for subscription accounts (Claude Team and Pro, Codex, Cursor)?** Today's ledger is "partial" with basis "unknown". Options: API-equivalent estimate, real overage dollars only, or tokens and jobs only. Also: Codex and Cursor have no usage-percent source; is "jobs and tokens only" acceptable, or do you want to enter them by hand?
5. **Who are the "end users" besides you?** Should non-admins see the Simple view only, with no approvals and no cost?
6. **OK to demote the retired FU queue (stopped since Nov 29) into a collapsed Detail section, keeping its controls?** And OK to auto-collapse Problems older than 24 h or marked superseded, with a counter, instead of listing all 102?
7. **Release:** the new view ships behind `?ui=classic` for one release, then the version bump (1.20.0) is yours. Agree?
