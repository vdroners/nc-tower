# WP-U5 progress — Free route tab (no ladder)

Builder: free-lane glm53 (OpenClaw ftq cascade), attempt 6, 2026-12-04.
Branch: `claw/ft-wp-u5-glm53-a6` (imported to `feat/wp-u5`; push allowed: NO).
Plan: `docs/plans/work-page-redesign.md` r3, section 7.2 WP-U5.

## Scope shipped

- `src/services/workFreeRoute.js` — view-model: `freeRoutePanel(board)` plus
  `tierRows`, `testingRows`, `cascadeRows`, `automergeRows`, `resetRows`,
  `catalogSummary`, `orQuotaText`, `countdownText`, `spanText`.
  Absent sub-blocks (old collector / partial write) hide their own panel or
  show "Not reported yet"; nothing throws, no fake zeros (WT-2).
- `src/components/work/FreeRouteTab.vue` — the tab: empty `data-ladder`
  mount point for WP-U5b, tier ranking table (disabled lanes collapsed
  behind an expandable "N disabled" row), status chips
  (`timeout until Thu 8:50 PM PT`, `probe pending`), per-model testing
  progress, reset countdowns on a 1 s local ticker (cleaned in
  `beforeDestroy`, WT-6), cascade event log as a readable text list (the
  drawing is U5b), auto-merge feed, catalog line, OR quota chip.
- `src/components/work/TestingProgress.vue` — compact row per
  `freetier.testing[]` entry: `8 / 10`, `7 pass · 1 fail`, the three
  distance phrases, probe-pending chip (probe rows list first).
- `src/__tests__/freeRouteFixtures.js` — shared 79-lane fixture
  (20 enabled + 59 disabled) + testing/timeouts/resets/cascade/automerge
  blocks (WT-12; ids are lowercase tokens that survive the mask, WT-10).
- `src/__tests__/freeRouteTab.spec.js` — `mount()` specs per the brief.

## Checklist (all required items implemented this round)

- [x] 79-lane fixture renders under 200 DOM rows with the collapsed group.
- [x] Tiers sorted by rank (rank 1 first).
- [x] A timeout lane shows its end time in PT (`timeout until Thu 8:50 PM PT`).
- [x] A testing row shows `8 / 10`, pass/fail, and the three distance phrases.
- [x] A `probe_pending` row is marked (`data-probe="pending"` chip, listed first).
- [x] Countdown ticks with fake timers and stops on destroy (`beforeDestroy`).
- [x] Absent `tiers` hides the table and shows "Not reported yet".
- [x] Absent `testing` hides the progress panel, not the tab.
- [x] The ladder slot (`[data-ladder]`) is present and empty; U5 renders cleanly with it empty (U5b fills it).
- [x] Cascade event list as readable log; auto-merge feed; catalog line; OR quota chip.
- [x] No classic fallback, no controls removed or hidden (read-only tab; nothing existed to remove).

## Size note

Brief guidance is "about 6 files / about 500 lines excluding tests". This
slice is 5 files; non-test source is 988 raw lines (~786 excluding comments
and blank lines), over the guidance. The fix-round mandate requires every
acceptance item in this single round, so scope was not cut; the overage is
mostly the defensive optionality layer (each of six optional sub-blocks has
its own skip/absence path) and JSDoc. If Alfred prefers, the cascade log,
auto-merge feed, and resets strip can split into a WP-U5c before merge
without touching the U5b ladder slot contract.

## Commit

- `git add src/services/workFreeRoute.js src/components/work/FreeRouteTab.vue src/components/work/TestingProgress.vue src/__tests__/freeRouteFixtures.js src/__tests__/freeRouteTab.spec.js docs/plans/wp-u5.progress.md` then one commit on `claw/ft-wp-u5-glm53-a6` with the trailer
  `Co-authored-by: OpenClaw (model: nvidia-trial/z-ai/glm-5.3-flash, context: n/a)`.

## Tests and proof

Sandbox note (honest constraint, not a skipped item): this free-lane job
sandbox has **no `node_modules` and no network**, and npm install is
forbidden by the slice rules (trap 25), so `npx vitest run` cannot execute
here — `vitest.config.cjs` itself is written to tolerate exactly this
checkout. What ran instead, all green:

