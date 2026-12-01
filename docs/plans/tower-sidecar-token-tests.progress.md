# tower-sidecar-token-tests progress

Branch: feat/tower-sidecar-token-tests. Push: no.
Base: b1ac6e2 (1.19.0 plus the lw-rev-done merge).

- [x] Fix the 2 failing sidecar token tests — done — 7d459ad

## What failed

`cd sidecar && /usr/bin/python3 -m pytest -q -p no:cacheprovider` on the base had 2 failures, both in `HttpRouteTests`:

- `test_auth_matches_other_ops_routes` — 403 != 401
- `test_post_then_get_round_trip` — 403 != 200, body `token_required`

`app.TOKEN` is bound at import from `NC_TOWER_SIDECAR_TOKEN`. The suite imports `test_parity` (which imports `app`) before `test_workboard_command` can set the fixture, so the handler saw an empty token. Missing and wrong headers returned 403 `token_required` instead of 401, and the fixture header was rejected the same way.

## Fix

`HttpRouteTests` pins `app.TOKEN` to the fixture `wb-e-test-token` for the class and restores the previous value afterwards. A configured token still yields 401 for a missing or wrong `X-Ops-Token`. An empty token still yields 403 `token_required` on POST, covered by `test_post_with_no_configured_token_is_token_required`. No live token was read. Launcher scripts, Docker files, compose, `.env`, and `info.xml` were not edited. No version bump.

## Tests

`cd sidecar && /usr/bin/python3 -m pytest -q -p no:cacheprovider`

135 passed. The two original token tests pass. No new failures in that run.

`test_parity.py::DiskMountTests::test_real_mount_keeps_usage` can flake on this host when `/` free space changes between the test's `os.statvfs` and `_statvfs`. It passed in the final full run. It was not changed.
