# wb-col-collect progress
STARTED 2026-11-30T15:06:44-08:00  CAP 80
- [x] COL-1 — done — 0fbfe72 — turns≈24
- [x] COL-2 — done — 50c7d86 — turns≈25

## Fix round (Grok, ft-wb-col-collect-grok)
`python3 -m unittest tools/workboard/tests/test_collect.py` failed on this host: `running_claw_jobs()` read live `/proc`, so a bad fixture picked up real claw jobs.
- [x] COL-3 — hermetic collect, stage facts, secret paths — 5fab7d9
## Found, not fixed
- none
STATUS: DONE
