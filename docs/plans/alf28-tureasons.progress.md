# alf28-tureasons progress
STARTED 2026-12-01T15:11:00-08:00  CAP 80
- [x] RS-1 — done — 7d34f57, cb5351f — turns≈5 (attempt 4 re-verified + hardened)
- [x] RS-2 — done — 771fabf, cb5351f — turns≈6
## Found, not fixed
- (none)
STATUS: DONE

Traps: KNOWN-TRAPS.md unreadable from sandbox (outside job dir); applied traps from the job body — E14, E15, E16, E17, T-a (missing ts -> "age unknown", never 0/ok), T-c (pure module, no file writes), T-d (no clock reads, `now` passed in). T-b noted: module consumes epoch seconds only; PT timestamp parsing/labeling is the caller's/UI's concern.

Attempt 4 delta (hardening over HEAD cb5351f): `classify()` scanned only `outcome`/`reason` for denied_exec while every other cause scanned all fields, so a `status`/`note`-only "denied_exec" row fell through to "unknown" and had to be triaged by hand. Now denied_exec uses the same full-field scan as the rest; 4 new realistic cases added to the existing test (429 note, denied_execs reason, status-only denied_exec, note-only context_overflow). Tests: 5/5 green.