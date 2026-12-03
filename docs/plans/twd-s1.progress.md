# TWD S1 progress

STATUS: DONE

| Item | Status | Commit |
| --- | --- | --- |
| 1. Claude profiles | done | 4fb7f20 |
| 2. Queues and pools | done | 05aceba |
| 3. Cost ledger | done | 0eec7b2 |
| 4. Needs Sarge | done | 4be883d |
| 10. Provider health | done | 77195b7 |

Item 1 regression on the base: `KeyError: 'five_hour'` (1 failed).
Item 1 verification: 702 Python tests passed. The installed fasttest targets the nc-gcs layout and rejects the NC Tower worktree.
Item 2 regression on the prior commit: the launcher manifest was absent (1 failed).
Item 2 verification: 704 Python tests passed. The affected collector and sanitizer tests also passed after moving text truncation after masking.
Item 3 regressions on the prior commit: Pacific ledger totals were missing and an empty ledger reported zero (2 failed).
Item 3 verification: 706 Python tests passed.
Item 4 regression on the prior commit: all seven source-derived fixture alerts were absent (1 failed).
Item 4 verification: 708 Python tests passed.
Item 10 regression on the prior commit: all five paid provider rows were absent and both legacy IDs appeared (1 failed).
Item 10 verification: 710 Python tests passed. The prior run had one transient failure in the unchanged live-mount free-space assertion.

Final verification from the NC Tower worktree:

- `python3 -m pytest -q tools/workboard/tests sidecar` — 710 passed.
- Work view Vitest — 1 file, 17 passed.
- Full NC Tower Vitest — 15 files, 232 passed. The Vite cache was isolated in a temporary directory.
- `fasttest --full` — EXIT=1 before running suites because the installed runner requires an NC GCS checkout. Its `cmp.sh` reported zero new entries and 11 NC GCS baseline entries absent from that rejected run. The comparison provides no applicable NC Tower counts.
- The committed progress file and the external progress copy were verified with `cmp`.

Collector decisions:

- Claude's top-level reading uses the highest fresh utilization for each window and carries the reset from that same reading. The fallback handles the launcher’s rate-limit events. A stale override gives way to probe data.
- The CSV and run ledger reconciles same-job Claude completions within five minutes, preserves distinct retries, and gives a recorded run cost precedence over the CSV estimate.
- Legacy chain runs contribute only when a real provider is attributable. Claude records without profile evidence are omitted from per-profile counts.
- S1 supplies the schema 1 alert and provider fields for the later Work view integration.

Known traps — T-a / E14–E17 use nulls, staleness, and partial coverage for unknown data. T-c uses read-only source access and temporary fixture files. Secret masking applies on every new string field. F19 / 19 use the existing Work view mount suite for compatibility. 21 records each fixture regression before implementation. 27 records every slice item and commit. 30 records the full-suite runner mismatch, the direct NC Tower counts, and matching progress files. 32 applies to the later stacked-slice check. 33 uses a uniquely named temporary verification directory.

## S3 board examples

Synthetic, scrubbed excerpts from the schema 1 contract. The Work view still reads the earlier aggregate Claude usage shape. Fields omitted from an excerpt can still appear in the full board.

**Before S1**

```json
{
  "schema": 1,
  "claude": { "five_hour": 0.2, "seven_day": 0.92, "age_s": 12 },
  "queues": [{ "id": "fu-queue", "remaining": 12 }],
  "needs_sarge": [{ "id": "q1", "type": "ask", "question": "Hold the next build?" }]
}
```

**After S1, rendered by S3**

```json
{
  "schema": 1,
  "claude": {
    "five_hour": 0.2,
    "seven_day": 0.95,
    "profiles": {
      "p1": { "five_hour": 0.2, "seven_day": 0.95, "stale": false, "resets": { "five_hour": "2026-12-02T20:00:00-08:00", "seven_day": "2026-12-03T04:00:00-08:00" } },
      "p2": { "five_hour": null, "seven_day": null, "stale": true, "status": "unknown" }
    }
  },
  "queues": [{ "id": "fu-queue", "remaining": 12, "paused": false }],
  "pools": [
    { "id": "cursor-pool", "pct": 64, "stale": false },
    { "id": "composer-trial", "count": 0, "limit": 5 },
    { "id": "grok-paid-wait", "reason": "Usage balance exhausted" }
  ],
  "ledger": { "today_usd": 0, "week_usd": 12.43, "saved_usd": null, "partial": true },
  "providers": [
    { "id": "claude-p1", "state": "amber", "blocked_reason": "Claude usage gate is active.", "reset_at": "2026-12-02T20:00:00-08:00" },
    { "id": "claude-p2", "state": "stale" },
    { "id": "grok", "state": "amber", "blocked_reason": "Usage balance exhausted" },
    { "id": "codex", "runs": 1, "ok": 1, "state": "green" },
    { "id": "cursor", "runs": null, "ok": null, "state": "unknown" }
  ],
  "needs_sarge": [{ "id": "grok-paid-wait", "severity": "warn", "text": "Grok is waiting for paid usage.", "since": "2026-12-02T18:00:00-08:00" }]
}
```