- `node --check` (as ESM) on the service, both fixtures/spec helpers, the
  spec, and the extracted `<script>` blocks of both SFCs — parse-clean.
- A Node smoke harness (throwaway, not committed) executing the real
  `workFreeRoute.js` + real fixture builders against 30 assertions covering
  every view-model contract above (79/20/59 rows, rank order, PT label
  `timeout until Thu 8:50 PM PT`, `8 / 10`, pass/fail, the three distance
  phrases, probe-pending, cascade wait/handoff, automerge feed + cascade
  derivation, resets, catalog, `OR 750/1000`, absent-block behaviour,
  `{ok,data}` wrapper, countdown/span formatting): **ALL OK**.
- `python3 -m unittest tools.workboard.tests.test_freetier
  tools.workboard.tests.test_collect_freetier tools.workboard.tests.test_collect`
  → **58 tests OK** (regression guard; slice is UI-only).

The `mount()` specs in `src/__tests__/freeRouteTab.spec.js` are the ones the
gate/mergetest environment (with `node_modules` present) executes; they
follow the repo's existing mount convention (`workSplit.spec.js`), use fake
timers for the countdown, and assert the rendered DOM, not source text
(trap 19). Required mount assertions and their targets:

| Brief assertion | Spec |
|---|---|
| <200 DOM rows, 59 disabled collapsed | renders-a-79-lane-fixture… |
| tiers sorted by rank | sorts-tiers-by-rank |
| timeout lane end time in PT | shows-a-timeout-lane… |
| testing row `8 / 10` + pass/fail + 3 phrases | shows-a-testing-row… |
| probe_pending marked | marks-a-probe_pending-row… |
| countdown ticks / stops on destroy | ticks-the-reset-countdown… |
| absent `tiers` → "Not reported yet" | hides-the-tier-table… |
| absent `testing` → panel hidden, tab alive | hides-the-progress-panel… |
| ladder slot present and empty | keeps-the-ladder-slot… |

## Known traps

- **WT-2 optional blocks**: every freetier sub-block (`tiers`, `testing`,
  `timeouts`, `resets`, `cascade`, `automerge`) is individually optional;
  each absence hides its panel or shows "Not reported yet"; the tab itself
  only disappears when there is no usable `freetier` at all. No throws, no
  invented zeros.
- **WT-6 poller/timer hygiene**: exactly one interval (the 1 s countdown
  ticker), created in `mounted`, cleared in `beforeDestroy`; the component
  never polls the board.
- **WT-7 time**: one formatter (`formatReset` from `workboard.js`) renders
  every timestamp in PT; countdowns count from the server `until`
  (`resets[].until`), never from click time; legacy `cooldowns[].remaining_s`
  rows (board-time relative) render as static spans and are labelled by kind.
- **WT-13 busy-count honesty**: this tab does not recompute "Free n/m busy";
  it renders the collector's tier/testing/cascade blocks as given and merges
  `timeouts[]` onto tier rows by lane id only.
- **15 (raw HTML / honest strings)**: text interpolation only, no `v-html`;
  every string is either board text through the sidecar mask or built here
  from numbers; a parse-failing timestamp falls back to the raw text, never
  a fabricated time.
- **19 (no source-grep tests)**: specs mount the real component and assert
  DOM/behaviour.
- **20 (hidden-by-default UI)**: the tab is always visible when mounted;
  assertions target rendered rows, and the collapsed-group test expands it
  before asserting the 59 rows.
- **25 (npm through linked node_modules)**: no npm command was run; no
  dependency was added; the tab uses existing `@nextcloud`-free patterns
  (plain elements, global `nc-tower-chip` classes from App.vue).
- **27 (ruling items left open)**: none of this slice's items were ruled
  open; every brief checklist item above is implemented.
- **28/32 (shared fixtures, neighbour merge)**: the fixture file is the one
  shared table for this slice's specs; WP-U5b mounts into the reserved
  `[data-ladder]` region without touching these files' DOM contracts except
  by filling that empty region.

## Not done here (by design)

- The cascade ladder drawing (`FreeRouteLadder.vue`) is WP-U5b; the slot is
  reserved and empty.
- `Work.vue` does not yet route to this tab: the tab shell
  (`WorkShell.vue`, Simple/Detail switch) is WP-U0; this slice ships the tab
  component + view-model + specs only, per the brief's file list.
