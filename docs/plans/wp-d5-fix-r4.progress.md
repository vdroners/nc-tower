# WP-D5 fix round 4

| Item | Status | Commit |
| --- | --- | --- |
| test_collect key-set now expects `pushdeploy` (only board key-set assertion; sidecar tests already cover keep-pushdeploy / drop-unknown-key) | done | 316dfbf |

## Verification (TMPDIR=/media/4TB/tmp)
- unittest tools.workboard.tests.test_collect.CollectorTest.test_schema_window_and_helpers: OK (was red)
- unittest discover -s tools/workboard/tests: 627 tests OK
- unittest sidecar.test_workboard: OK
- git merge-base --is-ancestor main HEAD: exit 0
- gitleaks (main..HEAD, 13 commits): no leaks found
