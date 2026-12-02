# alf28-g9 progress

Job: ALF-28 G9 tower-ship script (dry-run, never the ship target).
Worktree: /media/4TB/nc-tower-wt/alf28-g9
Branch: feat/alf28-g9
Push: NO

## Traps that apply

- 14 (E14): an empty or missing tag list is not a pass. Forbidden tag tokens still refuse.
- 15 (E15): dry-run does not claim tests, gitleaks, occ, or container ids are clean. Those words are written only after that read succeeded.
- 16 (E16): missing repo, date, version, gitleaks, safe check, docker, or container id fails closed with a visible reason.
- 17 (E17): keep `armed: not deployed` and the `!!!` id-change line. Do not drop them and do not auto-rollback.
- 33: do not `rm -rf /tmp/...`. Test dirs from `mkdtemp` are left in place. Gitleaks report files are removed with `rm -f` on the one temp file.
- T-a: a container inspect that is not a clean read is `unknown`, never 0 and never unchanged. A container that is not present is `absent`.
- T-b: `--date` is `YYYY-MM-DD`. When omitted, the shell computes it in `America/Los_Angeles` and labels it PT. The Makefile receives that date. The script does not insert a second changelog heading.
- T-c: backups default under `$HOME/claude-jobs/ship/backups` (override `--backup-dir`). The script does not write queue.json, done.log, lanes.json, or workboard.json.
- T-d: this job is a shell entry point. It does not add a pure module. The calendar day is passed into `make` as `DATE=`. Container ids are read from docker, not invented.

`/media/4TB/nc-gcs/scripts/ship/gcs-ship.sh` is not on the main tree. Guards are modeled on `/media/4TB/nc-gcs-wt/alf28-g1a/scripts/ship/gcs-ship.sh` and `/home/vdroners/claude-jobs/gcsmerge-1300.sh`.

No tower `scripts/assert-safe-to-rebuild.sh` exists. Apply requires `--safe-check` or that script, and refuses before any bump when neither is present. This job does not add an armed probe (that would be arm/flight work).

## Items

| item | status | commit |
| --- | --- | --- |
| 1. tower-ship.sh, shim tests, README, this progress file | done | recorded in ~/claude-jobs/ft-alf28-g9-grok.progress.md after the local commit |

## Tests

`python3 -m unittest discover -s scripts/ship/tests -p "test_*.py"` — 15 tests, OK (2026-12-01). Temp repo and PATH shims only. Not run against `/media/4TB/nc-tower` or live containers. `make deploy` and `git push` were not run on the live tree.

## Found, not fixed

- No tower armed-rebuild script. Apply fails closed until the operator passes `--safe-check` or adds `scripts/assert-safe-to-rebuild.sh`. Not added here.
- No safety, seat, auth, gateway, migration, arm, or flight code was edited.
