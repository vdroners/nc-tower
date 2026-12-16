# nc-tower-tfs-19 fix r2 progress

Verdict: `~/claude-jobs/reviews/rev-nc-tower-tfs-19-fix-r1.r2.md` (FIX NEEDED, finding 1).

- [x] F1 lists now fed from TFS-14 `board.dispatch.needs_sarge` / `.landed` / `.alerts` (also under `board.data.dispatch`). `DispatchBoard.vue` `dispatchReading()` reads each list on its own `read` flag: `read: true` + `items` array is a reading (an empty array shows that list's empty sentence); `read: false`, `items: null`, or a missing list shows "no reading" for that list only. The top-level `needs_sarge` array and the landed column cards are no longer used for the lists.
- [x] Fields are rendered as text nodes: needs `slice` / `detail` / `branch` / `since`; landed `slice` / `outcome` / `branch` / `commit` / `ts` / `note`; alerts `text` / `slice` / `ts` (with `data-severity`).
- [x] Age for `since` / `ts` through the new `rowAge()` in `src/services/dispatchBoard.js` (the same `parseReadAt` / `formatAge` / 10-minute `STALE_AFTER_MS` as the snapshot). Shows "stale — " after 10 minutes. An unparseable time shows only the raw text: no age and no zero.
- [x] Mount tests (`src/__tests__/dispatchLists.spec.js`, 14 tests, `new Vue({ render }).$mount()`): one grant row, one landed history row (plus a `merged_external` row), one alert whose text contains `<img …>` (asserted as text, no `img` element), unparseable times for all three lists, null vs empty for each list, a board where the top-level `needs_sarge` is ignored, a per-list null read next to a real read, an all-empty read, and `{needs_sarge: []}` without dispatch lists showing "no reading" ×3 (not "No alerts.").
- [x] Screenshot replaced: `docs/plans/assets/nc-tower-tfs-19/01-pipeline-dispatch-lists.png`. It was rendered from the real `DispatchBoard.vue` (vite lib build in `/media/4TB/tmp/tfs19-r2-shot`, headless Chrome, 1400×640). It shows a grant row (`tower-19`, 5m old), a landed history row (`tower-18`, commit `35f7dd49e644`, 2m old, note), and an alert (`Check <img src=x> …`, stale — 2h old). All seven columns are visible.

## Verification (Tower worktree, TMPDIR=/media/4TB/tmp, no npm install)
- focused: `npx --no-install vitest run src/__tests__/dispatchLists.spec.js src/__tests__/dispatchBoard.spec.js`: 2 files, 20 passed (14 + 6)
- broader: `npx --no-install vitest run`: 45 files, 503 tests passed
- `cd tools/workboard && python3 -m pytest -q`: 916 passed, 1 failed (`tests/test_progress.py::TestFixesRound2::test_progress_file_branch`, cwd-relative path). From the repo root, `tests/test_progress.py` has 50 passed. This slice changes no Python.
- `fasttest --full` was not used. It does not apply to nc-tower checkouts. The run above is the Tower-worktree equivalent.
- `git merge-base --is-ancestor main HEAD`: exit 0 (main `35f7dd4`)
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`: 4 commits scanned, no leaks found (the fix commit `682e028` was included; it was rerun after this progress commit and the result is in the final report)
- `cmp` of the progress copies: identical (docs/plans and `~/claude-jobs`)

STATUS: DONE
