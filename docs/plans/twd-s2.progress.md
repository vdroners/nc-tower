# TWD S2 progress

STATUS: DONE

| Item | Status | Commit |
| --- | --- | --- |
| 5. Slots and free-tier pause | done | 82c4180 |
| 6. Claude job identity | done | 0e8085b |
| 7. Item usage and review verdicts | done | 4f316e6 |
| 8. Builder labels and inference | done | a8d564a |
| 9. Stage and activity | done | 9fcedb5 |
| 11. Free-tier digest and daemon | done | 9a9721c |

Item 5 baseline: 1 failed, missing slot classes. Verification: 712 Python tests passed. fasttest rejected the NC Tower worktree layout.

Item 6 baseline: 1 failed, phantom p2:mdu-s2 identity. Verification: 714 Python tests passed.

Item 7 baseline: 1 failed, missing family. Verification: 716 Python tests passed. Item cost uses the newest run, with legacy completion evidence where available. Ledger totals still include distinct attempts.

Item 8 baseline: 1 failed, missing and misattributed builder labels. Verification: 717 Python tests passed on retry after the live-mount free-space assertion changed between reads.

Item 9 baseline: 2 failed, merged branch remained verifying and live activity was a placeholder. Verification: 720 Python tests passed, including temporary Git ancestry and folded-credential fixtures.

Item 11 baseline: 1 failed, no digest from state. Verification: 722 Python tests passed. The daemon state can supply a timestamp with an unknown summary. The launcher still writes markdown under the legacy free-tier digest directory, which remains a report source.

Final verification from the NC Tower worktree:

- `python3 -m pytest -q tools/workboard/tests sidecar` — 722 passed.
- Work view Vitest — 1 file, 17 passed.
- Full NC Tower Vitest — 15 files, 232 passed. The test config kept the Vite cache in a temporary directory and loaded the existing compiler from the worktree's shared dependencies.
- `fasttest --full` — EXIT=1 before collecting tests. The installed runner expects the NC GCS checkout layout. `cmp.sh` reported 0 new entries and 11 NC GCS baseline entries absent from the rejected run. No NC Tower counts came from that comparison.
- The worktree and external progress copies match byte for byte.

Collector decisions:

- The header counts live paid builders. Paid slot occupancy also includes paid reviews and merge tests.
- Item cost comes from the newest run, with legacy completion evidence where available. Review reports expose a normalized verdict and its age.
- The daemon digest state can carry only a timestamp. A missing summary, PID, token count, or cost stays null.

Known traps — T-a / E14–E17 preserve unknown and stale readings. T-c reads operational sources without modifying them and uses temporary fixtures. Secret masking covers the new text fields, including wrapped credential fragments in log tails. F19 / 19 use the Work view mount suite for compatibility. 21 records the fixture failures before implementation. 27 records each S2 item and local commit. 30 records the runner mismatch, comparison and NC Tower test counts and matches both progress copies. 32 applies when S3 supplies the corresponding UI integration. 33 uses a uniquely named temporary review directory.

## S3 board examples

Synthetic, scrubbed schema 1 excerpts showing slot accounting, item attribution, and free-lane status.

**Before S2**

```json
{
  "schema": 1,
  "slots": { "used": 3, "max": 3 },
  "items": [{ "id": "example-slice", "stage": "verifying", "model": null }],
  "freetier": { "lanes": [] }
}
```

**After S2, rendered by S3**

```json
{
  "schema": 1,
  "slots": { "used": 1, "max": 3, "builders_used": 1, "builders_max": 3, "reviews": 1, "merge_tests": 1, "free_lanes_running": 0, "paid_slots_used": 3 },
  "items": [{
    "id": "example-slice",
    "stage": "merge_test",
    "reason": "Waiting on the combined checks",
    "now": "Running Vitest",
    "builder_label": "Claude p2",
    "model": "opus",
    "family": "claude",
    "effort": "high",
    "account": "claude p2",
    "profile": "p2",
    "cost_usd": 1.27,
    "tokens": { "in": 12000, "out": 480 },
    "verdict": "PASS",
    "review_age_s": 120
  }],
  "freetier": {
    "paused": true,
    "lanes": [],
    "daemon": { "alive": false, "pid_alive": false, "since": "2026-12-02T18:00:00-08:00" },
    "digest": { "at": "2026-12-02T19:00:00-08:00", "line": null }
  }
}
```
