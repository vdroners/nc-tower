# alf51-p2-chart progress (P2-TWR-CHART — Keep critical-series color)

STARTED 2026-12-03T02:24:00-08:00
MODEL: nvidia-trial/mistralai/mistral-large-4-1t-a52b (coder-chain, mistral family, effort default)
COST: not metered on this trial run (free-chain medium builder)
JOB: alf51-p2-chart | branch claw/alf51-p2-chart (worktree copy of fix/alf51-p2-chart) | push allowed: NO

## Item
- [x] 1 — TowerChart.vue keeps caller-set dataset colours (critical series `var(--color-error)`) over the theme primary default — commit f660dd8 — src/__tests__/towerChart.spec.js: 4 mounted-component tests (mount() real component, assert on the chart.js instance datasets)

## Test counts
- New spec src/__tests__/towerChart.spec.js: 4 tests (fail-first on the pre-fix component: critical series backgroundColor was clobbered to the primary `#0082c9`; after the fix, with theme vars seeded, all 4 pass)
- Original builder run: spec was never executed (no node_modules in that sandbox). Gate then found 2 of 4 failing (unset theme vars -> fallbacks). Fixed in fix-r2: spec seeds theme variables and asserts concrete values; now 4/4 pass (see alf51-p2-chart-fix-r2.progress.md).

## Known traps
- Trap 19 (no readFileSync / source-grep assertions for UI): avoided — the spec mounts TowerChart with Vue `$mount` and asserts on the chart.js instance's `data.datasets`, not on the SFC source.
- Trap 16 (fail closed on missing data): the component already returns early when the canvas ref is missing; the spec asserts the chart instance is built exactly once per mount.
- Traps 37/39 (refusal before first write, per-aircraft locks): N/A — pure UI colour fix, no writes, no locks touched.

## Found, not fixed
- src/views/Home.vue:236-237 — the critical series sets only `backgroundColor: 'var(--color-error)'`, not `borderColor`; with the fix the border falls back to the theme primary on a bar chart (bars use backgroundColor, so the visible colour is still correct). Left as-is: no drive-by refactor.

STATUS: DONE (commit f660dd8; worktree clean)
