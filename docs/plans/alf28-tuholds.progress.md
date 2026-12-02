# alf28-tuholds progress
STARTED 2026-12-01T16:14:00-08:00  CAP 80
- [x] TH-1 — done — <commit> — turns≈6
- [x] TH-2 — done — <commit> — turns≈6
- [ ] — pending
- [ ] — pending
## Known traps applied
- T-a: missing manifest/jobs treated as empty lists, never as "ok"/0 claims; ungrouped jobs returned explicitly.
- T-b: `now` passed in by caller, stored as `as_of`, never read from the clock inside the module.
- T-c: module is pure; no file reads/writes anywhere in holds.py.
- T-d: no network, no subprocess; stdlib only; `now` is a parameter.
- E14-E17: gate verdicts compared exactly (`pass`); non-pass jobs count in total but not ready; no warnings removed.
## Found, not fixed
- none
STATUS: DONE
