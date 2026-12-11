# alf51-p2-stop fix round 1

Branch fix/alf51-p2-stop, worktree /media/4TB/nc-tower-wt/alf51-p2-stop. Builder: cc (sonnet). Gate: rev-alf51-p2-stop.r1.md (FIX NEEDED).

## Fixed
- F1: added a mount()/DOM keyboard-hold test in src/__tests__/workControls.spec.js. It covers no reason (blocked), Enter early release, blur, key repeat, and Space held for HOLD_MS (confirm fires once).
- F2: bound `@blur="endHold"` on the compact Stop hold button in src/components/WorkControlDialog.vue, so focus leaving mid-hold cancels the timer.
- F3: this progress file exists in docs/plans/ and ~/claude-jobs/ and the two are identical (cmp). The earlier alf51-p2-stop.progress.md was stale and is superseded by this file.

## Proof (Tower worktree, TMPDIR=/media/4TB/tmp, node_modules symlinked from /media/4TB/nc-tower, ignored, not committed, no npm install)
- Fail-first: with the blur binding removed, the new test fails (1 failed, 16 passed).
- With the fix: `npx --no-install vitest run src/__tests__/workControls.spec.js` gives 17 passed.
- Broader: `npx --no-install vitest run` gives 33 files, 406 tests passed.
- `git merge-base --is-ancestor main HEAD` exits 0.
- gitleaks on main..HEAD: see the final report.
