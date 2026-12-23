# alf278-b3 fix round 1 progress (after rev-alf278-b3, FIX NEEDED)

Code commit: `ca20753`.

## Findings
- [x] F1: merged and deployed jobs, and review-PASS jobs, are ok whatever the checklist says. The unverified veto applies only to a `verifying` job without a PASS verdict.
- [x] F2: the Cursor reset is read with the trailing note after `PT`.
- [x] F3: `google_agy` and `agy_p2` cards (limit from policy, running from `agy:` / `agy:p2:` locks, everything else "no reading").
- [x] F4: a job that ended today in `failed` or `fix_needed` counts though it started yesterday. A Sunday-night job that ended Monday counts in today's jobs, not in the week cost. Stalled and orphaned jobs have not ended, so they are not carried over.

## Proof (Tower worktree, TMPDIR=/media/4TB/tmp)
- New tests red before the fix: 5 Python, 1 vitest.
- `tools/workboard/tests/test_accounts.py`: 32 passed.
- `tools/workboard` + `tests`: 942 passed.
- `sidecar/test_workboard.py` (run on its own; together with the above it hits a `workboard` module name clash): 138 passed.
- `npx --no-install vitest run`: 528 passed (46 files).
- `git diff --check`: pass.

## Live board check (published workboard.json, generated 2026-12-23T13:44:58Z, read only)
- Claude p1: today 15, ok 4, failed 10. Claude p2: today 5, ok 0, failed 4. Free: today 25, ok 1, failed 9.
- Cursor: reset `2026-12-05T17:31:00+00:00`, no percentage, stale.
- Cards present: codex_p2, google_agy, agy_p2 (job counts "no reading").

## Not done
- `docs/plans/assets/alf278-b3/account-tiles.png` was not regenerated. It predates this round: it has no Antigravity cards and used a shortened Cursor reset string.
