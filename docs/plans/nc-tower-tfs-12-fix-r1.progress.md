# nc-tower-tfs-12 fix round 1 progress
Branch fix/nc-tower-tfs-12-fixfwd (forward fix from local main; TFS-12 land ff75ca6 not reverted).
Findings source: ~/claude-jobs/reviews/rev-nc-tower-tfs-12.r1.md

- [x] F2 — fixed — `src/services/workGrades.js` now derives `countsText`; `GradesPanel.vue` renders it (`data-grade-counts`). When `success_text` carries counts the extra "N/N built" line is dropped. A missing `built`, or an "unknown (...)" success_text (bad clock / bad rows), shows "no reading", never "0/0" or "N/N". Only when `success_text` is empty and both counts are numbers does it show `built/attempts built`.
- [x] F2 tests — added 2 mount() tests in `src/__tests__/gradesPanel.spec.js`: bad-clock row, `built` null, both-counts fallback, and no duplicate "7/9 built".
- [x] F1 — fixed — real render of the shipped `Work.vue` / `GradesPanel` through the existing Work harness (`docs/plans/assets/work-page-redesign/harness`, built with the repo vite in a scratch dir under /media/4TB/tmp, stubbed board with a `grades` block of 3 lanes incl. an "unknown (bad clock)" lane), headless google-chrome. Screenshot: `docs/plans/assets/nc-tower-tfs-12/01-work-lane-grades-open.png` (section expanded; cropped from the full-page capture). Two scratch-only deviations, nothing committed to the harness: vite 7 needs `build.lib.cssFileName`; the section is collapsed by default so the capture page ran a click on the section toggle. The old WeasyPrint mock PNGs in `docs/plans/nc-tower-tfs-12-harness/` are not evidence and are superseded by this one.
- [x] F4 — fixed — `docs/plans/nc-tower-tfs-12.progress.md` marked SUPERSEDED and its stale guard/BLOCKED claims corrected.
- [ ] F3 — Found, not fixed (reviewer: note, not blocking) — `board.grades` carries no timestamp, so the panel cannot show its own age; needs a collector change (`tools/workboard/grades.py`), out of scope for this UI fix.
- F5 — noted — the literal `\nCo-authored-by:` subject on 3f58345 is in landed history; not rewritten.

## Checks
- `TMPDIR=/media/4TB/tmp npx --no-install vitest run`: 43 files passed, 482 tests passed (480 + 2 new). happy-dom teardown AbortError noise is non-fatal.
- `git merge-base --is-ancestor main HEAD`: exit 0.
- Gitleaks `main..HEAD` (gitleaks git, redact=100): 1 commit scanned, no leaks found.
- Not touched: BATT_FS_*, services/sim/params/, version, node_modules (symlink, uncommitted).

STATUS: DONE (F3 left as a documented note)
