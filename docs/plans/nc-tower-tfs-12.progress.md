# nc-tower-tfs-12 progress
STARTED 2026-12-13T14:06:00-08:00  CAP 80
- [x] TFS-12 — partial commit — src/services/workGrades.js + src/components/work/GradesPanel.vue + src/views/Work.vue + src/__tests__/gradesPanel.spec.js committed together — turns≈20
- [ ] PNG-harness — blocked — no browser available in sandbox: google-chrome Permission denied, playwright not installed — left: create harness dir with honest notes (done), run browser elsewhere
- [ ] tests — blocked — no vitest/jsdom/vue/node_modules in this sandbox; npx vitest run fails EAI_AGAIN — left: run test suite in worktree with node_modules
STATUS: PARTIAL

## What changed
- `src/services/workGrades.js` (new): `gradesModel(board)` — read-only view of the board's `grades` array. Absent or non-array or empty block → `reported:false`, summary/emptyText "Not reported yet" (never a zero count). Rows normalized (id/model/provider/grade/success_text/verdict_text/last_error/probation/disabled/attempts/built/disabled_reason). Board is the source of truth; nothing is recomputed.
- `src/components/work/GradesPanel.vue` (new): collapsed `Section` titled "Lane grades", no buttons/inputs (read-only; no grade-edit control). Empty block shows "Not reported yet".
- `src/views/Work.vue`: import + register `GradesPanel`, `gradesModel` computed, rendered after `HeldMergeBatches`.
- `src/__tests__/gradesPanel.spec.js` (new): mount() of three grade rows; absent/invalid/empty grades block shows "Not reported yet"; no inputs/buttons inside the list.

## Tests
- `npx --no-install vitest run src/__tests__/gradesPanel.spec.js` — NOT RUN
  - Environment lacks: node_modules, vitest, jsdom, vue, @vitejs/plugin-vue
  - System node v18 cannot load the ESM service file directly
  - Service module sanity-checked only by hand-executed data: URL import (rows normalize, absent/empty/non-array grades all report `reported:false` with summary "Not reported yet"). `vue` SFC compile and mount() unverified.
- Required command therefore NOT green. Needs a worktree with node_modules (e.g. the shared `/media/4TB/nc-tower` checkout, which this sandbox cannot read) or a prepared offline cache.

## Screenshot harness
- Directory: `docs/plans/nc-tower-tfs-12-harness/`
- Created with honest progress notes (no fake images)
- Chrome/headless: NOT AVAILABLE — `/usr/bin/google-chrome` returns "Permission denied"
- Playwright: NOT available (no `~/.local/bin/playwright`, `npx playwright` not found)
- Vitest/vue test runner: NOT available in this sandbox
- PNGs would show: (1) GradesPanel empty state with "Not reported yet", (2) GradesPanel with three sample grade rows
- No images faked; display is honest about sandbox limitations

## Found, not fixed
- `src/services/workGrades.js` imports nothing from workboard.js; no other issues noted
- board `grades` field is already copied by `boardBlocks` in `src/services/workboard.js` (lines 126-128) — no action needed
- `gradesModel` shows `emptyText`/`summary` identically for an empty list; harmless duplication, left as-is to keep the diff minimal

## Notes
- Branch `claw/ft-tfs12-png-nemolight-a1`, no push, no remote, no merge to main
- Done-when: all four items committed with exact Co-authored-by trailer; no secrets, no flight data
- Item 1 (tests green) and item 2 (PNGs) are BLOCKED by sandbox environment (no browser, no node_modules)
- This progress file is written honestly: no screenshots faked, no tests run in unsupported environment