# alf28-tureasons progress
STARTED 2026-12-02T10:12:00-08:00  CAP 80
- [ ] RS-1 — partial — none — left: add explicit too_large classification and regression test, then commit
- [ ] RS-2 — pending
## Found, not fixed
STATUS: IN_PROGRESS

Attempt 7 (model nvidia-trial/minimaxai/minimax-m3.1-flash): inherited implementation and 5 passing unit tests; found that the documented `too_large` row was asserted but not actually classified as `request_too_large`. Traps applied: E14, E15, E16, E17, T-a, T-b, T-c, T-d.
