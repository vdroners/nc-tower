# wp-d5 fix round 1 (gate rev-wp-d5.r1, FIX NEEDED)

Branch feat/wp-d5. Sonnet fix; next gate Codex. No push, no deploy.

## Done
- [x] F1 merge-up: merged local `main` (b33060b) into the branch (no rebase). One conflict, `sidecar/workboard.py` (not safety/gateway/seat). Kept the D5 spec sanitizers. `git merge-base --is-ancestor main HEAD` exits 0.
- [x] F2 sanitizers vs real collectors: pipeline and triage now use main's collector-shaped sanitizers (counts.total, in_flight, items with review metadata, digest rows ts/job/tool/status/level/reason/next). Push/deploy: map-shaped `repos`, `flags`, `blocked_since`, plus `last_run_age_s` (new `"m"` map spec). Accounts state enum adds green/amber/red/stale. Free-route timeouts gain `remaining_s` and `disabled`; resets gain `remaining_s`. Queue view now picks `counts`+`in_flight` (was invented `chains`). Fixture `_d5_board()` is collector-shaped and asserted.
- [x] F3 summary `running` includes stages gate, merge_test, verifying.
- [x] F4 queue view drops legacy `fu`, `queue`, `fu-queue` rows; full document unchanged.
- [x] F5 query validation at both entries. PHP passes every incoming param (minus `_route`, `requesttoken`) to the whitelist, so an unknown key is 400. Sidecar `validate_view_params` runs before the board is loaded (400 even when the board is unavailable); empty values kept (`parse_qs(keep_blank_values=True)`), repeated keys 400, out-of-view keys 400, limit > 500 is 400 not clamped.
- [x] F6 304 no longer sends Content-Length.

## Tests (TMPDIR=/media/4TB/tmp)
- `cd sidecar && python3 -m unittest discover -p "test_*.py"`: Ran 197, OK (a statvfs parity test flaked once on a live disk, passed on rerun).
- New: collector-shaped keep-fields test, TestWorkboardFixR1 (running stages, retired fu rows, 400 with missing board), HTTP tests (invalid query 400, no Content-Length on 304).
- `npx --no-install vitest run`: 16 files fail to load, `Cannot find package 'vue'` (worktree has no node_modules; never npm install). No JS changed in this round. 151 tests that load pass.
- PHP test updated (getParams source check, empty stage); still not run: no native php CLI.
- `fasttest --full` not invoked (refuses nc-tower checkouts; harness untouched). Tower-worktree equivalent is the unittest run above.

## Not fixed / needs Alfred
- PHP `WorkboardQueryWhitelistTest.php` and the controller change were never executed (no native PHP). Gate must run it where php exists.
- Retired queue ids `fu`, `queue`, `fu-queue` are matched on the sanitized queue row `id`.
