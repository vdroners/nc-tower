# wb-ft3-hook progress

STARTED 2026-11-30T16:33:38-08:00

Branch: feat/wb-ft3-hook. Push: no. Schema stays 1.

- [x] FT3-1 — hook `freetier` into `tools/workboard/collect.py` — done — 04929aa
- [ ] FT3-2 — this progress file — in progress

After the schema-1 dict is built (providers and ledger already included), `collect_board` calls `tools.workboard.freetier.build_freetier(...)` and stores the result on `board["freetier"]` before `sanitize_workboard`.

Host files, all under `Config.home` / `Config.jobs_dir` (tests point those at a temp HOME):

- lanes: `~/claw/freetier/lanes.json`
- queue: `~/claw/freetier/queue.json`
- cooldown: `~/claw/freetier/state/cooldown.json`
- or-quota: `~/claw/freetier/state/or-quota.json`
- lane-day: `~/claw/freetier/state/lane-day.json`
- grades: `~/claude-jobs/freetier-grades.csv` (csv rows)
- catalog: `~/claw/freetier/state/catalog.json` when present
- digest: newest `~/claude-jobs/freetier/digests/digest-*.md`

A missing file becomes an empty default and `freetier` is still written. A missing lane-day passes `None`, so `day_used` stays null. The digest value is only the "One-line for Sarge" line, with `at` taken from the `digest-YYYYMMDD-HHMM` filename. When that heading is absent, the hook uses a `status=digest` key=value summary from the digest file or from the matching done.log row already in memory. The rest of the digest is not copied.

Paths that resolve into `~/.secrets`, `~/.openclaw`, `~/.grok`, env files, or prompt files are not opened. JSON reads cap at 2MB and the digest read is the last 64KB. On any exception from the freetier call, collect logs `freetier skipped (<type>)` on stderr and writes the board without the key.

`tools/workboard/freetier.py` was not changed. Vue, sidecar, C2, D1, E, and F were not changed. No Dockerfile, compose file, `.env`, or `info.xml` was edited.

## Files

| File | Commit |
|---|---|
| `tools/workboard/collect.py` | 04929aa |
| `tools/workboard/tests/test_collect.py` | 04929aa |
| `tools/workboard/tests/test_collect_freetier.py` | 04929aa |
| `docs/plans/wb-ft3-hook.progress.md` | this commit |

## Tests

```
python3 -m unittest tools/workboard/tests/test_collect_freetier.py tools/workboard/tests/test_freetier.py tools/workboard/tests/test_collect.py
Ran 30 tests, OK
```

`test_collect_freetier.py` re-runs the four hook cases that live on `CollectorTest`. The required command is that file plus `test_freetier.py`. The full collector file was run in the same process so the schema key set stays green with `freetier` present.

## Deviations

- `test_collect.py` already existed, so the cases were added there. `test_collect_freetier.py` is a thin re-run of those cases so the unittest path named in the job exists.
- Digest `at` is the filename stamp for a one-line, or the done.log timestamp for a `status=digest` summary. The digest heading clock is not copied.
- An input over 2MB is treated as missing for that field. The collect run still writes `freetier` from the other files.

## UI

No UI change. After the collector runs, `workboard.json` includes `freetier`. The Work view Free lanes section reads that object. No new control sends a command.

## Found, not fixed

- none

STATUS: IN PROGRESS
