# wb-a1-scrub progress
STARTED 2026-11-30T01:12:00-08:00  CAP 80
- [x] A1-1 — done — 7ae66f9 — turns≈3
- [x] A1-2 — done — 7ae66f9 — turns≈3
- [x] A1-3 — done — 180dd15 — turns≈1
- [x] A1F-1 — done — df098ae — turns≈5
- [x] A1F-2 — done — df098ae — turns≈5
- [x] A1F-3 — done — 7cbef8c — turns≈1
feat/wb-a1-scrub · Base: main b298b2b

## Found, not fixed
(none)

## Report

### A1-1 & A1-2 (commit 7ae66f9)
Added `tools/workboard/scrub.py` and `tools/workboard/tests/test_scrub.py`.
Tests: `python3 -m unittest tools.workboard.tests.test_scrub` — 10 tests passed.

### A1-3 (commit 180dd15)
Updated progress file with commit hash and DONE status.
No code changes.

### Fix Round 1 (commit df098ae)
Fixed all gate findings from reviews/wb-a1-scrub.c1.md:
- Finding 1: URL userinfo regex fixed — hosts starting with 's' now masked, second URLs on same line handled, user-only userinfo masked.
- Finding 2: 8a lookarounds no longer treat `-` and `_` as blockers; test updated.
- Finding 3: Opaque runs overlap resolved (round 1 kept the longest span; round 2 replaced this with an interval merge of overlapping/touching spans, one `[MASKED]` per merged span).
- Finding 4: 8b skips repo-like paths (2+ `/` and no `+` or `=`); spec paths preserved.
- Finding 5: User-only userinfo (`scheme://user@host`) now masked.
- Finding 6: Test fixture for 8c updated to 34 chars with uppercase, digit, `-`, `_`.
- Finding 7: Newlines collapsed before masking; split `sk-` and `Bearer` secrets fully masked.
- Finding 8: Function annotation fixed to `text: str` -> `str | None`.
- Finding 11: Module docstring made raw string to silence SyntaxWarning.

Tests: `python3 -m unittest tools.workboard.tests.test_scrub` — 11 tests passed.
Syntax check: `python3 -W error::SyntaxWarning -c "import sys; sys.path.insert(0,'tools/workboard'); import scrub"` — passes.

STATUS: DONE

## Fix round 2

Gate c2 FIX NEEDED. Built on `feat/wb-a1-scrub` from `77f3b24`.

- [x] A1F2-1 — done — 21a2a2b — turns≈8
- [x] A1F2-2 — done — 075c6cc — turns≈5
- [x] A1F2-3 — done — 8896909 — turns≈4

### A1F2-1 (commit 21a2a2b)
`tools/workboard/scrub.py`:
- `_resolve_overlapping_spans` interval-merges spans sorted by start. If the next span overlaps or touches (`start <= cur_end`), `cur_end = max(cur_end, end)`; otherwise the current union is emitted. One `[MASKED]` replaces each merged union.
- URL userinfo allows one optional space at each folded point inside `user:pass@host` (inside the password, before `@`, after `@`). The host group stops at `@`, so a password that contains `@` stays inside the masked userinfo.
- Split key prefixes and `Bearer` absorb a following single-space chunk only when that chunk is at least 4 characters of the key class and contains a digit or an uppercase letter. Words such as `please` and `now` stay.

### A1F2-2 (commit 075c6cc)
Regression asserts in `tools/workboard/tests/test_scrub.py` for every required probe. The 8c fixture is the 34-character literal `AbCdEfGhIjKlMnOpQrStUvWxYz012345-_` checked with `assertEqual(len(x), 34)`.

### Known limit
`Calling sk-ABC\nDEFGHIJKLMNOP now` stays `Calling sk-ABC DEFGHIJKLMNOP now`. The `sk-` absorber requires 4 characters after the prefix before it takes a continuation chunk, and `ABC` has 3. Not changed.

### Tests
- `python3 -m unittest tools/workboard/tests/test_scrub.py` — 14 passed, 0 failed
- `python3 -m unittest discover -s tools/workboard/launcher/tests -p "test_runrecord.py"` — 15 passed, 0 failed

No new failing names. The scrub suite was 11 tests before this round.

### A1F2-3 (commit 8896909)
Progress section for fix round 2: commits, test commands, counts, and the known limit.

## Found, not fixed
(none)

STATUS: DONE

## Fix round 3

Gate c3 FIX NEEDED. Built on `feat/wb-a1-scrub` from `e726138`.

- [x] A1F3-1 — done — 8840465 — turns≈8
- [x] A1F3-2 — done — 8840465 — turns≈8
- [x] A1F3-3 — done — 8840465 — turns≈8

### A1F3-1 (commit 8840465)
`tools/workboard/scrub.py`:
- Key prefixes (`sk-`, `xai-`, `gh[po]_`, `AIza`, `nvapi-`) at word boundary (start or after non-alphanumeric, not `-` or `_`) now start a secret regardless of how short the first chunk is.
- The prefix plus ALL directly joined key-class characters `[A-Za-z0-9+/=_-]` are masked unconditionally.
- Each following single-space-separated chunk (4+ key-class chars with digit/uppercase) is absorbed into the mask.
- Main patterns now have `(?<![A-Za-z0-9_-])` lookbehind so `sk-` inside kebab words like `task-sk-board` survives.

### A1F3-2 (commit 8840465)
Regression asserts in `tools/workboard/tests/test_scrub.py`:
- `test_fix_round3_short_prefix_and_tails`: 8 cases covering short folded prefixes, `/` and `+` tails, all prefix types.
- `test_fix_round3_word_boundary`: 2 cases for kebab-word `sk-` and `please` word after key.

### A1F3-3 (commit 8840465)
Progress section for fix round 3.

### Tests
```
python3 -m unittest tools.workboard.tests.test_scrub -v
python3 -m unittest discover -s tools/workboard/launcher/tests -p "test_runrecord.py" -v
```
Both suites: 16 + 15 = 31 tests passed, 0 failed.

No new failing names. The scrub suite was 14 tests before this round.

## Found, not fixed
(none)

STATUS: DONE
