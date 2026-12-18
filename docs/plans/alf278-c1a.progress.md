# alf278-c1a progress

- [x] Finished reviews follow the verdict and reviewed build. Builds with no commits still fail.
- [ ] Housekeeping items carry `housekeeping` and `stage_counts` splits real and housekeeping items.
- [ ] The sidecar preserves valid housekeeping flags and stage counts.
- [x] Real failures and real queued items retain their stages.

## Review stages

The collector recognizes explicit review kinds and launcher IDs for legacy `rev-` jobs recorded as builds. A completed review without a verdict is `gate`, a current FIX NEEDED verdict is `fix_needed`, and a pass awaiting merge is `verifying`. Existing merged/deployed evidence still takes precedence.

### RED on base `093186c`

```text
FF                                                                       [100%]
FAILED tools/workboard/tests/test_stage.py::TestFinishedReview::test_review_run_id_overrides_legacy_build_kind
E   AssertionError: 'failed' != 'gate'
FAILED tools/workboard/tests/test_stage.py::TestFinishedReview::test_verdict_takes_precedence_over_no_commits
E   AssertionError: 'failed' != 'verifying'
2 failed, 38 deselected in 0.51s
```

The review-stage and collector tests passed (92). The full workboard suite passed from the repository root (871). The requested workboard subdirectory command reported 870 passed and the existing `test_progress_file_branch` fixture-path failure documented in alf278-b1. The sidecar suite passed (138).

## Housekeeping flags and stage counts (in progress)

Draft collector fields are `items[].housekeeping` (boolean true for housekeeping jobs) and `stage_counts[stage]` (integer `real` and `housekeeping` counts). The draft counts retained collector rows before the response item cap.

### RED before the collector change

```text
F                                                                        [100%]
FAILED tools/workboard/tests/test_stage.py::TestHousekeepingCounts::test_collector_counts_housekeeping_and_real_items_by_stage
E   AssertionError: Items in the second set but not the first:
E   'weekly-report-20261217'
E   'digest-20261217-1200'
E   'catalog-20261217'
E   'digest-failed'
1 failed, 40 deselected in 0.25s
```

The housekeeping test now passes (1 passed). The combined stage and collector run reported 92 passed and one failure. The existing `test_collect.py::CollectorTest::test_schema_window_and_helpers` asserts the exact board keys and must include `stage_counts`. That test file would be the sixth path in a five-file slice. The housekeeping draft is uncommitted. Sidecar sanitization is pending.

## Verification

- `git diff --check` pass
- Gitleaks (committed range) pass
- Last local commit `88dd9120ed35ef007315df8cb381b90f3b059f32`
