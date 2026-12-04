# ALF-62 wp-u2 fix round 1 (feat/wp-u2)

Scope: blockers and majors from `rev-wp-u2.r1.md` (merge up, trap 30 proof, progress hygiene).

## Done
- [x] **Blocker — merge up:** Merged local `main` into `feat/wp-u2` twice as `main` advanced during fix r1 (`b2acae3` with WP-U1, then `88dc835` with WP-D3); no rebase, no force-push, no `git reset --hard`. `git merge-base --is-ancestor main HEAD` → exit 0.
- [x] **Conflict:** One file on the first merge only, `src/views/Work.vue` (UI only; no safety, gateway, or seat logic). Resolution: kept WP-U1 `WorkShell`, `WorkStatusBar`, `NeedsYou`, `FreeRouteStrip`, `WorkUsagePanel`, and `needsYou` / `verdict`; kept WP-U2 `RunningNow` under the usage panel and `runningBoard` filter logic. Second merge was clean.
- [x] **Major — trap 30:** Tower-worktree vitest proof pasted below; `fasttest` / `fasttest --full` refusal documented; progress `cmp` output pasted. Canonical `docs/plans/wp-u2.progress.md` / `~/claude-jobs/wp-u2.progress.md` synced to the same proof (re-gate major).
- [x] **Major — hygiene:** Branch now based on current `main` (`88dc835`), not `46217ae`.

WP-U2 slice unchanged in behaviour: `RunningNow`, `workRunning.js`, 12 mount tests, builder / problems-only filters on `runningBoard`.

## Proof (Tower worktree, `TMPDIR=/media/4TB/tmp`, no `npm install`)
Scratch copy of the worktree (`rsync` excluding `node_modules`, symlink to `/media/4TB/nc-tower/node_modules`, vitest cache under scratch):
- `fasttest` / `fasttest --full`: `fasttest: /media/4TB/nc-tower-wt/wp-u2 is not an nc-gcs checkout` (known harness limit; harness not changed).
- Focused `npx --no-install vitest run src/__tests__/workRunning.spec.js src/__tests__/workView.spec.js`: **Test Files 2 passed (2), Tests 32 passed (32)** (re-run 2026-12-03).
- Broader `npx --no-install vitest run`: **Test Files 22 passed (22), Tests 305 passed (305)** (same run).
- `cmp.sh`: not on PATH; keyed to nc-gcs `fasttest --full` baseline and not meaningful on Tower vitest output; Tower counts above are the substitute (same as peer WP slices).
- Progress copies (after final edit):
```
$ cmp docs/plans/wp-u2-fix-r1.progress.md ~/claude-jobs/wp-u2-fix-r1.progress.md
$ cmp docs/plans/wp-u2.progress.md ~/claude-jobs/wp-u2.progress.md
```
(both print nothing — identical)
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: **4 commits scanned, no leaks found** (`37a94cc` slice + three fix-r1 doc commits on branch).

## Known traps
19/20 (mount tests on `RunningNow` and full `Work.vue` via `workView`); 25 (no npm install, shared `node_modules` via symlink only); 27 (merge + proof items done); 30 (counts and `cmp` above); 32 (WP-U1 shell + WP-U2 cards exercised together after merge). Other listed traps do not touch this UI-only slice.

## Notes / not fixed (unchanged from WP-U2 brief)
- `ladder_step` / same-tier copy deferred to D2 until collector sends the field.
- `fasttest --full` / meaningful `cmp.sh` on Tower checkouts remains unavailable (harness limit).