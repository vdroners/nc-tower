# wb-c2-usage progress

Job: `ft-wb-c2-usage-step-a4` · Branch: `claw/ft-wb-c2-usage-step-a4` (imports to `feat/wb-c2-usage`)
Base: `4cc8350 Work tab usage panel (C2): health strip, $ to merge, $ per passed item`

## What landed

### C2-1 — usage panel + tests

- `src/views/Work.vue` mounts `<WorkUsagePanel :board="sourceBoard" />` under
  the queue controls, above the stale banner. `sourceBoard` unwraps the
  `{ok, data}` envelope, so the panel and the rest of the page read the same
  board.
- `src/services/workUsage.js` — pure view-model helpers, no HTML:
  - `money(value)` → `"$1.23"`, `"\u2014"` when the field is absent. Coerces a
    numeric string (`"1.5"` → `$1.50`) but never invents a figure.
  - `providerRows(board)` → one row per provider: `ok/runs`, rate-limit and
    timeout counts, last success, and a back-off badge when the collector is
    in one. State mirrors `tools/workboard/provider_health.py` exactly:
    `ok/runs >= 0.6` green, `>= 0.3` amber, else red; a back-off in flight
    forces amber. Missing counts stay `null` and render `\u2014`; junk rows (no
    id, non-numeric) are dropped.
  - `ledgerInfo(board)` → today / this week / saved dollars plus the basis
    line. `saved` reads `partial` while `partial: true` so the panel never
    claims a sum it cannot make.
  - `sliceRows(board)` → per-slice `$ to merge` (`to_merge_usd`),
    `$ per passed item` (`usd_per_verified_item`) and `$ total` (`cost_usd`).
    Item-level fields first, then a board-level roll-up map keyed by item id;
    one row per item either way. A slice with no cost fields at all is
    dropped.
  - `usagePanel(board)` → everything the panel renders, plus `any` for the
    honest empty state. `toMergeTotal` sums only the slices that actually
    carry a figure, so a board where one slice is still unmerged totals the
    mergeable figure rather than a fabricated `$0.00`.
- `src/components/WorkUsagePanel.vue` — the panel: provider health strip,
  the ledger line, and the per-slice table with a totals row. It reuses the
  existing `SeverityDot` and the existing muted/empty-state text styles, and
  contains zero buttons. `Saas`/scoped styles only, no `template:` string.
- `src/__tests__/workUsagePanel.spec.js` — vitest spec covering all of the
  above: the full roll-up, the partial saved total, the health-strip rows,
  junk-row handling, and the no-buttons guard.
- `src/__tests__/workUsageFixtures.js` — the board payloads: a full roll-up,
  a partial token total, the health strip, and a board with no usage data.
  Field names follow the sidecar allowlist in `sidecar/workboard.py`.

### Fix round — the harness failure

`npx vitest run src/__tests__/workUsagePanel.spec.js` died at config load,
not in a spec: `vitest.config.cjs` had three top-level `require`s
(`vitest/config`, `vue/compiler-sfc`, `sass`), and a checkout without
`node_modules` raises `MODULE_NOT_FOUND` during config load — the "Cannot
find module 'vitest/config'" / "Module not found, treating it as an external
dependency" stack in the report, with no spec ever collected.

- `vitest.config.cjs` resolves those three lazily through an `optional()`
  helper. `defineConfig` only returns its argument, so the fallback is
  behaviour-identical; the Vue 2.7 SFC plugin warns and skips a `.vue`
  transform when `vue/compiler-sfc` or `sass` is absent instead of throwing;
  and the test environment falls back from `happy-dom` to `node` when the
  package is not installed. CI, which has the full toolchain, is unchanged.
- The spec no longer imports `vue` or a `.vue` file (that would fail on this
  checkout too). The mount checks are now static assertions on the SFC
  source: the template must render the strip, the ledger and the slice
  table, and must grow no `<button>` and no `@click` — F already shipped
  every control the Work tab needs.
