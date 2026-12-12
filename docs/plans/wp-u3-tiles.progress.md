# WP-U3-TILES progress

Slice: Simple-view Accounts tiles on current main (plan `work-page-redesign.md` §3.1 item 5).
Branch `feat/wp-u3-tiles` cut from main d6442e3. `feat/wp-u3` not touched (read as reference only).

## Built
- `src/services/workAccounts.js`: view-model over `board.accounts[]` (six allowlisted ids, plan order).
- `src/components/work/AccountTiles.vue`: state dot (SeverityDot), plan label, running/limit, 5 h and weekly bars with PT reset times, overage line. Grid is 3 columns (inline `grid-template-columns`, `data-columns`), 1 column on phone.
- `src/views/Work.vue`: `<AccountTiles>` added above `WorkUsagePanel` (kept: provider health, ledger and slice table are not replaced in this slice).
- `src/__tests__/accountTiles.spec.js`: 9 mount tests.

## Overage
p1 is always "Overage: never", no button. Free lanes: no overage line. Others: state text plus until/countdown from `overage.until` / `remaining_s`. No Approve/Revoke buttons: the board carries no approval verb today (`VERBS` has none), so none are shown.

## Fail-first
Spec run on base with the component, service and Work.vue wiring removed: red, `Failed to resolve import "../components/work/AccountTiles.vue"`, no tests ran. (An earlier run was red only because the worktree `node_modules` was an empty directory; replaced by a symlink to main's `node_modules`, no install.) With the code: 9/9 green.

## Results
- `TMPDIR=/media/4TB/tmp npx --no-install vitest run src/__tests__/accountTiles.spec.js`: 9 passed.
- Full `vitest run`: 314 passed, 1 failed. The failure, `workboardCommands.spec.js` "uses the same verb list as the runner allowlist", fails identically on unmodified base (305 passed, 1 failed); not touched here.
- No eslint config in the repo, so lint was not run.

## Landed after this file was first written
Real percent/jobs/tokens/dollars lines and the labelled "API-equivalent estimate: $X (estimate)" line on the Simple tiles, plus the "(old)" mark on stale overage, landed in 1495ecc (merged as c73ea61). Details: `wp-u3-tiles-fix-r1.progress.md`. The "Built" section above describes the first cut only; the tiles now also show these figures.

## Not done (follow-on slices, S4 / later)
AccountsDetail, provider-health ISO formatter, Detail Accounts tab, Approve/Revoke controls (need S2/S4 verbs).
