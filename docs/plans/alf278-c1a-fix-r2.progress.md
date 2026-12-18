# alf278-c1a-fix-r2 progress

- [x] F1: `sidecar/workboard.py` `_sanitize_item` keeps `housekeeping` only when a real bool; `sanitize_workboard` keeps `stage_counts` as {stage: {real: int>=0, housekeeping: int>=0}}, dropping malformed entries.
- [x] collect.py no longer re-derives housekeeping after sanitizing; `stage_counts` is attached before `sanitize_workboard`.
- [x] Tests in test_stage.py (`TestSidecarHousekeepingSanitizer`): valid kept, malformed dropped, string "true" not coerced, `load_workboard` serves both fields.
- [x] F2: alf278-c1a.progress.md items all `[x]`, stale text fixed, final counts and hash recorded; both copies under docs/plans and ~/claude-jobs identical.

## Verification

- tools/workboard: 929 passed (including the previously failing test_progress_file_branch); sidecar: 326 passed; test_stage.py: 44 passed
- `git merge-base --is-ancestor main HEAD` exit 0; `git diff --check` clean
- Code commit `8967c5572d72a773aaec91486e2758b0126fb5f0`
