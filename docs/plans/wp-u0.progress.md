# wp-u0 progress (WP-U0 Shell)

Status: **complete** (code commit a53a8c1)

- [x] Helpers extracted from Work.vue into services/workFree.js (buildFreePanel and its helpers moved verbatim; view-state and updatedInfo helpers added) - a53a8c1
- [x] WorkShell.vue: status slot, Simple/Detail switch, ?view=&tab= router mirrored in localStorage (nc-tower-work-view-v1), tabs prop (empty until a slice adds one), 1 s "Updated N s ago" ticker, amber >90 s, red >180 s, Refresh button disabled while loading - a53a8c1
- [x] Work.vue poll: task `work-summary` at 30 s +/- 2 s jitter, single in-flight, hidden-tab pause, stopped on destroy. Still reads the whole board (view=summary waits for D5) - a53a8c1
- [x] src/styles/work-tokens.scss (theme variables only, no hex) - a53a8c1
- [x] No ?ui=classic: nothing reads a `ui` query; tested - a53a8c1
- [x] Tests: src/__tests__/workShell.spec.js (mount Work with mocked fetchBoard)

## Changes outside the listed files (say so)
- src/services/poll.js: optional `{ jitterMs, single }` per task; default behaviour unchanged for App.vue and other callers.
- vitest.config.cjs: SFC style compile passes `loadPaths` so `@use` of the tokens partial resolves in tests.
- src/__tests__/workView.spec.js line 218: updated the poll contract (task `board`/15 s -> `work-summary`/30 s). WT-4: intentional contract change; `problem-count` is unchanged and still tested.

## Not done / needs Alfred
- `fasttest` refuses this repo ("not an nc-gcs checkout"), so neither `fasttest` nor `--full` nor `cmp.sh` counts exist. Ran vitest directly instead (symlinked the shared node_modules into the worktree, gitignored, read-only use; vite cache redirected to a temp dir): **16 files, 246 tests passed**. No ESLint config exists in the repo, so no lint run. No browser or dark-mode harness check (not allowed); WT-9 covered by a no-hex test only.
- Tab list is empty by design; the Free route tab arrives with its slice.

Known traps: 19/20 (all UI tests mount Work and click the real buttons; Simple/Detail and Refresh are always rendered, no seat gating); WT-3 (no existing control removed, all old sections still render under the shell; no FU UI touched, so no r2 ruling cited); WT-4 (problem-count kept, one test updated, see above); WT-5 (Vue 2.7 Options API, no script setup); WT-6 (poller, 1 s ticker and popstate listener all cleaned in beforeDestroy; load guards _isDestroyed; no second poll, App still skips polling on the Work page); WT-9 (theme variables only, test); 25 (no npm install; only a symlink to shared node_modules); 30 (counts above; fasttest unavailable); 33 (mktemp only, nothing deleted). Other listed traps (1, 12, 27-29, 31-32, 34-40, 45, 47-49, 55-56, 58, 60, 63, 66, 71) do not touch this UI-only slice.

## Fix round 1
Merged main (5a725ea) as 379c819; see wp-u0-fix-r1.progress.md. Full vitest 19 files / 268 passed.
