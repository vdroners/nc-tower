# wp-u1 progress

Branch `feat/wp-u1` from main 46217ae. Builder: cc (sonnet).

- [x] Verdict pill (`WorkStatusBar.vue`), severity: any crit -> Blocked (n), else Needs attention (n), else All good.
- [x] Needs you rows (`NeedsYou.vue`, `services/workNeeds.js`): Needs Sarge asks (Answer reuses the existing dialog, `answer_needs_sarge`), alerts, STOP and pushdeploy flags (read-only, "Open detail"). `fu-queue-stopped` is dropped.
- [x] Free route strip (`FreeRouteStrip.vue`): active / testing / timeout, 1 s reset countdown from `until` (PT clock in the tooltip), top-ranked model. A native button; click or Enter calls `goTo('detail','free')` (sets `?view=detail&tab=free`, emits `navigate`). Omitted when `freetier.summary` is absent.
- [x] mount() tests: `src/__tests__/workNeedsYou.spec.js` (11).
- [ ] Folded item 1 (Needs Sarge nav count while on Work): NOT DONE, see below.
- [ ] Folded item 2 (complete Ops CRIT count): NOT DONE, see below.

## Found, not fixed — needs Alfred
Folded items 1 and 2 describe `App.vue` code that is not on main 46217ae. The Ops CRIT badge, Needs Sarge nav item and tab groups exist only on the unmerged `feat/alf28-tunav` (commits 65bc528..b18f49d; App.vue +232, alf28Nav.spec.js). This base `App.vue` has only the Work problem badge, so there is no Ops count to complete and no Needs Sarge item to fill. Doing it here means either stacking this branch on `feat/alf28-tunav` (it carries unresolved kimi gate FIX NEEDED items) or rebuilding that nav in this slice. Needs a ruling; not decided by the builder. Trap 27 acknowledged: these remain open acceptance items.

## Assumptions
- No WP-U0 shell on main (no `WorkShell.vue`, no `?view=` reader). The strip sets the URL and emits `navigate`; U0 must read it.
- Board shape for STOP / pushdeploy rows is not fixed in the plan (WP-D2 pending). Read from `triage.flags[]` and `pushdeploy.flags[]` as `{id, kind?, reason, since?}`; kind falls back to the `STOP-` / `PUSHDEPLOY-` id prefix.
- `fasttest` refuses this repo ("not an nc-gcs checkout"); ran `npx vitest run` through a `node_modules` symlink to the live tree (untracked, gitignored, nothing installed).
- Small edits: `parseTime` exported and `sinceRaw` added to alert rows in `services/workboard.js`.

## Known traps
15/WT-8 no v-html, text interpolation only. 17/WT-3 existing Needs Sarge section and its Answer button stay. 19/20 mount() tests, role-free admin app. WT-2 strip and rows absent-safe. WT-4 `problem-count` untouched. WT-6 strip ticker cleared in beforeDestroy and tested. WT-7 times from `until` via PT `formatReset`. 27 see above.

## Proof
`npx vitest run` (whole repo): 16 files, 247 tests passed. `fasttest --full` and `cmp.sh` not runnable here (not an nc-gcs checkout).
