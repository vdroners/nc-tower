# nc-tower-tfs-2 progress
STARTED 2026-12-12T15:22:00-08:00  CAP 80

## What changed
- `src/views/Work.vue`: registered the new Detail tab `free` (label "Free") alongside `queue` in `detailTabs`. Renders `<FreeRouteTab :board>` when `view=detail&amp;tab=free`; `tab=ship` and `tab=pipeline` render the placeholder "Not on this page yet" (neither tab is registered). `openFreeRoute()` (the free-route strip) now opens the tab in the WorkShell slot (`openTab('free')`) so the rendered view follows, keeping the legacy URL push + `navigate` emit; `openDetail()` does the same for ship/pipeline. `WorkNextUp` hides on the free tab too.
- `src/components/work/FreeRouteTab.vue`: the reserved `data-ladder` slot now mounts `<FreeRouteLadder :ladder>`; new `ladder` computed returns the raw `freetier.ladder` block (or null). No ladder reported -> the ladder renders nothing (honest empty, no made-up drawing).
- `src/__tests__/freeRouteTab.spec.js`: existing FreeRouteTab unit tests kept (slot-empty case renamed to "when no ladder is reported"); added a ladder-mount case and a Work mount suite: strip click opens the Free tab and shows the tier body; `tab=free` with no freetier block shows "Not reported yet"; `tab=ship`/`tab=pipeline` show the placeholder and register neither tab; the Queue tab still renders and the Free tab button switches to it.

## Done-when checks
- Tab label is Free and it is a new tab, not a block inside Queue: yes (`detailTabs` adds `{id:'free',label:'Free'}`; body renders outside the Queue panel).
- Ladder slot filled when the tab is shown: yes, when `freetier.ladder` is reported; empty (renders nothing) when absent.
- Pipeline still the placeholder sentence: yes — "Not on this page yet" for both `tab=ship` and `tab=pipeline`; ship is not registered.
- Harness screenshot under `docs/plans/assets/nc-tower-tfs-2/`: NOT SAVED — the harness build needs the shared `node_modules`, which is unreadable from inside this sandbox (see Tests). Expected name when shot: `docs/plans/assets/nc-tower-tfs-2/free-tab.png`.

## Tests
- `npx vitest run src/__tests__/freeRouteTab.spec.js` could not run in this sandbox: no network (`EAI_AGAIN registry.npmjs.org`) and the shared `/media/4TB/nc-tower/node_modules` (which `vitest.config.cjs` expects) is permission-denied from the cbox sandbox. `npm install` is forbidden by the task. Spec syntax verified with `node --check` (as .mjs): OK.
- Tests must be run by the importer where node_modules is installed.

- [x] TFS-2 — done (code complete; test execution blocked by sandbox, see above) — 4d2610c — turns≈20

## Resume check (attempt 3, muse-ember, 2026-12-12)
- Carried-over code re-verified by inspection against the components it wires into: `WorkShell.openTab`/`detailTabs` props expose `view`/`tab`/`openTab` to the slot; the strip emits `open-free` and renders only with a `freetier.summary` (the Work test supplies one); `FreeRouteLadder` renders `[data-component="free-route-ladder"]` rungs with `data-lane` for the spec's LADDER fixture shape; `parseViewState`/`cleanTab` keep `tab=ship|pipeline` tokens so the placeholder branch renders; no baseline spec asserts a Queue-only tab list. Spec syntax re-checked OK.
- Test execution still blocked in this sandbox: `EACCES` reading the shared `/media/4TB/nc-tower/node_modules` vitest entry (and `.bin` dir), no in-repo `node_modules`, `npm install` forbidden. The importer must run `npx vitest run src/__tests__/freeRouteTab.spec.js` (and `src/__tests__/workView.spec.js`) where modules are installed, and take the harness screenshot to `docs/plans/assets/nc-tower-tfs-2/free-tab.png` (harness has no in-repo `node_modules` either).
## Found, not fixed
- src/views/Work.vue:802 openFreeRoute previously only pushed the URL and emitted navigate; the shell tab never switched (fixed here as part of the slice).
- src/services/workFreeRoute.js:8 comment says the ladder drawing is WP-U5b and mounts into the tab slot; FreeRouteTab now does that.
STATUS: PARTIAL
