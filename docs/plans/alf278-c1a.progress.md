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
