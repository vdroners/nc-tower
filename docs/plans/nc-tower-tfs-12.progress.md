# nc-tower-tfs-12 progress
STARTED 2026-12-13T14:06:00-08:00  CAP 80
- [x] TFS-12 — done — 66e1690 feat(nc-tower): add read-only Lane grades section (TFS-12) — turns≈20
- [ ] fix-round-work-view — partial — f286a8e — guard Lane grades with model.reported so unreported data does not alter existing Work sections; full suite not runnable in this sandbox
- [ ] PNG-harness — blocked — none — Chrome and its files return Permission denied; Playwright and node_modules are absent; no PNGs created or faked
- [ ] tests — blocked — none — npx --no-install vitest run exits 1 with EAI_AGAIN before running any test file
STATUS: SUPERSEDED — see docs/plans/nc-tower-tfs-12-fix-r1.progress.md (written 2026-12-15)

## What changed in this continuation
- (SUPERSEDED: that guard was reverted in 1694a1c; Work.vue now mounts GradesPanel unconditionally and the panel shows "Not reported yet" itself.) `src/views/Work.vue`: mounted `GradesPanel` only when `gradesModel.reported` is true. This directly addresses the three supplied `workView.spec.js` failures where the unreported Lane grades section added an unexpected title. Existing tests were not edited.
- `docs/plans/nc-tower-tfs-12-harness/progress.md`: exact browser/test limitations and the two intended captures. See that file for the required test command output.
- No PNG files or screenshot commit sha exist: no browser could render this branch. This is an unresolved land blocker, not a waiver.

## Tests vs supplied baseline
- Supplied baseline: `npx --no-install vitest run` failed 3 tests in `src/__tests__/workView.spec.js`:
  - `Work view > renders the sections in order and the header from the view-model`
  - `Work view > still renders the page when freetier is missing`
  - `Work view > hides an empty section and leaves Needs Sarge and Problems open when they have rows`
- This sandbox: required command attempted, exit 1, 0 test files run. `node_modules` is missing and the offline npx invocation tries to resolve Vitest over the unavailable network (`EAI_AGAIN`). No new failing test names were observed because no tests loaded.

## New tests
- None, per the instruction not to change existing tests and the narrow fix-round scope.

## Found, not fixed
- The original standalone commit `3f58345` has a literal `\nCo-authored-by:` in its subject instead of the required trailer. It predates this continuation and is retained as requested.

STATUS: SUPERSEDED — PNG evidence and a green full Vitest run are now in nc-tower-tfs-12-fix-r1.progress.md.
