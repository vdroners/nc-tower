# nc-tower-wp-u6-fold-fix-r4

| Item | Status | Local commit |
| --- | --- | --- |
| Merge current local main | done | ac5ef37 |
| F1 — Distinguish configuration text from failure reports | done | 1b90f71 |
| F2 — Keep negated and conditional supersession mentions open | done | 1a8ff20 |
| F3 — Reject nonexistent Pacific wall times | done | 748a44b |
| Final verification | done | 748a44b (tested) |

## Tower worktree checks

Vitest runs used `TMPDIR=/media/4TB/tmp TZ=Asia/Kolkata npx --no-install vitest run --reporter=dot` unless noted.

- Merged local main at e704fac. The only conflict was the DispatchBoard data initializer. Kept both URL filters and the older Problems toggle. With `src/__tests__/dispatch` all 100 tests in 4 files passed. The ancestry check exited 0.

- F1 mounted tests before the fix gave `4 failed | 68 passed`. The board grouped “timeout: 30m configured” as timeout and “gate fail threshold changed” as gate fail. Both now render under other. Exact waiting and alert kinds are checked separately from prose. With `src/__tests__/dispatchProblems.spec.js` all 75 tests passed, including additional kind and verdict checks.

- F2 mounted tests before the fix gave `6 failed | 78 passed`. “not superseded” and conditional mentions disappeared from open groups. The board now checks the exact kind or a complete affirmative statement, including “Superseded by c2”. Ambiguous wording stays open without an old timestamp. All 84 tests in `src/__tests__/dispatchProblems.spec.js` passed, including expansion of the older list.

- F3 mounted tests before the fix gave `2 failed | 87 passed`. Both `free_rescue.at` and `alert.ts` hid a hold with `2026-03-08 02:30:00` at `2026-03-09T10:00:00Z`. Offsetless times must now round-trip through the Pacific clock. The tests also verify the 24-hour boundary before and after the gap and for an explicit offset. With `src/__tests__/dispatch` all 126 tests in 4 files passed.

## Final verification

Tower equivalent of `fasttest --full` at 748a44b, using the existing dependencies and `TMPDIR=/media/4TB/tmp`.

- Full `TZ=Asia/Kolkata npx --no-install vitest run --reporter=dot` exited 0. Vitest reported `Test Files 47 passed (47)` and `Tests 612 passed (612)`. Happy DOM logged fetch aborts during teardown.
- In `tools/workboard`, `python3 -m pytest -q --tb=short tests/test_readat.py tests/test_dispatch_snapshot.py tests/test_dispatch_history.py` reported `62 passed in 0.27s`.
- `node scripts/check-template-refs.mjs` reported `template refs OK`.
- `git diff --check main..HEAD` and `git merge-base --is-ancestor main HEAD` both exited 0.
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` exited 0 with `no leaks found`.
- `cmp` between `docs/plans/` and `~/claude-jobs/` exited 0 with no output for all five progress pairs (fold and fix-r1 through fix-r4).
