# wb-ft2 sidecar progress

STARTED 2026-11-30T23:28:52Z

Branch: feat/wb-ft2-sidec. Push: no. Schema stays 1.

- [x] FT2-1 — `_sanitize_freetier` on `sanitize_workboard` — done — 4435a27
- [x] FT2-2 — freetier cases in `sidecar/test_workboard.py` — done — bca62f4
- [x] FT2-3 — this progress file — done — cf85e28

`load_workboard` already passes the raw board through `sanitize_workboard`, so a missing `freetier` object still loads and an optional `freetier` object is allowlisted there. Unknown keys are dropped. Wrong types are dropped. Lists cap at 500. Strings use the existing board secret mask.

## Files

No compose file, Dockerfile, `.env`, or `info.xml` was edited. Vue, collect.py, C2, D1, E, F, and `tools/workboard/freetier.py` were not changed.

| File | Commit |
|---|---|
| `sidecar/workboard.py` | 4435a27 |
| `sidecar/test_workboard.py` | bca62f4 |
| `docs/plans/wb-ft2-sidec.progress.md` | cf85e28 |

## Tests

From `sidecar/`: `python3 -m unittest test_workboard.py` — Ran 83 tests, OK (78 before these cases, 5 new).

## Found, not fixed

(none)

STATUS: DONE
