# wb-ft4-js progress

STARTED 2026-11-30T15:40:00-08:00

Branch: feat/wb-ft4-js. Push: no. No Vue markup (that is FT5).

- [x] FT4-1 — header chips in `src/services/workboard.js` and tests — done — 190b941
- [x] FT4-2 — this progress file — done — 9fb241c

`headerInfo` now includes the free-tier chips, and `freetierInfo(board)` returns the same chip object. Both accept the raw board or the sidecar `{ok, data}` wrapper.

- `orRemaining` and `orLimit` are finite numbers from `freetier.or_remaining` and `freetier.or_limit`, or null. A boolean is not a number.
- `orText` is `OR 808/1000` when both numbers are present, and `OR —` when either is missing.
- `cooldownCount` counts `freetier.cooldowns` whose `remaining_s` is greater than 0. Zero, negative, and missing values do not count.
- `trialCount` is enabled lanes with `trial === true`.
- `laneTotal` is enabled lanes. A missing `enabled` key counts as on, matching ftq. `enabled: false` and `enabled: null` do not.
- `laneBusy` is lanes whose status is `building` or `reviewing` (trimmed, case-insensitive).
- `freeLine` is `Free 11/14 busy · OR 808/1000` when a freetier object is present. A missing freetier object uses `Free — · OR —` so it is not shown as a measured 0/0.
- Paid slots stay on `board.slots`. `freetier.paid_slots` and `paid_max` are not copied into `slotsText`.

A missing or non-object `freetier` does not throw.

## Files

No compose file, Dockerfile, `.env`, or `info.xml` was edited. Vue, the sidecar, collect.py, and C2/D1/E/F files were not changed.

| File | Commit |
|---|---|
| `src/services/workboard.js` | 190b941 |
| `src/__tests__/workboard.spec.js` | 190b941 |
| `docs/plans/wb-ft4-js.progress.md` | 9fb241c |

## Tests

`npx vitest run src/__tests__/workboard.spec.js`

This worktree has no `node_modules`. The same suite ran as vitest 3.2.7 from the main checkout (`NODE_PATH=/media/4TB/nc-tower/node_modules`). 71 tests, OK.

## Found, not fixed

- `laneBusy` follows status even when that lane is disabled, so a disabled lane left at `building` counts as busy and not in `laneTotal`. The collector does not emit that combination.

## UI

No UI change. FT5 draws the chips.

STATUS: DONE
