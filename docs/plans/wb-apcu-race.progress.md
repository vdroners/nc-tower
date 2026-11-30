# wb-apcu-race progress
STARTED 2026-11-30T12:31:00-08:00  CAP 80
- [x] APCU-1 — done — pending-commit — lock/CAS around prune+insert, fail-closed, test seam + tests
- [x] APCU-2 — done — pending-commit — this file
## Found, not fixed
- lib/Controller/TowerController.php:641 allowMemory still does an unsynchronised read-modify-write on the in-process store; single-process only, left as-is per scope.
STATUS: IN_PROGRESS