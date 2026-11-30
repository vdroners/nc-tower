# wb-eta progress
STARTED 2026-11-30T11:05:00Z  CAP 80
- [x] WBE-1 — done — tools/workboard/eta.py + tests/test_eta.py — turns≈6
- [x] WBE-2 — done — docs/plans/wb-eta.progress.md — turns≈7
## Found, not fixed
- tools/workboard/tests/ has no `__init__.py`, so `unittest discover` fails with "Start directory is not importable"; each suite must be run as `python3 -m unittest tools/workboard/tests/<file>.py`.
STATUS: DONE