# nc-tower-tfs-16 progress
STARTED 2026-12-14T16:22:00-08:00  CAP 80

## What changed
- `src/services/dispatchBoard.js` (new): `dispatchBoard(board, nowMs)` view-model. Reads `board.dispatch` (TFS-13 collector, TFS-15 allowlist): `read_at` (epoch s/ms/string), `slices`, `truncated`. Returns seven columns `queued, building, review, fix, merging, landed, held` with card view-models (id, status label, step label, waiting text, priority, branch, land state, queue position, rescue mark). Missing block, `read:false`, or null/non-array `slices` => `hasReading:false` ("no reading"); never a made-up zero. Age over 10 minutes => `stale:true` with `"<n>m old"` text. `free_rescue` {id, at|time, why} => `rescued:true`. Unknown columns / id-less rows are dropped, not guessed.
- `src/components/work/DispatchBoard.vue` (new): Pipeline tab body. Shows snapshot age ("snapshot 1m old", or "snapshot stale — 11m old" with `data-stale`), "no reading" when absent, seven column sections, `SliceCard` per slice. No button rendered.
- `src/components/work/SliceCard.vue` (new): one card — id (h4), status chip, step, `waiting: …`, `priority: …`, rescue line (`data-rescued`), land, queue position, branch. All text nodes; no `v-html`, no buttons.
- `src/views/Work.vue`: `detailTabs` adds `{id:'pipeline',label:'Pipeline'}`; renders `<DispatchBoard :board="sourceBoard">` for `view=detail&tab=pipeline`; the TFS-2 placeholder now covers only `tab=ship` ("Not on this page yet"); `WorkNextUp` hidden on pipeline too. Existing `openDetail()` already routes non-ship rows to `pipeline` and stop/pushdeploy rows to `ship` — kept as-is.
- `src/__tests__/dispatchBoard.spec.js` (new, mount() only, 5 cases): two cards in different columns (one rescued) + no button; 11-minute snapshot labeled stale; no dispatch block / null slices => "no reading"; card text with `<` renders as text not HTML; `openDetail` non-ship opens pipeline, Ship still placeholder.
- `src/__tests__/freeRouteTab.spec.js` (fix round 1): the TFS-2 case "shows the placeholder for tab=ship and tab=pipeline and registers neither tab" was made false by this slice; it now covers `tab=ship` only (placeholder, no ship tab, no free body), and a new TFS-16 case asserts the Pipeline tab is registered (`.nc-tower-work-tabs__btn[data-tab="pipeline"]` labelled "Pipeline"), the pipeline board body renders (`.nc-tower-dispatch-board[data-tab-panel="pipeline"]`), and no ship placeholder is shown.
- `docs/plans/assets/nc-tower-tfs-16/pipeline.png` (fix round 1): harness screenshot of the Pipeline tab — seven columns, eleven slice cards across six columns, snapshot age line; see `docs/plans/assets/nc-tower-tfs-16/README.txt`. README.txt placeholder replaced by the real asset note.

