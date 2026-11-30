# wb-unit-paths progress
STARTED 2026-11-30T20:31:00Z  CAP 80
- [x] PATH-1 parameterized units + install notes — done — wb-unit-paths-parameterize — turns≈24
- [x] PATH-2 progress file docs/plans/wb-unit-paths.progress.md — done — wb-unit-paths-parameterize — turns≈24
## Found, not fixed
- tools/workboard/runner.py:4-11 DEFAULT_COMMANDS_DIR/DEFAULT_BOARD_PATH/DEFAULT_ARMED_SCRIPT/DEFAULT_FU_RUNNER stay hard-coded estate paths (out of scope: runner.py behavior frozen)
- tools/workboard/launcher/tests/test_install.sh:11 BASE=efaa7c1 pin breaks the suite in a fresh standalone clone (commit absent); sandbox /tmp also needs TMPDIR (test now honors it)
STATUS: DONE
