# WP-U5 progress — Free route tab (no ladder)

Builder: Grok (grok-4.7), free-lane continuation of the glm-5.3 tab on this branch.
Branch: `feat/wp-u5`. Push allowed: NO.
Plan: `docs/plans/work-page-redesign.md` r3, section 7.2 WP-U5.
Worktree: `/media/4TB/nc-tower-wt/wp-u5` (this directory is the nc-tower app; there is no `apps/nc_tower`).

## Commits

- `3f428e8` work: WP-U5 Free route tab (no ladder)
- `e9edf2f` docs: wp-u5 progress file with size note and test proof
- `b707e12` fix(work): seed the Free route countdown before first paint

## Checklist

- [x] 79-lane fixture renders under 200 DOM rows with the collapsed group.
- [x] Tiers sorted by rank (rank 1 first).
- [x] A timeout lane shows its end time in PT (`timeout until Thu 8:50 PM PT`).
- [x] A testing row shows `8 / 10`, pass/fail, and the three distance phrases.
- [x] A `probe_pending` row is marked (`data-probe="pending"` chip, listed first).
- [x] Countdown ticks with fake timers and stops on destroy (`beforeDestroy`).
- [x] Absent `tiers` hides the table and shows "Not reported yet".
- [x] Absent `testing` hides the progress panel, not the tab.
- [x] The ladder slot (`[data-ladder]`) is present and empty; U5 renders cleanly with it empty (U5b fills it).
- [x] Cascade event list as a readable log; auto-merge feed; catalog line; OR quota chip.

## What changed in b707e12

The reset countdown's `nowMs` started at 0, so the first paint was the server `until` minus the epoch (`498988h 50m 0s` in the mount test) until a later tick. `data()` now seeds `nowMs` and `mountedAtMs` from `Date.now()` before the first render. The 1 s interval is still created in `mounted` and cleared in `beforeDestroy`.

Testing-progress row styles moved into `TestingProgress.vue`. Parent scoped CSS does not reach nodes inside that child. The tier-table probe chip keeps its rule on `FreeRouteTab.vue`.

## Size note

Brief guidance is about 6 files and about 500 lines excluding tests. This slice is 5 source/test files plus this progress file. Non-test source after `b707e12`:

- `src/components/work/FreeRouteTab.vue` 298
- `src/components/work/TestingProgress.vue` 102
- `src/services/workFreeRoute.js` 594
- total 994

Over the soft cap. Every acceptance item in the brief is in this round, and the cascade ladder is WP-U5b (not started). The overage is the view-model for six optional sub-blocks. Alfred can split the cascade log, auto-merge feed, and reset strip into a later slice without changing the empty `[data-ladder]` contract.

## Tests and proof

`fasttest --full /media/4TB/nc-tower-wt/wp-u5` refuses: `fasttest: /media/4TB/nc-tower-wt/wp-u5 is not an nc-gcs checkout`. The earlier harness command `cd apps/nc_tower && npx --no-install vitest run` fails for the same reason: this repo's root is the app. Run vitest from the worktree root. `node_modules` is a symlink to `/media/4TB/nc-tower/node_modules` (gitignored). No `npm install`.

```
cd /media/4TB/nc-tower-wt/wp-u5
TMPDIR=/media/4TB/tmp npx --no-install vitest run src/__tests__/freeRouteTab.spec.js
```

`freeRouteTab.spec.js`: 13 passed (13). Test file 1 passed.

```
TMPDIR=/media/4TB/tmp npx --no-install vitest run
```

Full suite: Test Files 16 passed (16). Tests 249 passed (249). Vitest 3.2.7. Duration 9.35s. Pre-existing focus-trap warnings in `towerChrome.spec.js` and `workControls.spec.js` did not fail those tests.

```
python3 -m unittest tools.workboard.tests.test_freetier tools.workboard.tests.test_collect_freetier tools.workboard.tests.test_collect
```

Ran 58 tests in 0.889s. OK. This slice did not change the collector.

`cmp docs/plans/wp-u5.progress.md /home/vdroners/claude-jobs/wp-u5.progress.md` prints nothing.

## Known traps

- **WT-2 optional blocks**: every freetier sub-block (`tiers`, `testing`, `timeouts`, `resets`, `cascade`, `automerge`) is individually optional. Absence hides that panel or shows "Not reported yet". The tab itself shows "Not reported yet" only when there is no usable `freetier`. No throws, no invented zeros.
- **WT-6 poller/timer hygiene**: one interval (the 1 s countdown), created in `mounted`, cleared in `beforeDestroy`. The component does not poll the board.
- **WT-7 time**: timestamps go through `formatReset` in `workboard.js` (America/Los_Angeles). Countdowns use the server `until`, and the clock is seeded before first paint so the label is not the epoch delta.
- **WT-13 busy-count honesty**: this tab does not recompute "Free n/m busy". It renders the collector's tier, testing, and cascade blocks and merges `timeouts[]` onto tier rows by lane id.
- **15 (honest strings)**: text interpolation only, no `v-html`. A timestamp that will not parse falls back to the raw text.
- **19**: specs `mount()` the real component and assert the DOM.
- **20**: the tab is visible when mounted. The collapsed-group test expands it before asserting the 59 disabled rows.
- **25**: no npm command. No new dependency.
- **27**: every brief checklist item above is implemented.
- **30**: suite counts are pasted above. The jobs copy matches this file.

## Not done here (by design)

- The cascade ladder drawing (`FreeRouteLadder.vue`) is WP-U5b. The `[data-ladder]` slot is empty.
- `Work.vue` does not route to this tab. The shell and `?view=&tab=` switch are WP-U0.

## UI test notes (Alfred, SITL not required)

This tab is not on the live Work page until WP-U0 mounts it. To see it, mount `FreeRouteTab` with a board that has `freetier` (the `board79()` fixture in `src/__tests__/freeRouteFixtures.js` is the example).

Expected when mounted:

- An empty ladder region (`data-ladder`) with no children.
- Tier table, rank 1 first, one row reading "59 disabled" until expanded.
- Lane `lane-04` chip text contains `timeout until` and `8:50 PM PT`, plus `probe pending`.
- Testing row `lane-21` shows `8 / 10`, `7 pass · 1 fail`, `2 more jobs to rank`, `1 more fail to timeout`, `1 more timeout in 7 d to disable`.
- Testing row `lane-22` is first and marked probe pending.
- Google reset countdown reads `1h 1m 30s` at 2026-12-03 19:48:30 PT and drops by one second each tick.
- A board with no `freetier.tiers` shows "Not reported yet" and no tier table. A board with no `freetier.testing` hides the testing panel and keeps the tab.
