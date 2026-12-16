# nc-tower-tfs-19 progress
STARTED 2026-12-15T16:50:00-08:00  CAP 80
- [x] TFS-19 — done — fix r1 — NeedsSargeList, LandedList, AlertsList mounted on the Pipeline tab (DispatchBoard), screenshot produced

## What changed
- NeedsSargeList.vue, LandedList.vue, AlertsList.vue: Vue 2.7 Options API, read-only, text nodes only (no v-html, no buttons, no script setup).
- DispatchBoard.vue (Pipeline tab) now renders the three lists above the seven columns. needs_sarge not an array -> null -> "no reading" (never "Nothing is waiting on you."). Landed list is null when the dispatch snapshot has no reading.
- NeedsSargeList and AlertsList show an age (`5m old`, `stale — 2h old` past 10 minutes) when askedAt / since parses; otherwise only the raw text shows.
- dispatchLists.spec.js: 9 tests (6 component, 3 mounting DispatchBoard: lists + ages + stale marker, null pass-through, real empty list).

## Tests
- `npx --no-install vitest run src/__tests__/dispatchLists.spec.js src/__tests__/dispatchBoard.spec.js`: 2 files, 15 tests passed.
- `npx --no-install vitest run` (full): 45 files, 498 tests passed.
- `cd tools/workboard && python3 -m pytest -q`: 916 passed, 1 failed (tests/test_progress.py::TestFixesRound2::test_progress_file_branch, relative docs/plans path; unrelated, passes from repo root).

## Screenshot
- `docs/plans/assets/nc-tower-tfs-19/01-pipeline-dispatch-lists.png`: real DispatchBoard mounted in vitest (happy-dom), HTML + styles dumped, rendered with headless Chrome. Shows Needs you (5m old), Landed, Alerts (stale — 2h old) above the columns.

## Done-when checks
- Distinct empty sentences: tested by mount. Null vs empty never mix: tested.
- No Grant or Land button: tested by mount.
- Alert is a text node: tested by mount.
- Screenshot named above.
