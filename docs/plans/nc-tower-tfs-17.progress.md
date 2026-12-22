# nc-tower-tfs-17 progress — Filters (TFS-17)

Branch feat/nc-tower-tfs-17, base main 93bbbc4. Depends on TFS-16: present (merged in base; DispatchBoard/SliceCard exist). Push: none.

## What changed
- `src/services/dispatchFilters.js` (new): pure helpers. Groups repo / column / lane as chips, plus text search `q` on slice id and branch. Groups AND; values inside one group OR; an empty group does not filter. URL query params `repo`, `col`, `lane` (one param per selected value; changed in fix-r1) and `q`; other params (`view`, `tab`) are kept.
- `src/components/work/DispatchFilters.vue` (new): controlled chip bar (buttons with `aria-pressed`, counts, search box, "Clear filters"). Text nodes only, no v-html, Options API.
- `src/components/work/DispatchBoard.vue`: holds filter state, reads it from `location.search` on creation (so a reload reopens the same chips), mirrors changes with `history.replaceState`, renders only the filtered cards. Shows "showing N of M" while a filter is on. No chip bar when there is no snapshot ("no reading" stays).
- `src/services/dispatchBoard.js`: `sliceCard` now also carries `repo` (already allowed by the sidecar sanitizer) and `lane` (from `queue_pos.lane`). Two lines; outside the three listed files but needed for the chip groups.
- `src/__tests__/dispatchBoard.spec.js`: one assertion in the TFS-16 "no button" test scoped to the cards/columns, because the filter chips are buttons (view toggles, not job actions).
- `src/__tests__/dispatchFilters.spec.js` (new): 12 tests.
- Harness screenshot: `docs/plans/assets/nc-tower-tfs-17/filters-repo-chip.png` (one repo chip selected, 4 of 9), with README.txt and render-filters.spec.js.

Honest display notes: a slice with no repo or no lane has no chip for that group (never an invented "unknown" value); a chip taken from an old URL stays visible with count 0 so it can be cleared; a missing snapshot still says "no reading".

## Tests
- Notes: `@vue/test-utils` is not installed, so the mount tests use `new Vue().$mount` like the other Work specs. The worktree's `node_modules` (only vitest caches) was replaced by a symlink to the shared `/media/4TB/nc-tower/node_modules`; no install was run.
- `npx --no-install vitest run --reporter=dot` (full suite): Test Files 46 passed, Tests 518 passed.

## Done-when checks
- Board list changes when a chip is clicked: mount test "changes the board list when a chip is clicked" (5 → 3 → 1 → 4 cards).
- Reload with same query shows the same chips: mount test "reopens the same chips from the query on reload" (+ service round-trip test).
- Clearing shows every slice: mount test "clear restores every slice and cleans the URL". Clearing restores everything the board lists, which is what TFS-16 renders (including the Landed column); this slice adds no terminal-state exclusion.
- Two chips AND, two repos OR: service and mount tests.
