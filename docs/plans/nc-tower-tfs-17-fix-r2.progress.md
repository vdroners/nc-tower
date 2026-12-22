# nc-tower-tfs-17 fix round 2 progress

Branch feat/nc-tower-tfs-17. Gate: rev-nc-tower-tfs-17-fix-r1.r2.md (FIX NEEDED, 1 finding). Fix commit: 6de71bf. Push: none.

## Fixed
1. A saved lane or repo chip showed `(0)` when only some cards lacked a reading. The group now says "N with no reading", and every count in it is a lower bound (`sonnet (0+)`, `opus (1+)`). The saved chip can still be clicked off. The all-missing case is unchanged.

## Proof
- New mounted test in `src/__tests__/dispatchFilters.spec.js`, run for lane and repo, with known and missing values.
- Focused (`dispatchFilters`, `dispatchBoard` specs): 2 files, 23 tests passed.
- Full `TMPDIR=/media/4TB/tmp npx --no-install vitest run --reporter=dot`: 46 files, 523 tests passed. happy-dom teardown abort traces are printed; no test failed.
- ESLint not run: it finds no configuration file in this worktree.
- `git merge-base --is-ancestor main HEAD`: exit 0 (no merge needed).
- Screenshot not re-rendered.
