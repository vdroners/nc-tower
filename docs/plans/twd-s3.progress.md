# TWD S3 progress

STATUS: DONE

| Item | Status | Commit |
| --- | --- | --- |
| Work view, Home tile, and mount coverage for audit items 1–11 | done | 929636a |
| 1.19.1 release and scrubbed board examples | done | c03b220 |


Work view and Home tile regression run on the base with the new mounts:

- Home showed `1 problem` from the failed item while the fixture had 2 open Needs Sarge entries.
- The Work view had no Claude p1 row, and the stale-board fixture had no profile status.
- Vitest result: 3 failed, 30 passed.

Item verification: 5 Vitest files, 126 passed. The collector and sidecar suite passed all 722 tests.
Targeted `fasttest` exited before collection because the installed runner expects an NC GCS checkout.


Release verification:

- Nextcloud metadata, the package manifest, and both root version entries in the lockfile agree on 1.19.1. The changelog has 11 fixes and all four scrubbed board examples parse as schema 1 JSON.
- `python3 -m pytest -q tools/workboard/tests sidecar` passed all 722 tests.
- Full NC Tower Vitest passed all 236 tests in 15 files, including the Work and Home mount suites. The Vite cache was isolated in a unique temporary directory.
- `fasttest --full /media/4TB/nc-tower-wt/tower-work-data` reported `EXIT=1` before collection because it requires the NC GCS checkout layout. Its `cmp.sh` reported 0 new failures and 11 NC GCS baseline entries absent from the rejected run. These counts do not describe NC Tower test results.
- The worktree and external progress files match byte for byte.

When the board has a Needs Sarge list, Home counts its open entries, including operational alerts. Older boards without the list retain item problem counts. The Work page polls at 15 seconds, while the collector timer stays at 30 seconds.

Known traps — T-a / E14–E17 preserve unknown and stale readings, including null costs and neutral stale provider dots. T-c keeps the UI on the sanitized read endpoint and uses fixtures for tests. The sidecar allowlist and masking remain in the read path. F19 / 19 exercise the mounted Work and Home components. 21 records the red mount tests above. 27 accounts for all 11 audit items and both local commits. 30 records the full-suite runner and comparison output, direct suite counts, and byte-for-byte progress verification. 32 runs the collector, sanitizer, and UI suites on the stacked S1–S3 branch. 33 uses a uniquely named temporary test directory.
