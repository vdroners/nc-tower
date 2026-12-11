# wp-d1 progress: WP-D1 Free-route block

Branch `feat/wp-d1` from `main 46217ae`. Builder cc (sonnet). No push.

- [x] `freetier.tiers/cascade/timeouts/resets/queue` (key absent when the source file is missing)
- [x] `freetier.testing[]`, `freetier.summary`, `freetier.ladder` (new `tools/workboard/freetier_testing.py`, ~330 lines; collect.py wiring ~65 lines, under the 500-line split limit, no WP-D1b needed)
- [x] F6 lane to job fix
- [x] Tests: `tests/test_freetier_testing.py` (18 cases, all spec cases)
- [x] Commit: see `git log feat/wp-d1` (sha filled in by the final commit message line below)

## F6 cause (confirmed in code and against live data, read-only)
The reported guess (new ftq job naming) is **wrong**. `freetier._running` maps `run.lane` + `run.kind` in (build, gate) correctly: on the live queue it returns 3 lanes. The real cause: `~/claw/freetier/queue.json` is 3.0 MB and `collect._load_ft_json` rejects files over `_FT_MAX_BYTES` (2 MiB), so the queue loaded as `None`, became `{}`, and every lane showed idle with `job: null`. Fix: `collect._load_ft_queue` has its own 16 MiB cap and caches a slim copy (`freetier_testing.slim_queue`: no bodies, history or notes; merged/done rows keep id and state only). Live smoke after the fix: `slots.free_lanes_running = 3`, `summary.active = 3`. Regression test: `test_queue_over_two_mib_still_maps_lane_to_job`.

## Rules and decisions
- Rules mirror `model_tank.py`: TIER_WINDOW 10, 2 consecutive fails then 12 h timeout, a failed probe goes straight back to timeout (so `to_timeout=1` while probe-pending), 3rd timeout in 7 days disables, probation lifted at consec_ok >= 5.
- `jobs_done` = tier row `jobs`; lanes only in `test-queue.order` report 0 of 10.
- `testing[]` state priority: disabled > timeout > probe_pending > probation > testing. Capped at 40 rows.
- Ladder handoffs come from the last 20 cascade rows only (wait vs handoff and reason preserved). `to` is the next different lane for that job, else the job's current lane. No cascade file gives empty handoffs.
- Sanitizer entries for the new blocks are WP-D5: `sanitize_workboard` currently drops them, so the tests check the collector output before sanitizing.

## Found, not fixed - needs Alfred
- `fasttest` refuses this repo ("not an nc-gcs checkout"), so `fasttest` and `fasttest --full` could not run. Substituted: `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` -> `Ran 578 tests ... OK`. `cmp.sh` not run (not present for this repo as far as I found). Alfred should run the real merge test and gitleaks.
- No ruling items in this brief were left open.

## Known traps
16 (shared-file cache: new cache namespace `ftq-slim`, slim copy only), 27 (no open ruling items), 30 (proof above; file copied to ~/claude-jobs and compared), 33 (scratch via mkdtemp, nothing deleted). Traps 28/29/31/32/34-40 are seat/lock/record traps and do not touch this read-only collector slice. WT-1/2/7/10/12: bounded reads (16 MiB cap, 64 KB jsonl tail, caps per block), read-only, scrubbed free text, tests are unittest on fixtures.
