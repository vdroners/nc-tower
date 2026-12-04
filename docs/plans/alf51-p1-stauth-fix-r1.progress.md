# ALF-51 Tower stack authorization · fix round 1

Branch `fix/alf51-p1-stauth`. Model gpt-6.2-sol, effort medium, family Codex. Cost unavailable.

- [x] 1. Run the Tower sidecar suite from pre-gate | done | a52e995

Known traps (21, 25, 30, 75). Reproduced the failure before editing, used the existing
sidecar test environment, and recorded the verification counts in both progress copies.

## Fail-first reproduction

The installed pre-gate runner exited 1 for this worktree with the default test command.

```text
fasttest: /media/4TB/nc-tower-wt/alf51-p1-stauth is not an nc-gcs checkout
```

## Fix and verification

- The slice override runs the full pytest suite from `sidecar/`. Direct run passed all 165 tests.
- The installed pre-gate runner found the override without `--config`. Tests and gitleaks
  passed. Bundle and lint skipped because there was no built GCS bundle or changed GCS
  frontend file.
- The repository's pre-gate runner passed the tests step with the override supplied
  through `--config`.
- The local branch contains local main. Both copies of this round's progress file match.

## Found, not fixed

- `tools/ops/jobtools/pregate.py:92` requires `--config` for slice overrides when
  invoked directly. The installed launcher supports automatic discovery. Shared runner
  changes are outside this slice.