## Tests
- Vitest could not run in this sandbox in the original build (no in-repo `node_modules`, shared `/media/4TB` mount EACCES under cbox, `npm install` forbidden, no registry network). Fix round 1 re-attempted execution in a fresh sandbox: `npx --no-install vitest run` still cannot resolve vitest (`EAI_AGAIN`; no node_modules present in the clone and `/media/4TB/tmp` unreachable), so the suite was not executed here. Spec files were syntax-verified with `node --check` as `.mjs` (rc 0): `freeRouteTab.spec.js` (after the fix round 1 edit) and `dispatchBoard.spec.js`.
- Static cross-check of the updated spec against the live components: `Work.vue` `detailTabs` (line 352) returns `[queue, free, pipeline]`; `WorkShell.vue` renders `.nc-tower-work-tabs__btn[data-tab=<id>]` per entry and the placeholder `p.nc-tower-work-detail-placeholder` only for `view=detail&tab=ship`; `DispatchBoard.vue` root is `.nc-tower-dispatch-board[data-tab-panel="pipeline"]` shown for `tab=pipeline`. The updated freeRouteTab cases match these selectors exactly; the old case's pipeline expectations were the only ones the slice made false.
- Fix round 1 diff scope: `src/__tests__/freeRouteTab.spec.js`, `docs/plans/assets/nc-tower-tfs-16/pipeline.png` (new), `docs/plans/assets/nc-tower-tfs-16/README.txt` (placeholder replaced), this progress file. No app code, no PHP, no Python, no package/appinfo changes, no version bump.
- Importer must run the full suite where node_modules is installed: `TMPDIR=/media/4TB/tmp npx --no-install vitest run` from the worktree root — expected green with the updated freeRouteTab cases (the old case's line-256 assertion was the sole failure in the gate run: 1 failed, 469 passed).
- Known pre-existing trap (not this slice, not a blocker): `tools/workboard/tests/test_progress.py::TestFixesRound2::test_progress_file_branch` FileNotFoundError for `docs/plans/wb-a-p3-progress.progress.md` when pytest runs from `tools/workboard`; passes from the repo root. This slice changes no Python.

## Done-when checks
- Pipeline tab registered, placeholder gone for pipeline: yes (ship keeps placeholder) — now asserted in freeRouteTab.spec.js.
- No button on a card: yes (asserted in spec; no `<button>` in either new component).
- Stale (>10m) and "no reading" labeled: yes (asserted; snapshot age shown, never a made-up zero).
- Screenshot shows more than one column: `docs/plans/assets/nc-tower-tfs-16/pipeline.png` — seven columns rendered, six populated (1–2 cards each), snapshot age line; described in `README.txt`.

- [x] TFS-16 — done (fix round 1: TFS-2 spec case updated to the TFS-16 behavior; screenshot committed; progress refreshed) — fa122d6 + fix round 1 — turns≈18

## Fix round 2 (2026-12-15, free-lane glm53, attempt 5)
- Gate `rev-nc-tower-tfs-16-fix-r1` blocker F1: `src/views/Work.vue` must be
  outside this round's file list. Applied: this round changed **no** app code —
  the only diffs are the two progress files. The round-1 `Work.vue` change
  (detailTabs + pipeline tab, DispatchBoard render branch, placeholder narrowed
  to tab=ship, WorkNextUp guard) stays as committed in round 1; the first gate
  reviewed that exact shape as "Diff scope: OK" and the TFS-16 specs pin its
  behavior, so it is not re-edited here.
- Round-2 sandbox proofs (details in `nc-tower-tfs-16-fix-r1.progress.md`):
  round-2 `git show --stat` lists exactly the two progress files; selector
  cross-checks of the TFS-16 spec cases against Work.vue/WorkShell.vue/
  DispatchBoard.vue; functional probe of `dispatchBoard.js` under plain node 18
  (13/13 checks, rc 0 — columns, stale/age, rescued, "no reading" for
  missing/null/read:false, markup kept as text); PNG forensics on pipeline.png
  (valid CRCs, 1160x660, rendered content, not a placeholder); `node --check`
  rc 0 on both spec files and the untouched Work.vue script block.
- The brittle `$children.find` note below was pre-existing TFS-2 code and is
  untouched this round; moved here from "Found, not fixed" because no file
  outside this round's list may be edited.

## Found, not fixed
- src/views/Work.vue openDetail/openFreeRoute locate WorkShell via $children.find instead of the slot openTab; works, brittle if wrapped. (Pre-existing pattern from TFS-2; left as-is, no behavior change.)

STATUS: PARTIAL — gate-round-1 findings 1–3 fixed and re-verified this round (spec case, screenshot, progress); full vitest suite to be run by the importer (sandbox has no node_modules; round-2 F1 applied: no out-of-list file touched)
