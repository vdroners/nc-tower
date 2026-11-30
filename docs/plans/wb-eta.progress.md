# wb-eta progress
STARTED 2026-11-30T11:05:00Z  CAP 80
- [x] WBE-1 — done — tools/workboard/eta.py + tests/test_eta.py — eb9804d — turns≈6
- [x] WBE-2 — done — docs/plans/wb-eta.progress.md — eb9804d — turns≈7
- [x] FIX-1 — done — non-finite epoch/rounding/queue-order fixes — 5b10b75 — turns≈10
## Found, not fixed
- tools/workboard/tests/ has no `__init__.py`, so `unittest discover` fails with "Start directory is not importable"; each suite must be run as `python3 -m unittest tools/workboard/tests/<file>.py`.
- build_eta docs: spec leaves "attempt_started_at after the first commit" ambiguous only in prose; code ignores it (tested).
STATUS: DONE