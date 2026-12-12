# flw2-tw-timeout progress
STARTED 2026-12-12T01:04:00-08:00  CAP 80
- [x] lib/Controller/TowerController.php — done — 5b5a28a — turns≈3
- [x] sidecar/test_recreate_timeout.py — done — 5b5a28a — turns≈3
- [x] docs/plans/flw2-tw-timeout.progress.md — done — 5b5a28a — turns≈3

## Sidecar worst-case calculation (without pull)
Compose path (sidecar/app.py):
- docker compose up timeout: 240s (line 1668)
- RECREATE_SETTLE_SECONDS: 3.0s (line 1465)
- Rollback in _restore_previous:
  - docker rm -f: 30s (line 1526)
  - docker rename: 30s (line 1530)
  - docker start: 75s (line 1535)
  - Subtotal: 135s
- Total worst case: 240 + 3 + 135 = 378s
- With 30s margin: 408s

Reconstructed path (for reference):
- docker stop: 75s (line 1688)
- docker rename (backup): 30s (line 1692)
- docker run: 120s (line 1696)
- Settle: 3s (line 1502)
- Rollback: 135s (same as above)
- Total: 363s (not the worst case)

Pull path (not changed): docker pull allows 600s (line 1675)

## Fail-first test output (PHP timeout was 400, test requires >= 408)
```
F                                                                        [100%]
=================================== FAILURES ===================================
____ RecreateTimeoutTest.test_tower_recreate_timeout_exceeds_sidecar_budget ____

    def test_tower_recreate_timeout_exceeds_sidecar_budget(self):
        ...
        worst_case = 240 + 3 + 30 + 30 + 75  # 378s
        required_timeout = worst_case + 30  # 408s
        ...
>       self.assertGreaterEqual(
            timeout_val,
            required_timeout,
            f"PHP recreate timeout ({timeout_val}s) must be >= worst case ({worst_case}s) + 30s margin ({required_timeout}s)",
        )
E       AssertionError: 400 not greater than or equal to 408 : PHP recreate timeout (400s) must be >= worst case (378s) + 30s margin (408s)

test_recreate_timeout.py:42: AssertionError
=========================== short test summary info ============================
FAILED test_recreate_timeout.py::RecreateTimeoutTest::test_tower_recreate_timeout_exceeds_sidecar_budget
1 failed in 0.03s
```

## Final test output (after PHP timeout raised to 410)
```
.                                                                        [100%]
1 passed in 0.01s
```

## Full sidecar suite (284 passed, 24 errors - network permission errors in sandbox, unrelated)
```
284 passed, 24 errors in 5.09s
```

## Container recreate tests
```
25 passed in 0.28s
```

## PHP syntax check
PHP not installed in sandbox; skipped.

## Found, not fixed
- sidecar/app.py:1465 RECREATE_SETTLE_SECONDS = 3.0 (float constant, could be int for consistency)

STATUS: DONE