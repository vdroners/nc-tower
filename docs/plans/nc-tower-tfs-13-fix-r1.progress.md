# nc-tower-tfs-13 fix round 1 progress

## Fixed
- F1: `build_slices` no longer drops a slice whose column is `merging` when every row is terminal. A finished review waiting to land stays on the board with its tick land state. Tests: `test_finished_rows_awaiting_land_stay_in_merging`, `test_finished_handback_ready_without_land_stays_in_merging`.
- F2: `_held_entries` keys on `job` first (the `held_summary` shape), then `slice`/`name`/`id`. Test: `test_held_json_job_key` (queued row lands in `held` with the entry's reason text).

## Tests (TMPDIR=/media/4TB/tmp, no npm install)
- Focused: `python3 -m unittest tests.test_dispatch_snapshot` in tools/workboard: Ran 16, OK.
- Broader: `python3 -m pytest -q` in tools/workboard: 892 passed, 1 failed. The failure is `tests/test_progress.py::TestFixesRound2::test_progress_file_branch` (relative path, not in this diff; gate noted it as N2).
- No UI or PHP files changed, so vitest/PHPUnit not run. No Tower fasttest invented.

## Checks
- `git merge-base --is-ancestor main HEAD`: exit 0.
- gitleaks: exit 0.
