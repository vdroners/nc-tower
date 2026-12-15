# nc-tower-tfs-16 progress
STARTED 2026-12-14T16:22:00-08:00  CAP 80

## What changed
- `src/services/dispatchBoard.js` (new): `dispatchBoard(board, nowMs)` view-model. Reads `board.dispatch` (TFS-13 collector, TFS-15 allowlist): `read_at` (epoch s/ms/string), `slices`, `truncated`. Returns seven columns `queued, building, review, fix, merging, landed, held` with card view-models (id, status label, step label, waiting text, priority, branch, land state, queue position, rescue mark). Missing block, `read:false`, or null/non-array `slices` => `hasReading:false` ("no reading"); never a made-up zero. Age over 10 minutes => `stale:true` with `"<n>m old"` text. `free_rescue` {id, at|time, why} => `rescued:true`. Unknown columns / id-less rows are dropped, not guessed.
- `src/components/work/DispatchBoard.vue` (new): Pipeline tab body. Shows snapshot age ("snapshot 1m old", or "snapshot stale — 11m old" with `data-stale`), "no reading" when absent, seven column sections, `SliceCard` per slice. No button rendered.
- `src/components/work/SliceCard.vue` (new): one card — id (h4), status chip, step, `waiting: …`, `priority: …`, rescue line (`data-rescued`), land, queue position, branch. All text nodes; no `v-html`, no buttons.
- `src/views/Work.vue`: `detailTabs` adds `{id:'pipeline',label:'Pipeline'}`; renders `<DispatchBoard :board="sourceBoard">` for `view=detail&tab=pipeline`; the TFS-2 placeholder now covers only `tab=ship` ("Not on this page yet"); `WorkNextUp` hidden on pipeline too. Existing `openDetail()` already routes non-ship rows to `pipeline` and stop/pushdeploy rows to `ship` — kept as-is.
- `src/__tests__/dispatchBoard.spec.js` (new, mount() only, 5 cases): two cards in different columns (one rescued) + no button; 11-minute snapshot labeled stale; no dispatch block / null slices => "no reading"; card text with `<` renders as text not HTML; `openDetail` non-ship opens pipeline, Ship still placeholder.
- `docs/plans/assets/nc-tower-tfs-16/README.txt`: screenshot placeholder (see below).

## Tests
- `npx vitest run src/__tests__/dispatchBoard.spec.js` could NOT run in this sandbox: no network (`EAI_AGAIN registry.npmjs.org`) and shared `/media/4TB/nc-tower/node_modules` is permission-denied under cbox (`EACCES` opening `vitest/vitest.mjs` even for python/cat, ACL `other::r-x` but mount unreadable) — same sandbox limit documented in TFS-2. `npm install` forbidden. Spec + service syntax verified OK (`node --check` as .mjs). Service logic smoke-tested directly under node: 11-min read_at => `stale:true, 11m old`; 1-min => fresh; two slices land in building/held with rescue text; missing/null slices => no reading. Importer must run the spec where node_modules is installed.
- Known baseline break (out of scope, not edited): `src/__tests__/freeRouteTab.spec.js:251` asserts `tab=pipeline` shows "Not on this page yet" and registers no pipeline tab. TFS-16 intentionally replaces that placeholder, so that case must be updated by its owner/importer (`ship` half stays true).

## Done-when checks
- Pipeline tab registered, placeholder gone for pipeline: yes (ship keeps placeholder).
- No button on a card: yes (asserted in spec; no `<button>` in either new component).
- Stale (>10m) and "no reading" labeled: yes (asserted; snapshot age shown, never a made-up zero).
- Screenshot shows more than one column: NOT TAKEN in sandbox — harness (`docs/plans/assets/work-page-redesign/harness/`) hardcodes the live checkout + `/tmp/wp-shot` and its axios-stub imports a missing `board.json`; shared node_modules unreadable under cbox. Expected when shot by importer: `docs/plans/assets/nc-tower-tfs-16/pipeline.png`.

- [x] TFS-16 — done (code complete; spec run + screenshot blocked by sandbox, see above) — 382eeb9 — turns≈18

## Found, not fixed
- src/__tests__/freeRouteTab.spec.js:251 asserts the pipeline placeholder TFS-16 replaces; update that case (ship half remains valid).
- src/views/Work.vue openDetail/openFreeRoute locate WorkShell via $children.find instead of the slot openTab; works, brittle if wrapped.

STATUS: PARTIAL
