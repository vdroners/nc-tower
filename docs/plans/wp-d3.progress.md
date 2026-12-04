# wp-d3 progress: WP-D3 `accounts[]`

Branch `feat/wp-d3` from `main 46217ae`. Builder cc (sonnet). Push: NO.

## Checklist
- [x] `tools/workboard/accounts.py`: six accounts (p1, p2, codex, cursor, supergrok, free) from claude profiles, providers, pools, items, lock counts, approval files
- [x] Real usage `{pct, jobs, tokens, overage_usd}` and `cost` real keys separate from labelled `estimate_usd` (`estimate_label: "estimate"`)
- [x] Rate table `tools/workboard/rates.json` (checked in, `as_of`); missing rate gives `estimate_usd: null`
- [x] Concurrency `{used, max}` from live lock counts (p1 1, p2 1, codex 1, cursor 5; supergrok/free max null)
- [x] Overage `{capable, state, until, remaining_s}`; p1 hard-coded `capable: false, state: never` (file never read)
- [x] `collect.py` wiring (`_running_accounts`, `accounts` key)
- [x] Tests: `tests/test_accounts.py` (19), two cases in `tests/test_collect.py`

Commit: see `git log feat/wp-d3` (sha recorded in the final line below).

## Behaviour notes
- Cursor, Codex, SuperGrok windows: `pct: null, stale: true` when no source (cursor uses `cursor-pool` when fresh). Never 0.
- `cost.basis` is one of `api_equiv | estimate | free | unknown`.
- Overage fails closed: missing, malformed, symlinked, wrong-account, expired, or `until` more than 12 h out = `off`. `expiring` at 15 min or less remaining.
- Per-account real cost (`today_usd`, `week_usd`) sums item `cost_usd` by item account; `null` when none. `overage_usd` is always `null` for now: no provider reports it, and it is never inferred.
- Estimate is `null` if any of today's tokened items lacks a rate (no partial sum that looks complete).
- The `ledger` block is global only (no per-account split), so per-account figures come from items instead.

## Found, not fixed — needs Alfred
- **Rate table figures are my list-price placeholders** (Claude opus/sonnet/haiku only; Codex, Cursor, Grok absent so their estimate is null). Sarge/Alfred should confirm values before U3 shows them. Not a required-item gap.
- **WT-1 sanitizer:** `sanitize_workboard` drops unknown keys, and D5 owns the sidecar sanitizer. So `collect_board` attaches `accounts` after `sanitize_workboard`. The block holds only fixed labels, numbers and ISO times. D5 must add the sidecar sanitizer for `accounts[]` or the sidecar will still drop it.
- `fasttest` refuses this worktree ("not an nc-gcs checkout"), as the brief warned. I used unittest directly. No PHP or Vue files changed, so vitest was not run.

## Known traps
- WT-1: block attached after the allowlist sanitizer, handoff to D5 noted above, test asserts key present.
- WT-2: collector wraps the build in try/except; a missing source gives null/stale values, never an exception.
- WT-12: tests use inline fixtures plus the real checked-in rate table; no live data.
- WT-15 / 15: estimate and real in separate keys, labelled `estimate`; missing real is null; p1 never has a control state.
- 16: unknown is null, never 0; overage fails closed.
- 27: every required item implemented. 29/40: not applicable (no write path; read-only). 30: proof below.

## Proof
`python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"`: Ran 581 tests, OK.
`python3 -m unittest discover -s sidecar -p "test_*.py"`: Ran 163 tests, OK.
`fasttest --full`: refused, "not an nc-gcs checkout" (expected on Tower).

Commit: 9db22da
