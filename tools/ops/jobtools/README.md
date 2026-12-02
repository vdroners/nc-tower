# jobtools (Sarge-approved 2026-12-02, scripts only, no model use)

| tool | what | live copy |
|---|---|---|
| wakegate.py | triage before any webhook POST; watcher-owned jobs (Track A/C lists + `triage/watcher-owned/` markers) are AUTO/never_wake | ~/.local/bin/wakegate.py, called by `jobqueue finish` |
| gatehook.sh | shared pregate / findings.json / recheck / slice-name helpers | ~/.local/bin/gatehook.sh |
| auto-gate-merge.sh | pregate, then paid gate, then mergetest+gitleaks+merge | ~/.local/bin and ~/claude-jobs |
| poll_precheck.py | writes ~/claude-jobs/triage/POLL-<name>.json `{changed, summary}` | ~/.local/bin, systemd user timer every 5 min |
| slimbrief.py | per-slice brief; `jobprompt` defaults to `--slim` (`--full` opts out) | ~/.local/bin |
| pregate.py | gitleaks, bundle guard, eslint, fasttest before a paid gate; fail -> fix round | ~/.local/bin, hooked from watchers and ccjob/cursorjob/codexjob |
| recheck.py | narrow re-verify of a small confined fix; safety/gateway/seat/auth always full review | ~/.local/bin, hooked from the Track A fix loop |

`FTQ-PREGATE.staged.md` is the ftq daemon hook, **not applied** (daemon + an in-flight work job; leave resume to nvidia-580-post-reboot.service).
`systemd/` has the digest (9/13/17/21 PT) and poll-precheck timers.
Kill switch: `WAKEGATE_DISABLE=1` or `SKIP_PREGATE=1`. Tests: `python3 tests/test_jobtools.py`.
