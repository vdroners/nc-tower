# alf28-turoutes progress
STARTED 2026-12-01T21:15:00+00:00  CAP 80
- [x] RT-1 — done — 7ebbb60 — turns≈12
- [x] RT-2 — done — 7ebbb60 — turns≈12
## Found, not fixed
- sidecar/test_parity.py:189 test_real_mount_keeps_usage — free_b race on live disk (354685927424 != 354686431232) in merge-test output; outside RT-1/RT-2 scope, not touched
- tools/workboard/routes.py:368 _segment — free providers fold their cap into used_text ("800/1000 left", "N today") while paid routes get used/limit, so the strip renders the two kinds with different shapes; noted, not changed, since the strip contract only fixes the paid form
## Traps applied
- T-a (missing input -> unknown, never 0; applies to used/limit, runs_today and lane counts), T-b (epochs -> PT with label; a missing timestamp never borrows `now`), T-c (pure, no file writes), T-d (no network/subprocess/clock reads; `now` passed in), E14-E17 (stale readings flagged and never shown as current; unknown states fail closed with a visible reason; warn/stale/crit stay visible on the phone strip)
STATUS: DONE