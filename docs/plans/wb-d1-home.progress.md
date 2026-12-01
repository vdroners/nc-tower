# wb-d1-home progress
STARTED 2026-11-30T16:31:11-08:00  CAP 80
- [x] D1-1 — done — 5af8d74 — turns≈1
- [x] D1-2 — done — this commit — turns≈1
## Found, not fixed
- src/views/Home.vue:30 the work-board link's accessible name is the problem count; the "Work board" heading sits outside the anchor.
STATUS: DONE

## Test evidence
`npx vitest run src/__tests__/homeWorkTile.spec.js` on 5af8d74:
Test Files 1 passed (1). Tests 9 passed (9).
Fixtures: healthy board, problems grouped by reason, green/amber/red/idle dots,
backoff amber over a red ratio, `{ok:false, error:no_data}`, poll rejection,
sidecar-down banner, and the `{ok:true, data}` wrapper.
The tile first landed in 283b538. 5af8d74 makes the mount wait for the poll
and aligns backoff with provider health.
