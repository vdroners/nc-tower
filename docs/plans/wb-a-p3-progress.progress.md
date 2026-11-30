# wb-a-p3-progress progress
Branch: feat/wb-a-p3-progress · Base: main b298b2b
STARTED 2026-11-30T03:42:00-08:00  CAP 80
- [x] AP3-1 — done — 462734a — turns≈3
- [x] AP3-2 — done — 462734a — turns≈2
- [x] AP3-3 — done — df7ca8d — turns≈1
- [x] AP3F-1 — done — 1a8e7f0 — turns≈5
- [x] AP3F-2 — done — 1a8e7f0 — turns≈2
- [x] AP3F-3 — done — f901096 — turns≈1
## Fix round 1
- Metadata on both formats: after the format is chosen, ALWAYS scan for STARTED ... CAP n, STATUS: X, Branch: ... (both shapes: Branch: \`x\` from \`y\` and Branch: x · Base: main y) and Builder: ..., for format A and format B alike. Test: a format A checklist with Branch: feat/wb-a-p3-progress · Base: main b298b2b and Builder: OpenClaw nvidia -> branch feat/wb-a-p3-progress, base b298b2b, builder OpenClaw nvidia; a format B table with a STARTED line -> started/cap set.
- Full-token commits only: split the row (or cell) on whitespace and the separators, and accept a token only when it fullmatches [0-9a-f]{7,40}. abc1234, abc1234. (abc1234) fix-abc1234 deadbeef. -> commit None. abc1234 alone -> commit.
- read_progress: read max_bytes BYTES (binary handle), then decode("utf-8", errors="replace"). Test: 40 em dashes (120 bytes) + a checklist row, max_bytes=100 -> no row.
- State only from the SECOND field: - [ ] S2 — left: tests — done — abc1234 -> state unknown (not done). - [x] with no state word -> done (unchanged).
- Table separator rows with spaces (| --- | --- | --- | --- |) are skipped. The ## Found stop matches the heading ## Found / ## Found, not fixed only, not ## Foundation.
- Progress file: add Branch: feat/wb-a-p3-progress · Base: main b298b2b, set the AP3-3 row to df7ca8d, append ## Fix round 1 with [x] AP3F-1..3 rows (real hashes), test command and counts.
## Fix round 2
- [x] AP3F2-1 — done — 9f1d550 — turns≈N
- [x] AP3F2-2 — done — d0f4e55 — turns≈N
- [x] AP3F2-3 — done — 39226a9 — turns≈N
- Test command: python3 -m unittest tools/workboard/tests/test_progress.py
- Tests: 50 passed, 0 failed
STATUS: DONE