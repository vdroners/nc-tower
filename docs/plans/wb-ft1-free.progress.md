# wb-ft1-free progress
STARTED 2026-11-30T11:50:00-08:00  CAP 80
- [x] FT1-1 — done — c41fc3a — free-tier view-model and tests
- [x] FT1-2 — done — 53e255f — repo progress record
- [x] FT1-fix1 — done — TBD — sk- leak guard left boundary (freetier.py:39) + test
## Found, not fixed
- none
STATUS: DONE

## Report

### FT1-1 — view-model and tests (commit c41fc3a)
`tools/workboard/freetier.py` (new). Pure stdlib module. It never opens files,
env, prompts, or credentials. `build_freetier(lanes_cfg, queue, cooldown,
or_quota, lane_day, grades_rows, catalog, digest, now=None)` returns the
freetier object from the FT1 shape.

- Status, first match: disabled, cooldown, day-capped, reviewing (kind gate),
  building (kind build), idle. A missing `enabled` key means on, same as ftq.
  When one lane is both building and reviewing, the gate job is the row.
- Grade counts use every row (no time window). `gate_pass` is a gate outcome
  that starts with `PASS`. `gate_fix` is exactly `FIX NEEDED`.
- `or_floor` is `providers.openrouter.daily_floor` when that is an int, else 100.
  `paid_slots` stays null and `paused` stays false: this function is not given
  the paid-slot locks or the PAUSE file. `paid_max` is 3.
- Lane-day maps keyed by `YYYY-MM-DD` use the Pacific date of `now`. A flat
  map is today's counts. A missing `lane_day` leaves `day_used` null.
- Catalog `new` is used when it is a non-empty list; otherwise `added`.
  Each entry contributes `lane`, else `model`, else the string itself.
  `age_s` parses `catalog.at` (naive wall time is Pacific).
- Escalations are `paid_wait` and `paid_running`. Holds are `hold_ready`.
- Outgoing strings go through `scrub.scrub_line` (cap 140) when it imports.
  Otherwise whole-word drop of secret, password, token, apikey, authorization,
  then the same cap. A short or hyphen-glued `sk-` key is masked either way.
  A string the scrubber drops is omitted, so the raw text cannot appear.

`tools/workboard/tests/test_freetier.py` (new), 13 tests. Header matches
`test_percent.py`.

### Tests
```
python3 -m unittest tools/workboard/tests/test_freetier.py
13 tests, OK
```

### Deviations
- `paid_slots` is null and `paused` is false on every call. The plan's sample
  JSON shows a number and a real pause flag; those are host facts this pure
  function does not receive.
- Quota numbers accept an integer string (`"1000"`). A bool is not treated as 1.
- An escalation or hold whose id the scrubber drops is left out of the list.

### UI
No UI change. Sidecar, Vue, and collect.py were not touched.
