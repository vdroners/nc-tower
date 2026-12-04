# WP-D5 fix round 5 progress

Branch `feat/wp-d5` started at `d890479`.

| Item | Status | Commit |
| --- | --- | --- |
| F1 · Jobadvance in Next up and Queue | done | `05e40bd` |
| F2 · Pipeline detail filtering and pagination | done | `584ebbf` |
| F3 · Finite numeric and timestamp fields | done | `931aba1` |

## Verification

All unittest commands ran with `TMPDIR=/media/4TB/tmp`.

### F1

- Red: `python3 -m unittest sidecar.test_workboard.TestWorkboardFixR3.test_summary_next_includes_jobadvance_when_free_route_fills_the_cap sidecar.test_workboard.TestWorkboardFixR3.test_queue_includes_jobadvance_paid_wait` ran 2 tests. `FAILED (failures=2)`. Next up returned five Free Route IDs and Queue returned `[]` for a job in `paid_wait`.
- Green: the same 2 tests passed. `python3 -m unittest sidecar.test_workboard` ran 124 tests, `OK`.
- Next up alternates Free Route, jobadvance, and waiting top-level rows in source order, up to five. It uses the jobadvance status as the display stage.

### F2

- Red: `python3 -m unittest sidecar.test_workboard.TestWorkboardD5Views.test_pipeline_pages_jobadvance_only_board sidecar.test_workboard.TestWorkboardD5Views.test_pipeline_limit_and_cursor_span_both_feeds` ran 2 tests. `FAILED (failures=2)`. Filtered totals were 0 instead of 2 for a jobadvance-only board and 1 instead of 3 for a mixed board.
- Green: the same 2 tests passed. `python3 -m unittest sidecar.test_workboard sidecar.test_workboard_views_http` ran 131 tests, `OK`.
- The cursor walks top-level board rows first, then jobadvance detail rows. Each keeps its response field, and counts, active chains, and review metadata are preserved.

### F3

- Red: `PYTHONPATH=sidecar python3 -m unittest sidecar.test_workboard_views_http.WorkboardViewsHttpTests.test_nonfinite_numeric_fields_are_omitted_from_json tools.workboard.tests.test_collect.CollectorTest.test_nonfinite_pushdeploy_state_cannot_block_snapshot` ran 2 tests. `FAILED (failures=1, errors=1)`. The HTTP response contained `-Infinity`, and the strict writer raised `ValueError: Out of range float values are not JSON compliant: -inf`.
- Green: the same 2 tests passed. `python3 -m unittest discover -s tools/workboard/tests` ran 628 tests, `OK`. `python3 -m unittest discover -s sidecar -k workboard` ran 149 tests, `OK`.
- The sanitizer drops non-finite inputs. The Pushdeploy reader also discards them before it derives a run age.

### Final checks

- `git merge-base --is-ancestor main HEAD` exited 0.
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` exited 0 and reported `no leaks found`.
- `cmp docs/plans/wp-d5-fix-r5.progress.md /home/vdroners/claude-jobs/wp-d5-fix-r5.progress.md` exited 0 with no output.
- Full sidecar discovery ran 223 tests per attempt. Each run had one failure in either `test_known_real_mount_matches_statvfs` or `test_real_mount_keeps_usage`, which compare consecutive measurements of live filesystem free space. All 149 Workboard sidecar tests passed in the targeted discovery run.
