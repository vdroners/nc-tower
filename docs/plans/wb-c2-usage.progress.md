# Work board C2 — usage panel UI, progress

Job: `ft-wb-c2-usage-step-a3`
Branch: `claw/ft-wb-c2-usage-step-a3` (imports to `feat/wb-c2-usage`)
Base: `4662bd0 Wire workboard_command.py into the lab sidecar (E deploy prerequisites)`

## What landed

### C2-1 — usage panel + tests

The Work tab now renders a usage panel straight from the schema-1 board the
page already fetches. No new polling, no new commands, no new buttons.

- `src/services/workUsage.js` — pure view-model helpers, no HTML:
  - `money(value)` → `"$1.23"`, `"—"` when the field is absent. Coerces a
    numeric string (`"1.5"` → `$1.50`) but never invents a figure.
  - `providerRows(board)` → one row per provider: `ok/runs`, rate-limit and
    timeout counts, last success, and a back-off badge when the collector is
    in one. State mirrors `tools/workboard/provider_health.py` exactly:
    `ok/runs >= 0.6` green, `>= 0.3` amber, else red; a back-off in flight
    forces amber. Missing counts stay `null` and render `—`; junk rows (no
    id, non-numeric) are dropped.
  - `ledgerInfo(board)` → today / this week / saved dollars plus the basis
    line. `saved` reads `partial` while `partial: true` so the panel never
    claims a sum it cannot make.
  - `sliceRows(board)` → per-slice `$ to merge` (`to_merge_usd`),
    `$ per passed item` (`usd_per_verified_item`) and `$ total` (`cost_usd`).
    Item-level fields first, then a board-level roll-up map keyed by item id;
    one row per item either way. A slice with no cost fields at all is dropped.
  - `usagePanel(board)` → everything the panel renders, plus `any` for the
    honest empty state. `toMergeTotal` sums only the slices that actually
    carry a figure, so a partial board totals `—` rather than a fake `$0.00`.
- `src/components/WorkUsagePanel.vue` — the panel: provider health strip,
  the ledger line, and the per-slice table with a totals row. It reuses the
  existing `SeverityDot` and the existing muted/empty-state text styles, and
  contains zero buttons.
- `src/views/Work.vue` — mounts `<WorkUsagePanel :board="sourceBoard" />`
  under the queue controls, above the stale banner.
- `src/__tests__/workUsageFixtures.js` — the board payloads: a full roll-up,
  a partial token total, the health strip, and a board with no usage data.
  Field names follow the sidecar allowlist in `sidecar/workboard.py`.
- `src/__tests__/workUsagePanel.spec.js` — vitest spec covering all of the
  above plus a mount check (strip rows, table rows, totals, saved figure,
  and `querySelectorAll('button')` must be empty).

## Tests

Command: `npx vitest run src/__tests__/workUsagePanel.spec.js`

Not runnable in this sandbox: the repo ships no `node_modules`, there is no
network (registry.npmjs.org fails to resolve), and `vitest`, `vue`,
`@nextcloud/happy-dom` and `@vue/compiler-sfc` are not installed anywhere
reachable from the job dir. The spec and fixtures are still committed as
written, so they run in CI where the toolchain exists.

Verified instead with an offline node probe against the same view-model and
the same fixtures (`.openclaw/tmp/probe.mjs`, not committed). It confirmed:

- `zai` amber/warn, `9/12 ok`, `3 rate limits`, `1 timeout`, `back-off now`.
- `gemini` green/ok `8/8 ok`; `nvidia` red/crit `1/5 ok`;
  `openrouter` green/ok `3/3 ok`, `1 rate limit`.
- Slices `wb-c1-view: $0.60 : $0.20` and `wb-c2-usage: — : $0.15`.
- Totals `$0.60`, today `$1.85`, saved `$4.50`,
  basis `free-tier tokens over the last 24 h`.
- `money(null)` → `—`; `usagePanel(null).any === false`; empty board total
  `—`; junk providers dropped to `[]`; `"1.5"` → `$1.50`; missing fields
  render `—`, not `$0.00`.

## Notes / follow-ups

- The Vue template could not be checked with `scripts/check-template-refs.mjs`
  for the same `@vue/compiler-sfc` reason.
- The component's ledger line reads `Saved: partial (token totals
  incomplete)` when `ledger.partial` is set, which matches the spec
  expectation `Saved: partial`.
- No refactors or drive-by changes outside C2-1/C2-2.