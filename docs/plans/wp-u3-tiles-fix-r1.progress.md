# WP-U3-TILES fix round 1

Gate: rev-wp-u3-tiles.r1 FIX NEEDED (F1 major, F2 minor). Both fixed.

## F1 real figures + labelled estimate on Simple tiles
- `workAccounts.js` `figures()` reads `usage` (pct, jobs, tokens), `cost` (today, week, overage dollars) and `cost.estimate_usd`. Missing real values render "not reported", never 0.
- `AccountTiles.vue`: lines `data-fact="usage"`, `"cost"`, and `"estimate"` ("API-equivalent estimate: $X (estimate)"). The word "estimate" is fixed in the UI; the board's `estimate_label` is ignored. Free lanes show no estimate and no overage dollars.

## F2 stale overage
Board `stale` now appends "(old)" to the overage until time and countdown (p2). p1 stays "Overage: never", no countdown.

## Tests (mount)
3 new mount cases in `accountTiles.spec.js`: real figures; null real + estimate set + forged label "actual" (DOM: "not reported" and "estimate", no "actual"); stale overage "(old)" on p2, p1 unchanged.

## Results (TMPDIR=/media/4TB/tmp, npx --no-install, no npm install)
- `vitest run src/__tests__/accountTiles.spec.js`: 12 passed.
- Full `vitest run`: 372 passed, 1 failed (`workboardCommands.spec.js` verb list; pre-existing on base, outside this diff).
- `git merge-base --is-ancestor main HEAD`: exit 0 (main already merged at 0f0f50c).
