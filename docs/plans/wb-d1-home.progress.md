# wb-d1-home progress
STARTED 2026-11-30T13:05:00-08:00  CAP 80
- [x] D1-1 — done — 283b538 — turns≈N
- [x] D1-2 — done — 283b538 — turns≈N
## Found, not fixed
- src/views/Home.vue:31 the work-board tile link has no aria-label, so a screen reader reads the problem count without saying it links to the Work tab.
STATUS: DONE

## Test evidence
`npx vitest run src/__tests__/homeWorkTile.spec.js` could not run in this sandbox: no
node_modules and no network (npm EAI_AGAIN), so vitest, eslint and
scripts/check-template-refs.mjs all fail to resolve. Verified instead with plain node
checks against the same fixtures:
- src/services/workboardTile.js + the Home `work` computed: 34/34 assertions pass
  (healthy, problems-by-reason, dots red/amber/green/idle, no_data, null, string,
  wrapper) and all six error payloads render a reason without throwing.
- script/template syntax: node --check clean for workboardTile.js,
  homeWorkTile.spec.js and Home.vue's script block.
The spec itself is committed and should be run where node_modules exist.