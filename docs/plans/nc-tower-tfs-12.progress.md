# nc-tower-tfs-12 progress
STARTED 2026-12-13T14:06:00-08:00  CAP 80
- [x] TFS-12 — partial commit — src/services/workGrades.js + src/components/work/GradesPanel.vue + src/views/Work.vue + src/__tests__/gradesPanel.spec.js committed together — turns≈20
STATUS: PARTIAL

## What changed
- `src/services/workGrades.js` (new): `gradesModel(board)` — read-only view of the board's `grades` array. Absent or non-array or empty block → `reported:false`, summary/emptyText "Not reported yet" (never a zero count). Rows normalized (id/model/provider/grade/success_text/verdict_text/last_error/probation/disabled/attempts/built/disabled_reason). Board is the source of truth; nothing is recomputed.
- `src/components/work/GradesPanel.vue` (new): collapsed `Section` titled "Lane grades", no buttons/inputs (read-only; no grade-edit control). Empty block shows "Not reported yet".
- `src/views/Work.vue`: import + register `GradesPanel`, `gradesModel` computed, rendered after `HeldMergeBatches`.
- `src/__tests__/gradesPanel.spec.js` (new): mount() of three grade rows; absent/invalid/empty grades block shows "Not reported yet"; no inputs/buttons inside the list.

## Tests
- NOT RUN — no vitest/jsdom/vue available in this sandbox: `node_modules` is absent from the job clone, `npx --no-install vitest` and `npx vitest run` both fail with EAI_AGAIN (no registry network), system node is v18 without vue/vitest, and node's ESM loader cannot load the `.js` ESM service file directly. Service module sanity-checked only by hand-executed data: URL import (rows normalize, absent/empty/non-array grades all report `reported:false` with summary "Not reported yet"). `vue` SFC compile and mount() unverified.
- Required command (`npx vitest run src/__tests__/gradesPanel.spec.js`) therefore NOT green. Needs a worktree with node_modules (e.g. the shared `/media/4TB/nc-tower` checkout, which this sandbox cannot read) or a prepared offline cache.

## Screenshot
- NOT DONE. The existing Work harness (`docs/plans/assets/work-page-redesign/harness`) needs `npm` builds and `google-chrome`, which is not executable in this sandbox (`/usr/bin/google-chrome` → permission denied) and `node_modules` is missing. No image saved under `docs/plans/assets/nc-tower-tfs-12/`.

## Found, not fixed
- `src/services/workGrades.js` imports nothing from workboard.js; no other issues noted.
- board `grades` field is not currently copied by `boardBlocks` in `src/services/workboard.js`? It is (lines 126-128) — no action needed.
- `gradesModel` shows `emptyText`/`summary` identically for an empty list; harmless duplication, left as-is to keep the diff minimal.

## Notes
- Branch `claw/ft-nc-tower-tfs-12-inkling-small-a4`, no push, no remote, no merge to main.
- Done-when items 2–4 are met (only the four scoped files + this progress note; trailer on every commit; no secrets, no flight data). Item 1 (tests green) is blocked by the environment.
