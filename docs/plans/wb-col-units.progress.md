# wb-col-units progress

STARTED 2026-11-30T16:35:00-08:00  CAP 80

- [x] UNITS — user systemd unit copies — done — 9a7daa0
- [x] INSTALL — `make workboard-install` dry-run / `APPLY=1` — done — fbca19f
- [x] TEST — `tools/workboard/tests/test_workboard_install.sh` — done — fbca19f
- [x] PROGRESS — this file

## Report

Collector install units only. `tools/workboard/collect.py` was not edited.

| File | Commit |
|---|---|
| `tools/workboard/systemd/nc-tower-workboard.service` | 9a7daa0 |
| `tools/workboard/systemd/nc-tower-workboard.timer` | 9a7daa0 |
| `tools/workboard/install-collect.sh` | fbca19f |
| `Makefile` (`workboard-install`, `workboard-install-dry-run`) | fbca19f |
| `tools/workboard/tests/test_workboard_install.sh` | fbca19f |

The timer is `OnBootSec=60`, `OnUnitActiveSec=30s`, `AccuracySec=5s`. The service is `User=vdroners`, `Nice=10`, `IOSchedulingClass=idle`, and `ExecStart=%h/.local/bin/workboard-collect`. `%h` is the unit user's home. The checkout is written at install time to `~/.config/workboard/collect.env` (`PYTHONPATH`, `WORKBOARD_BOARD_PATH`). The lab default board is `/media/4TB/ops/state/workboard.json`. The committed units do not name `/media/4TB/nc-tower`.

`make workboard-install` is a dry-run. `make workboard-install APPLY=1` copies the script and the units into `~/.local/bin` and `~/.config/systemd/user/`, writes the env file, and daemon-reloads. It does not enable or start the timer.

## Tests

`bash tools/workboard/tests/test_workboard_install.sh` — ok.

The test dry-runs against the login home and checks those paths are unchanged. Apply uses `INSTALL_HOME` under `/tmp`. One apply skips the user manager because the home is not the login home. `APPLY=1` reloads through a stub that accepts only `--user daemon-reload`. No live `systemctl --user` on vdroners.

`systemd-analyze verify` of the committed units reports that `/home/vdroners/.local/bin/workboard-collect` is missing. That file is not installed in this job.

## Found, not fixed

- none

STATUS: DONE
