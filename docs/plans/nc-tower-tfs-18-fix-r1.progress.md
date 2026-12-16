# nc-tower-tfs-18 fix round 1 — progress

STATUS: DONE

- [x] F3 stale age: `SliceDetail.vue` takes `readAt` (board.dispatch.read_at) and `nowMs` props. It shows "snapshot <age>", or "snapshot stale — <age>" after 10 min (reuses `parseReadAt`, `formatAge` and `STALE_AFTER_MS` from `dispatchBoard.js`). No `readAt` gives "no reading". A mount() test covers fresh, stale and no reading.
- [x] F1 screenshot: `docs/plans/assets/nc-tower-tfs-18/01-slice-detail-stale-land-checklist.png`, rendered with the Work harness approach (vite iife build + headless Chrome). It shows a stale snapshot, round 2 current, "Round 1 failed", the chain lists and the land checklist missing a grant.
- [x] F2 this file replaces the stale PARTIAL claim in `nc-tower-tfs-18.progress.md`. vitest resolves in this worktree (node_modules present).
- [x] N1: a round failure is now shown once ("Round 1 failed"). Steps are tagged failed only on their own `failed` flag or status. The test asserts no step has `data-failed=true` from the round alone.
- [x] N2: `steps: []` shows "no steps".
- [x] N3: a non-empty missing value that parses to no names shows "no reading". An empty array still shows "none".
- N5: the panel is intentionally not mounted from DispatchBoard or WorkShell. The plan lists only the three files, so wiring is a later slice.

## Changed files
src/components/work/SliceDetail.vue, src/services/dispatchDetail.js, src/__tests__/sliceDetail.spec.js, docs/plans/assets/nc-tower-tfs-18/01-slice-detail-stale-land-checklist.png. No version bump, no package.json or .github change.

## Evidence
- `TMPDIR=/media/4TB/tmp npx --no-install vitest run src/__tests__/sliceDetail.spec.js`: 6/6 passed.
- `npx --no-install vitest run` (full): 44 files, 489/489 passed.
- `cd tools/workboard && python3 -m pytest -q`: 916 passed, 1 failed (`test_progress.py::TestFixesRound2::test_progress_file_branch`, a pre-existing relative-path failure, untouched by this slice).
- `git merge-base --is-ancestor main HEAD`: exit 0.
- gitleaks: see the commit report (run after commit; no leaks).
- No Tower `fasttest --full` was run. The vitest runs above are the Tower-worktree equivalent.
