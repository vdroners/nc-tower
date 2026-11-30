# wb-apcu-race progress

STARTED 2026-11-30

- [x] APCU-1 — done — `allowApcu` holds an `apcu_add` lock (atomic add-if-absent) across fetch, prune, and store, and releases it in `finally`. The lock key is the hit-list key plus `:lock`. A missing or contended lock returns false (fail closed). `apcu_lock` is not used; APCu does not provide that function, and calling it denied every command whenever APCu was loaded. If `apcu_add` itself is missing, `allow()` uses the existing in-process limiter for that request.
- [x] APCU-2 — done — `tests/unit/WorkboardCommandRateLimitTest.php` overlaps a second `allow()` after the first has snapshotted 9 hits and before that snapshot is returned. Exclusive lock: exactly one call succeeds and 10 timestamps are stored. Non-exclusive seam: both calls succeed (the race). `php -l` and the unit test passed (22/22). Python gate `tests/workboard_apcu_race_gate.py` passed (17/17).
- [x] APCU-3 — done — LIMIT stays 10, WINDOW stays 60, sha256 prefix stays `nc_tower_wb_cmd_`. `allowMemory` is unchanged.

## How the race is closed

Two concurrent POSTs used to both read 9 hits and both store a 10th. `apcu_add` on a separate lock key succeeds for only one request. That request prunes and inserts, then `apcu_delete` releases the lock. The other request either waits out the critical section (up to 20ms) and then sees the updated list, or fails closed if the lock is still held. It never inserts from a stale snapshot.

## Found, not fixed

`allowMemory` is still an unsynchronised read-modify-write on the in-process array. It is single-process only and was left as-is.

STATUS: DONE
