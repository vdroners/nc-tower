# nc-tower-tfs-1 fix round 1

Blocker F1: `tools/workboard/tests/test_free_health.py` imported `from workboard import sanitize_workboard`,
which under pytest from `tools/workboard` resolves to the empty package, so collection failed.

Fix: import changed to `from sidecar.workboard import sanitize_workboard` (same as `test_pipeline.py`).

Proof (TMPDIR=/media/4TB/tmp):
- `cd tools/workboard && python3 -m pytest -q tests/test_free_health.py`: 5 passed.
- `cd tools/workboard && python3 -m pytest -q`: 881 passed, 1 failed. The failure is the pre-existing
  `tests/test_progress.py::TestFixesRound2::test_progress_file_branch` (cwd-relative FileNotFoundError for
  `wb-a-p3-progress.progress.md`), not in this diff. Collection error is gone.
- `python3 -m unittest tools/workboard/tests/test_free_health.py` from repo root: 5 OK.
- No UI change, so vitest not applicable (worktree has no node_modules; no install done).

Notes: N3 (stale base in the first progress file) acknowledged: main `2be0ca0` is merged in and the TuHook
cli_cost failure no longer reproduces. N1 (`auto_split.master` string "off" dropped) left as is; TFS-5 must read `reason`.
