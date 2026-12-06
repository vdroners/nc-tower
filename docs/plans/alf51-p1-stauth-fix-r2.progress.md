# ALF-51 Tower stack authorization · fix round 2

Branch `fix/alf51-p1-stauth`. Codex family, gpt-6.2-astra, high effort. Cost unavailable.

- [x] 1. Verify the round-two gate disposition | done | reviewed commit `e6ae5f49c` | no fix commit required

The named Composer 2.5 review reports `PASS WITH NOTES` at `e6ae5f49c`. Its companion findings JSON contains an empty array. The reviewer accepted pinned-file authorization and classified the remaining observations as nonblocking.

## Verification

- From `sidecar/`, `python3 -m pytest -q -p no:cacheprovider test_stack_auth.py` passed all 11 tests. The full sidecar suite passed all 165 tests with the same options. Both runs used `TMPDIR=/media/4TB/tmp`.
- `git merge-base --is-ancestor main HEAD` succeeded. Gitleaks found no leaks in `main..e6ae5f49c`.
- Known traps 21, 30 and 75. The original slice progress records the fail-first run. This verification reran the existing tests and recorded the counts in matching progress copies with a completed checkbox.

## Found, not fixed

- `sidecar/docker-compose.yml:34` and `sidecar/docker-compose.lab.yml:34` still supply `NC_TOWER_COMPOSE_DIRS`. The gate leaves migration to operators. Until they supply `NC_TOWER_COMPOSE_FILES`, stack inventory is empty and mutations are refused.
- `docs/plans/alf51-p1-stauth.progress.md` records the README and Ops.vue wording and the multi-file recreate behavior. The gate explicitly carries these forward.
