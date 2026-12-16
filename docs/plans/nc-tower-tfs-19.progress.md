# nc-tower-tfs-19 progress
STARTED 2026-12-15T16:50:00-08:00  CAP 80
- [x] TFS-19 — done — fix r2 — NeedsSargeList, LandedList, AlertsList on the Pipeline tab (DispatchBoard), fed from TFS-14 board.dispatch.needs_sarge / landed / alerts; screenshot replaced (see nc-tower-tfs-19-fix-r2.progress.md)

## What changed
- NeedsSargeList.vue, LandedList.vue, AlertsList.vue use the Vue 2.7 Options API. They are read-only and render text nodes only: no v-html, no buttons, no script setup.
- DispatchBoard.vue (Pipeline tab) renders the three lists above the seven columns. The data comes from `board.dispatch.needs_sarge` / `.landed` / `.alerts` (TFS-14 `{read, items}`), and each list follows its own `read` flag. `read: false`, `items: null`, or a missing list gives "no reading". `read: true` with `items: []` gives that list's empty sentence. The top-level `needs_sarge` array is not used.
- Rendered fields: needs `slice` / `detail` / `branch` / `since`; landed `slice` / `outcome` / `branch` / `commit` / `ts` / `note`; alerts `text` / `slice` / `ts`.
- Age (`5m old`, or `stale — 2h old` past 10 minutes) for `since` / `ts` when the value parses, through `rowAge()` in services/dispatchBoard.js. An unparseable time shows only the raw text.
- dispatchLists.spec.js has 14 mount tests (9 component, 5 mounting DispatchBoard).

## Tests
- `npx --no-install vitest run src/__tests__/dispatchLists.spec.js src/__tests__/dispatchBoard.spec.js`: 2 files, 20 tests passed.
- `npx --no-install vitest run` (full): 45 files, 503 tests passed.
- `cd tools/workboard && python3 -m pytest -q`: 916 passed, 1 failed. The failure is `tests/test_progress.py::TestFixesRound2::test_progress_file_branch`, which uses a relative docs/plans path. It is unrelated and passes from the repo root.

## Screenshot
- `docs/plans/assets/nc-tower-tfs-19/01-pipeline-dispatch-lists.png` comes from a vite lib build of the real DispatchBoard.vue with a TFS-14 fixture, rendered in headless Chrome. It shows a grant row (5m old), a landed history row (commit, ts, note), and an alert with `<` in its text (stale — 2h old). All seven columns are visible.

## Done-when checks
- Distinct empty sentences: tested by mount. Null vs empty never mix: tested.
- No Grant or Land button: tested by mount.
- Alert is a text node: tested by mount.
- Screenshot named above.
