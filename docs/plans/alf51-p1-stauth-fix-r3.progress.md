# ALF-51 Tower stack authorization · fix round 3

Branch `fix/alf51-p1-stauth`. Builder Cursor, model composer-2.5, effort medium, family Cursor. Cost unavailable.

- [x] 1. Verify the round-three gate disposition against `rev-alf51-p1-stauth.md` | done | reviewed commit `5d7654e` | no fix commit required

The fix-round prompt cited FIX NEEDED, but the Composer 2.5 review at `5d7654e` is `PASS WITH NOTES`. Its companion findings JSON is an empty array. Confirmed defects are absent; only the nonblocking deployment and copy notes from the gate remain.

## Verification

- From `sidecar/`, `python3 -m pytest -q -p no:cacheprovider test_stack_auth.py` passed all 11 tests. The full sidecar suite passed all 165 tests with the same options. Both runs used `TMPDIR=/media/4TB/tmp`.
- Gitleaks found no leaks in `main..5d7654e`.
- Known traps 21, 30 and 75. This round reran the existing regression suite and recorded the counts in matching progress copies with a completed checkbox.

## Found, not fixed

- `git merge-base --is-ancestor main HEAD` now fails because local `main` advanced past merge-base `84b5e17` (`main` at `8d937f3`). This fix round forbids merge; Alfred should merge `main` into the branch before final gate or merge lock.
- `sidecar/docker-compose.yml:34` and `sidecar/docker-compose.lab.yml:34` still supply `NC_TOWER_COMPOSE_DIRS` only; runtime reads `NC_TOWER_COMPOSE_FILES` (gate notes, unchanged).
- `docs/plans/alf51-p1-stauth.progress.md` still carries README, Ops.vue, and multi-file recreate items from the slice gate.