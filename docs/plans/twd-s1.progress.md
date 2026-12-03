# TWD S1 progress

STATUS: IN_PROGRESS

| Item | Status | Commit |
| --- | --- | --- |
| 1. Claude profiles | done | 4fb7f20 |
| 2. Queues and pools | done | 05aceba |
| 3. Cost ledger | done | 0eec7b2 |
| 4. Needs Sarge | in_progress |  |
| 10. Provider health | pending | |

Item 1 regression on the base: `KeyError: 'five_hour'` (1 failed).
Item 1 verification: 702 Python tests passed. The installed fasttest targets the nc-gcs layout and rejects the NC Tower worktree.
Item 2 regression on the prior commit: the launcher manifest was absent (1 failed).
Item 2 verification: 704 Python tests passed. The affected collector and sanitizer tests also passed after moving text truncation after masking.
Item 3 regressions on the prior commit: Pacific ledger totals were missing and an empty ledger reported zero (2 failed).
Item 3 verification: 706 Python tests passed.
Item 4 regression on the prior commit: all seven source-derived fixture alerts were absent (1 failed).
Item 4 verification: 708 Python tests passed.