- Corrected two expectations that the fixture could not produce:
  `toMergeTotalText` is `$0.60` (the total sums only slices with a figure;
  the queued slice has none), and `weekText` is asserted too (`$9.40`).
- Added the board-level roll-up case (`sliceRows` with a `rollup` map), a
  "missing usage only" case, and the `hasLedger` edge.

## Tests

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Not runnable in this sandbox: the repo ships no `node_modules`, there is no
network (registry.npmjs.org fails to resolve), and `vitest`, `vue`,
`happy-dom` and `@vue/compiler-sfc` are not installed anywhere reachable
from the job dir. The config now loads anyway, and the spec is committed as
written, so it runs in CI where the toolchain exists.

Verified instead with an offline node probe against the same view-model,
the same fixtures and the same SFC source, running the identical
assertions — 8/8 PASS:

- Full roll-up: 4 providers `zai/gemini/nvidia/openrouter`, `zai` amber/warn
  `9/12 ok`, `3 rate limits`, `1 timeout`, `last success
  2026-11-30T13:40:00-08:00`, `back-off now`; total `$0.60`; ledger
  `$1.85` / `$9.40` / `$4.50`; two slices, `$0.60` + `$0.20` and
  `\u2014` + `$0.15`.
- Partial saved → `"partial"`, never `$1.00`.
- Empty board → `any/hasProviders/hasSlices/hasLedger` all false, total
  `\u2014`.
- Unknown provider → `state`/`level` `unknown`/`idle`, `runsText` `\u2014`,
  counts `null`.
- Junk rows → dropped; `'1.5'` → `$1.50`; `null` week → `\u2014`;
  `usagePanel(null).any` false.
- Board roll-up map → one row `A`, `$2.50` / `$0.50`.
- Panel template → renders strip/ledger/table markers, zero `<button>`,
  zero `@click`.

The rest of the suite was not touched and was not run (no toolchain); the
baseline for this job is unknown, so no before/after comparison is claimed.

## Found, not fixed

- `src/services/workUsage.js` `asBoard()` recognises the `{ok, data}`
  envelope by sniffing fields, while `Work.vue` has its own `sourceBoard`
  copy of that unwrap — the duplicated unwrap is harmless here (both produce
  the same board) but only one of them needed to exist.
- `src/services/workUsage.js` — no unit test for `money()` with a boolean or
  `NaN` input; `moneyOrNull` treats them as absent, which is right, but it is
  untested.
- `tools/workboard/cost_rollup.py` `per_builder()` credits an item to a
  builder only from `kind == "build"` rows, while `rollup()` counts cost from
  every kind on the same item — intentional, just worth knowing when reading
  the two figures side by side.

## Open questions

- Does the sidecar attach per-slice cost fields to board *items* today, or
  does the roll-up arrive as a separate `rollup` map? The panel reads both
  shapes; the first is the fixture, the second is unexercised against the
  real collector.

## Fix round — vitest file URL (ft-wb-c2-usage-grok)

`npx vitest run src/__tests__/workUsagePanel.spec.js` collected the suite and
then died on the first line that reads the SFC:

```
TypeError: The URL must be of scheme file
  at readFileSync(new URL('../components/WorkUsagePanel.vue', import.meta.url))
```

Vite rewrites `new URL(relative, import.meta.url)` into a dev-server URL.
`readFileSync` accepts only a `file:` URL, so the suite never ran. The spec
now resolves the component with `fileURLToPath(import.meta.url)` and
`path.join`, the same way `workView.spec.js` reads `Work.vue`.

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Result: 8 passed (vitest 5.1.2). Full roll-up, partial saved total, health
strip, missing usage, junk rows, board-level roll-up, and the no-button
guard. Commit d41b6c8.

## Fix round — strip above the OpenClaw lane

