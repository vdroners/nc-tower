# nc-tower-tfs-16 fix round 1 progress

Gate: rev-nc-tower-tfs-16.r1 — VERDICT: FIX NEEDED (3 blocking findings).

## Finding 1 — full suite red: freeRouteTab.spec.js:251-258 — FIXED
- The TFS-2 case "shows the placeholder for tab=ship and tab=pipeline and registers neither tab"
  was made false by this slice (Work.vue now registers the Pipeline tab and renders the board
  there). The pipeline half was dropped; the ship half is kept as its own case
  ("shows the placeholder for tab=ship only, with the pipeline tab registered (TFS-16)").
- New case "registers the Pipeline tab and shows the pipeline board, not a placeholder (TFS-16)"
  asserts `.nc-tower-work-tabs__btn[data-tab="pipeline"]` labelled "Pipeline",
  `.nc-tower-dispatch-board[data-tab-panel="pipeline"]` rendered, and no
  `.nc-tower-work-detail-placeholder`. Selectors cross-checked against Work.vue
  (detailTabs line 352), WorkShell.vue (tab buttons) and DispatchBoard.vue (root attrs).
- File was outside the original brief's list; allowed for this fix round by the gate.

## Finding 2 — done-when screenshot missing — FIXED
- `docs/plans/assets/nc-tower-tfs-16/pipeline.png` (1160x660): Pipeline tab with the seven
  dispatcher columns queued/building/review/fix/merging/landed/held, 11 slice cards across six
  columns (Held 2, Review 2, Building 2, Landed 2, Queued 1, Fix 1, Merging 1), the
  "snapshot 1m old · 11 slices" line, status chips, free_rescue lines on two cards.
- Rendered from the slice's fixture shape (dispatchBoard.spec.js board()) because the old
  vite harness (`docs/plans/assets/work-page-redesign/harness/`) hardcodes `/tmp/wp-shot` and
  the live checkout, imports a missing `board.json`, and this sandbox has no node_modules,
  no vite, and `/media/4TB` is EACCES under cbox — the same limits the original build hit.
  No live console, no live data; ids are mock fixtures.
- `README.txt` placeholder (308 bytes, "NOT TAKEN in sandbox") replaced with a description of
  the actual asset.

## Finding 3 — stale progress claims — FIXED
- `nc-tower-tfs-16.progress.md` refreshed: the "spec could not run / node_modules EACCES"
  story is updated with this round's re-check (still no runnable vitest in the sandbox;
  `node --check` syntax verification of the edited spec), the screenshot is named and its
  content described, and the "Found, not fixed" entry about freeRouteTab.spec.js is removed
  (it is fixed in this round).

## Test runs in this sandbox
- `npx --no-install vitest run`: cannot execute here — vitest is not present (no node_modules
  in the clone, `npx` cannot reach the registry: `EAI_AGAIN`), `/media/4TB/tmp` EACCES, and
  `npm install` is forbidden. Re-attempted this round; not a Tower fasttest and no harness
  was changed.
- `node --check` (as .mjs) on the edited `src/__tests__/freeRouteTab.spec.js`: rc 0.
- Python untouched; the pre-existing `test_progress_file_branch` relative-path trap from
  `tools/workboard` is unchanged and not counted (passes from the repo root).
- Importer: run `TMPDIR=/media/4TB/tmp npx --no-install vitest run` from the worktree root —
  expected green with the updated spec (the gate's single failure was the case fixed here).

## mirror copies
- `docs/plans/nc-tower-tfs-16-fix-r1.progress.md` and `docs/plans/nc-tower-tfs-16.progress.md`
  are committed in the repo. The requested `~/claude-jobs/` mirror could not be written from
  this sandbox (`/home/vdroners/claude-jobs/` is EACCES for the cbox user; file tools are
  workspace-scoped). Identical copies are kept in the job scratch at
  `.home/progress/` inside the job dir; the importer can copy them to `~/claude-jobs/plans/`.

## ancestry / leaks
- This clone has no `main` ref and no remotes (single squashed import commit fa122d6 on
  `claw/ft-ntt1fr-6df6-glm53-a3` = `feat/nc-tower-tfs-16-free`), so
  `git merge-base --is-ancestor main HEAD` cannot be executed here; no merge-up was needed
  (the gate confirmed HEAD is based on current main with no overlap).
- gitleaks binary is not executable from inside this sandbox; run
  `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` from the host.

STATUS: DONE (pending importer vitest run — sandbox has no node_modules)
