# alf51-p2-stop fix round 2

Branch fix/alf51-p2-stop, worktree /media/4TB/nc-tower-wt/alf51-p2-stop. Builder: cc (opus). Gate: rev-alf51-p2-stop-fix-r1.r2.md (FIX NEEDED, F1 + F2).

## Fixed
- F1 (window blur leaves a keyboard Stop hold running): src/components/WorkControlDialog.vue now listens for `blur` on `window` and for `visibilitychange` to `hidden` on `document` while mounted, and both call `endHold()`. The listeners are removed in `beforeDestroy`. A key or pointer released outside the page counts as letting go.
- F2 (switching to the desktop control leaves the hold running): added `phone` and `kind` watchers that call `endHold()`. When the compact hold button is replaced by the desktop confirm, which has no release handler, the timer is cleared.
- Tests: two new mounted cases in src/__tests__/workControls.spec.js follow the gate's repros. Each one mounts Work at 375 px, opens Stop, types a reason, and holds Space. In one case only `window` gets a blur and no keyup follows. In the other the view resizes to 1024 px, the test checks that `.nc-tower-work-hold` is gone, and Space keyup is sent to `.nc-tower-work-confirm`. Both cases advance past 5 s and expect zero `stop_job` posts.

## Proof (Tower worktree, TMPDIR=/media/4TB/tmp, TZ=Asia/Kolkata, node_modules symlinked from /media/4TB/nc-tower, ignored, not committed, no npm install)
- Fail-first: before the component change, `npx --no-install vitest run src/__tests__/workControls.spec.js` gave 2 failed and 17 passed. Both new cases recorded 1 `stop_job` post.
- With the fix, the focused spec gives 19 passed.
- Broader: `npx --no-install vitest run` gives 33 files and 408 tests passed.
- `git merge-base --is-ancestor main HEAD` exits 0.
- gitleaks on main..HEAD: see the final report.
- Progress copies: this file and ~/claude-jobs/alf51-p2-stop-fix-r2.progress.md are identical (cmp). The earlier copies are unchanged.
