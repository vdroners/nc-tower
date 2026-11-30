# wb-apcu-race progress
STARTED 2026-11-30T12:31:00-08:00  CAP 80
- [x] APCU-1 — done — fix in source (allowApcu has lock around fetch/modify/store) — turns≈30
- [x] APCU-2 — done — progress file updated — turns≈32
- [x] VERIFY — done — PHP-free gate tests/workboard_apcu_race_gate.py passes (13/13) — turns≈35
## Found, not fixed
- lib/Controller/TowerController.php:747 allowMemory still does an unsynchronised read-modify-write on the in-process store; single-process only, left as-is per scope.
STATUS: DONE