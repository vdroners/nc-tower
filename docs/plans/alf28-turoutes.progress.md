# alf28-turoutes progress
STARTED 2026-12-01T21:15:00+00:00  CAP 80
- [x] RT-1 — done — d0e74de — turns≈8
- [x] RT-2 — done — d0e74de — turns≈8
- [ ] — pending
- [ ] — pending
## Found, not fixed
- sidecar/test_parity.py:189 test_real_mount_keeps_usage — free_b race on live disk (354685927424 != 354686431232) in merge-test output; outside RT-1/RT-2 scope, not touched
## Traps applied
- T-a (missing input -> unknown, never 0), T-b (epochs -> PT with label), T-c (pure, no file writes), T-d (no network/subprocess/clock reads; `now` passed in), E14-E17 (stale readings flagged, never shown as current; warnings kept visible)
STATUS: DONE