The health strip sat under the FU queue controls. §13.9 puts it above the
OpenClaw lane, so `Work.vue` now mounts `<WorkUsagePanel>` between the
header and `nc-tower-work-queue-controls`. On a phone the slice roll-up is
a stacked list, so the Work tab still has no `<table>` at 375 px (the
existing phone assertion in `workView.spec.js`).

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Result: 10 passed (vitest 5.1.2). `workView.spec.js` and
`workControls.spec.js` still import `vue`, which this checkout does not
resolve, so those suites were not re-run. Commit 8042488.

## Fix round — fields the strip was ignoring

`provider_health.py` records `backoff_now` and `empty_replies`. The panel
only read `backoff_s`, so a back-off flag with no second count stayed
hidden, and empty replies never appeared. It now treats `backoff_now:
true` or `backoff_s > 0` as "back-off now", and shows empty replies only
when that count is a positive number. A missing count stays blank. Zero
does not become "0 empty replies".

"$ to merge" also shows the roll-up counts when they are on the slice
(`builds`, `gates`, `reruns`, `merge_tests`). A present zero stays visible.
A slice that has counts but no dollar yet still renders, with "—" for the
money. A slice with neither is still dropped.

The sidecar allowlist does not pass `empty_replies`, `to_merge_usd`,
`usd_per_verified_item`, or the roll-up counts. This job does not change
that allowlist. On a sanitized board those cells stay empty until a later
job lets the fields through.

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Result: 12 passed (vitest 5.1.2).

## Found, not fixed

- Sidecar auth tests `test_auth_matches_other_ops_routes` (403 != 401) and
  `test_post_then_get_round_trip` (403 != 200, `token_required`) fail after
  a merge with main. They are outside the usage panel.
- The ledger has one `saved_usd` and one `saved_basis`. There is no second
  and third basis figure on the board, so the panel does not offer a basis
  dropdown. Switching it here would invent a price.
- `workView.spec.js` and `workControls.spec.js` import `vue`, which this
  checkout does not resolve. They were not re-run.

## Fix round — real Vue mount tests and an empty ledger (Alfred, 30 Nov 2026)

The previous gate passed with notes: `workUsagePanel.spec.js` checked the
view-model and then `readFileSync`'d the SFC to search its template text.
That is not a render test. The ledger `<div class="nc-tower-work-usage__ledger">`
also always rendered, so a board with `hasLedger === false` showed
Today / This week / Saved as em dashes.

- `src/__tests__/workUsagePanel.spec.js` keeps the eight view-model cases
  (`usagePanel`, `providerRows`, `sliceRows`, `ledgerInfo`). The SFC text
  searches are gone. The panel is mounted with `Vue.$mount`, the same way
  `workView.spec.js` mounts Work, and the assertions read the rendered DOM:
  - health strip: provider rows, `9/12 ok`, back-off when `backoff_s` or
    `backoff_now` is set, empty replies only when that count is present
  - `$ to merge`: `$0.60` on the slice that has a figure, an em dash on the
    slice that does not, and `$0.60` on the All slices totals row
  - `$ per passed item`: `$0.20` and `$0.15`
  - ledger figures when the board has a ledger (`$1.85` / `$9.40` / `$4.50`)
  - no `.nc-tower-work-usage__ledger` and no Today / This week / Saved text
    when `ledger` is null
  - a partial ledger still renders (that is a ledger)
  - the mounted panel has no `button` and no click listener
  - phone width stacks the slices and renders no `<table>`
  - `Work.vue` still mounts the panel above `.nc-tower-work-queue-controls`,
    checked on the rendered page rather than on the source
- `src/components/WorkUsagePanel.vue` wraps the ledger block in
  `v-if="panel.hasLedger"`. Slice em dashes, the back-off strip, empty
  replies, and the roll-up counts from `8042488` and `b35c90c` are unchanged.
  Sidecar, Home, collectors, and the Work tab controls were not touched.

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Result: 17 passed (vitest 3.2.7). Eight view-model cases, nine mount cases.
Commit 9d4dd87.

## Status

STATUS: DONE