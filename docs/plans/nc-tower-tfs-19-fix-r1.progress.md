# nc-tower-tfs-19 fix r1 progress
- [x] F1 screenshot: `docs/plans/assets/nc-tower-tfs-19/01-pipeline-dispatch-lists.png`
- [x] F2 lists mounted on Pipeline tab: DispatchBoard.vue renders NeedsSargeList, LandedList, AlertsList; missing needs_sarge / no dispatch reading passes null ("no reading")
- [x] F3 progress file rewritten with real counts (see docs/plans/nc-tower-tfs-19.progress.md)
- [x] F4 age + stale marker (>10 min) for askedAt / since when parseable; unparseable text shows raw only

## Verification (Tower worktree, TMPDIR=/media/4TB/tmp, no npm install)
- focused: vitest dispatchLists + dispatchBoard: 15 passed
- broader: full vitest 45 files, 498 tests passed
- tools/workboard pytest: 916 passed, 1 unrelated failure (relative-path test, passes from repo root)
- no fasttest --full used (not applicable to nc-tower checkouts)
- `git merge-base --is-ancestor main HEAD`: exit 0
STATUS: DONE
