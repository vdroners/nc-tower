# wb-apcu-race progress
STARTED 2026-11-30T12:31:00-08:00  CAP 80
- [x] APCU-1 — done — 41baff2 — turns≈12
- [x] APCU-2 — done — 87174ad — turns≈14
- [x] VERIFY — done — php absent in sandbox; added PHP-free gate tests/workboard_apcu_race_gate.py + Makefile test wiring — turns≈20
## Found, not fixed
- lib/Controller/TowerController.php:641 allowMemory still does an unsynchronised read-modify-write on the in-process store; single-process only, left as-is per scope.
STATUS: DONE