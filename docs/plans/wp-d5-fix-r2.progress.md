# wp-d5 fix round 2 (gate rev-wp-d5.r2, FIX NEEDED)

Branch feat/wp-d5. Sonnet high fix; next gate Codex. No push, no deploy.

## Done
- [x] F1 summary view now includes sanitized `triage.flags` (flags only, no digest), so an uncleared STOP/PUSHDEPLOY flag shows even with no failed job. `sidecar/workboard.py` (`slice_workboard`, summary branch).
- [x] F2 summary `needs_sarge` resolves closures by id BEFORE the 10-row cap: answer/withdraw events, rows carrying answer/answered_at/withdrawn_at/withdraw_reason/source~withdraw close their id; closing events are dropped; duplicate ids are dropped; legacy `fu-queue-stopped` is excluded. New `_open_needs_sarge` / `_closes_ask` (mirrors `closesQuestion` in `src/services/workboard.js`, limited to fields the sanitizer keeps).
- [x] F3 PHP: new `TowerController::workboardRepeatedKey()` checks the raw `QUERY_STRING` (decoded names, `[]` suffix stripped, `.`/space folded to `_` as PHP does) before the parsed map is whitelisted. `view=pipeline&view=summary` is now 400 at the public endpoint.
- [x] F4 whole-string matching: Python `_STAGE_PARAM.fullmatch`; PHP stage, limit/cursor and If-None-Match regexes use the `D` modifier. `stage=gate%0A` is 400 on both.

## Tests (TMPDIR=/media/4TB/tmp)
- New `TestWorkboardFixR2` (3 tests: triage flags with no failed job, closures resolved before cap incl. 12 answered asks + withdraw + fu-queue-stopped + duplicate id, stage trailing newline) and two HTTP cases (`stage=gate%0A`, `view=summary&view=summary`).
- Fail-first: the 3 new unit tests run against the pre-fix `workboard.py` (HEAD copy in a temp dir): 2 FAIL, 1 ERROR (red). Green on the fix.
- `cd sidecar && python3 -m unittest discover -p "test_*.py"`: Ran 200, OK (was 197).
- `npx --no-install vitest run`: 16 files fail to load (no `vue`/`localStorage` in this worktree, never npm install), 3 failed, 151 passed; same set as round 1, no JS changed.
- `cd tools/workboard && python3 -m unittest discover -s tests`: 627 run, 1 failure + 1 error, both in unchanged code (`test_collect.test_schema_window_and_helpers`: board now has `pushdeploy` key from main; `test_progress.test_progress_file_branch`: reads `docs/plans/wb-a-p3-progress.progress.md` relative to cwd). Not touched by this round (no `tools/` change).
- `fasttest --full` not invoked (refuses nc-tower checkouts; harness untouched). The unittest/vitest runs above are the Tower-worktree equivalent.
- PHP tests: `tests/unit/WorkboardQueryWhitelistTest.php` gained checks for trailing newline and `workboardRepeatedKey`, but there is no php CLI here, so they were NOT executed.

## Gates
- `git merge-base --is-ancestor main HEAD`: exit 0 (main = b33060b).
- gitleaks v8.21.2 (docker image, `--network none`, scanned a `--no-local` clone because the worktree gitdir is not mountable) on `origin/main..HEAD`: 5 commits scanned, no leaks, exit 0. No `gitleaks` binary on PATH.
- `cmp docs/plans/wp-d5-fix-r2.progress.md ~/claude-jobs/wp-d5-fix-r2.progress.md` and the r1 pair: identical (see final reply).

## Not fixed / needs Alfred
- PHP controller change and its test were never executed (no php CLI). Gate must run `php tests/unit/WorkboardQueryWhitelistTest.php` where php exists.
- `rev-wp-d5.findings.json` is gate-owned; not written by me.
