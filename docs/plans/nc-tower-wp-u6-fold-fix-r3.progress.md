# nc-tower-wp-u6-fold-fix-r3 progress

STATUS: DONE. Fixes both findings in rev-nc-tower-wp-u6-fold-fix-r2.r2 (F1, F2). Code commit: 89a14ee.

- F1: `parseReadAt` (dispatchBoard.js) returns null for a date string that is not a real calendar time. The date parts must read back unchanged, so month 13, February 30, 24:00 and 10:60 are rejected with or without Z or an offset. The `Date.parse` fallback is gone: it also rolled February 30 over and read "lane 5" as a 2001 date. A problem without a usable time stays open unless superseded.
- F2: each delivered field is read on its own, and a cause needs wording that reports the failure. "waiting on gate" and "install dependencies" are now `other`. The same rule covers the timeout, usage stop and no commits groups. Denied or conditional wording ("has not stalled", "retry if the gate fails") is `other`.

## Behaviour to know about
- `parseReadAt` also feeds the ages in the Needs you / Landed / Alerts lists. A non-ISO time there now shows its raw text with no age. The accepted shapes are ISO dates with optional time and optional Z or offset; a date alone is Pacific midnight.
- Unusual failure wording lands in `other`; the slice and its text still show.

## Proof (Tower worktree, TMPDIR=/media/4TB/tmp)
`fasttest --full` does not apply to nc-tower checkouts; this is the equivalent.
- Fail-first: the new mounted tests on the old source gave 26 failed, 36 passed (62). One more case, "gate failure on lint", was added after that run.
- `npx --no-install vitest run --reporter=dot`: 46 files, 569 tests passed.
- Same with `TZ=Asia/Kolkata`: 46 files, 569 tests passed.
- `python3 -m unittest tests.test_readat tests.test_dispatch_snapshot tests.test_dispatch_history` (tools/workboard): 62 passed. No Python changed; the full pytest suite was not run.
- `node scripts/check-template-refs.mjs`: OK.
- pipeline-problems.png not re-taken: the screenshot harness gave byte-identical HTML from the old and new source (compared before the "gate failure on lint" rule was added; the fixture has no such text).
- `git merge-base --is-ancestor main HEAD`: exit 0 (main 93bbbc4; no merge needed).
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`: exit 0 at 89a14ee.
- `cmp` of docs/plans and ~/claude-jobs progress copies: identical for the fold, fix-r1, fix-r2 and fix-r3 files.
