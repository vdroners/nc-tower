# wp-u2 progress: Running now

Branch `feat/wp-u2` merged with main `b2acae3` (fix r1; was forked from `46217ae`). Builder: cc (sonnet). Push: no.

- [x] Running card: title (truncated at 60 chars, full text in `title` tooltip), model chip, lane/account chip, four-step ribbon, elapsed, attempt text, reviewer family
- [x] Stalled items amber with "no output for N min" (stage `stalled`, or silent >= 15 min); keeps the step it stalled in; no invented minutes when `last_activity_s` is absent
- [x] Empty state "Idle. Next: <first queued job>" / "Idle. Nothing queued."
- [x] Chips: free lane, Claude p1, Claude p2, Codex, Cursor (also SuperGrok, other)
- [x] Wired into `Work.vue`, honouring the existing builder and problems-only filters (existing workView tests caught this)
- [x] mount() tests: `src/__tests__/workRunning.spec.js` (12 tests: build, review, merge test, stalled, chips, attempts, empty state, long title, no HTML, absent fields)

Files: `src/services/workRunning.js`, `src/components/work/RunningNow.vue`, `src/views/Work.vue`, `src/__tests__/workRunning.spec.js`.

## Notes / not fixed
- Ladder text ("step-up" / "same tier") shows only if the collector sends `ladder_step`. The sidecar sanitizer does not pass that key yet (D2/D1 territory, out of this slice), so today the card shows "attempt N · after <reason of previous attempt>". Needs Alfred: confirm D2 adds `ladder_step`.
- U0 (WorkShell, Simple view) is not on main, so the card sits under the usage panel in the current `Work.vue`; the shell slice can move it.
- No Python changed; sidecar suite not re-run.

## Proof
`fasttest` refused the worktree ("not an nc-gcs checkout") and the worktree `node_modules` is empty. I ran vitest from a `mktemp -d` scratch copy of src/ with `node_modules` symlinked to the live tree (read-only) and `cacheDir` redirected, so nothing was written into the live node_modules:
`Test Files 16 passed (16), Tests 248 passed (248)` (first run before the filter fix: 3 failed, caught workView filter tests; fixed).
`fasttest --full` could not run for the same reason.

Known traps: 15/WT-8 text interpolation only, tested with an `<img>` title. WT-2/16 every optional field may be absent, tested with a bare item. WT-7 no raw ISO shown; elapsed only. WT-13 no lane-status busy counts here. 19/20 tests mount the component; no source greps. Other listed traps (paperwork/seat/lock) do not touch this UI-only slice.
