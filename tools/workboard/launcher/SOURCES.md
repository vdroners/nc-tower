# Launcher baseline sources

Verbatim copies of the live launchers at the time below. Later commits
diff against this baseline. sha256 is of the live file at copy time.
`~/.local/bin/clawjob` is a symlink to `~/claw/bin/clawjob`; the copy is
the target file.

Copy time: 2026-12-02 10:10 PT (America/Los_Angeles, PST), re-synced from the live files (ALF-36 loose ends). First baseline 2026-11-29 19:42:31 PT.

| Repo file | Live path | sha256 |
| --- | --- | --- |
| `tools/workboard/launcher/grokjob` | `~/.local/bin/grokjob` | `c95cefd85f8c58afed040dd501164ba70ca95eb094619a34f3e7fa761d040582` |
| `tools/workboard/launcher/ccjob` | `~/.local/bin/ccjob` | `4a82d5feec6cda374a2d5653fb0af4f8ebf16e75ccb9263adbea956f281df83d` |
| `tools/workboard/launcher/cursorjob` | `~/.local/bin/cursorjob` | `31a530d5a5f5e726cc26da6def771bb7626b05095215bcb23cf508e883a0a736` |
| `tools/workboard/launcher/joblock.sh` | `~/.local/bin/joblock.sh` | `d557264dc03a09baeb087036b8430d3549bbdbf63a6eb10337c22253db9717b1` |
| `tools/workboard/launcher/clawjob` | `~/claw/bin/clawjob` | `1320e1b4752e8dab5e7a2e541aea355ef6901cc9be3f734d5061af73fbc4da86` |
| `tools/workboard/launcher/launch-fu.sh` | `~/claude-jobs/launch-fu.sh` | `869163895c5d27f296481b702abfc0be80b70a0a0f04a3b407b172f73be1c3b4` |
| `tools/workboard/launcher/chain-w3.sh` | `~/claude-jobs/reviews/chain-w3.sh` | `e5fe28a4b48980e64f8e550025cc3706cee45e55032fc9fa152766de007ef050` |

## Tracked, not installed

These copies are in the repo so the launcher tests and a rebuild have them. `install.sh` does not
write them, so a reinstall cannot change the live files. `ccguard.py` is the strict version: the
usage-guard overrides are not in the file (they are set per run), and the live file is never
overwritten from here. Do not put a secret, a token or a webhook URL in any of them.

- `ccprofile.py` from `~/.local/bin/ccprofile.py` (Claude profile picker and launch gate)
- `ccguard.py` from `~/.local/bin/ccguard.py` (in-job usage guard)
- `ccusage.py` from `~/.local/bin/ccusage.py` (usage.csv line)
- `codexjob` from `~/.local/bin/codexjob` (Codex launcher)
- `jobqueue` from `~/.local/bin/jobqueue` (queue, notify files, webhook post; webhook credentials come from `~/.config/jobqueue/webhook.env`, not from the repo)
- `jobprompt` from `~/.local/bin/jobprompt` (slim briefs are the default; `--full` opts out)
- `wakegate.py` from `~/.local/bin/wakegate.py` (local triage before a webhook POST; watcher-owned jobs are AUTO)
- `gatehook.sh` from `~/.local/bin/gatehook.sh` (pregate / findings.json / recheck helpers)
- `auto-gate-merge.sh` from `~/.local/bin/auto-gate-merge.sh` (pregate, then paid gate, then mergetest)
- `pregate.py` from `~/.local/bin/pregate.py` (cheap checks before a paid gate)
- `recheck.py` from `~/.local/bin/recheck.py` (narrow re-check after a small fix)
- `slimbrief.py` from `~/.local/bin/slimbrief.py` (per-slice brief renderer)
- `poll_precheck.py` from `~/.local/bin/poll_precheck.py` (polling-routine state hash)
