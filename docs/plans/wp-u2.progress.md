# wp-u2 progress: Running now

Branch `feat/wp-u2` merged with main `88dc835` (fix r1; was forked from `46217ae`). Builder: cc (sonnet). Push: no.

- [x] Running card: title (truncated at 60 chars, full text in `title` tooltip), model chip, lane/account chip, four-step ribbon, elapsed, attempt text, reviewer family
- [x] Stalled items amber with "no output for N min" (stage `stalled`, or silent >= 15 min); keeps the step it stalled in; no invented minutes when `last_activity_s` is absent
- [x] Empty state "Idle. Next: <first queued job>" / "Idle. Nothing queued."
- [x] Chips: free lane, Claude p1, Claude p2, Codex, Cursor (also SuperGrok, other)
- [x] Wired into `Work.vue`, honouring the existing builder and problems-only filters (existing workView tests caught this)
- [x] mount() tests: `src/__tests__/workRunning.spec.js` (12 tests: build, review, merge test, stalled, chips, attempts, empty state, long title, no HTML, absent fields)

Files: `src/services/workRunning.js`, `src/components/work/RunningNow.vue`, `src/views/Work.vue`, `src/__tests__/workRunning.spec.js`.

## Notes / not fixed
- Ladder text ("step-up" / "same tier") shows only if the collector sends `ladder_step`. The sidecar sanitizer does not pass that key yet (D2/D1 territory, out of this slice), so today the card shows "attempt N · after <reason of previous attempt>". Needs Alfred: confirm D2 adds `ladder_step`.
- After fix r1 merge with main, WP-U1 `WorkShell` is on main; `RunningNow` sits under the usage panel inside the shell (U8 may relocate cards later).
- No Python changed; sidecar suite not re-run.

## Proof (Tower worktree, `TMPDIR=/media/4TB/tmp`, no `npm install`)
Scratch copy of the worktree (`rsync` excluding `node_modules`, symlink to `/media/4TB/nc-tower/node_modules`, vitest cache under scratch):
- `fasttest` / `fasttest --full`: `fasttest: /media/4TB/nc-tower-wt/wp-u2 is not an nc-gcs checkout` (known harness limit; harness not changed).
- Focused `npx --no-install vitest run src/__tests__/workRunning.spec.js src/__tests__/workView.spec.js`: **Test Files 2 passed (2), Tests 32 passed (32)** (re-run fix r1, 2026-12-03).
- Broader `npx --no-install vitest run`: **Test Files 22 passed (22), Tests 305 passed (305)** (same run).
- `cmp.sh`: not on PATH; keyed to nc-gcs `fasttest --full` baseline and not meaningful on Tower vitest output (same substitute as peer WP slices).
- Progress copies:
```
$ cmp docs/plans/wp-u2-fix-r1.progress.md ~/claude-jobs/wp-u2-fix-r1.progress.md
$ cmp docs/plans/wp-u2.progress.md ~/claude-jobs/wp-u2.progress.md
```
(both print nothing — identical)
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: **4 commits scanned, no leaks found**.

Known traps: 15/WT-8 text interpolation only, tested with an `<img>` title. WT-2/16 every optional field may be absent, tested with a bare item. WT-7 no raw ISO shown; elapsed only. WT-13 no lane-status busy counts here. 19/20 tests mount the component; no source greps. 25 (no npm install, symlink only). 30 (counts and `cmp` above). Other listed traps (paperwork/seat/lock) do not touch this UI-only slice.
