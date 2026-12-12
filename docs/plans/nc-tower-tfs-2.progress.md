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
## Resume check (attempt 4, muse-ember, 2026-12-12)
- Carried-over code re-verified line by line: `Work.vue` `detailTabs` registers `{id:'free',label:'Free'}` next to Queue; template renders `FreeRouteTab` for `view=detail&tab=free`, the "Not on this page yet" placeholder for `tab=ship|pipeline` (neither registered), and `WorkQueueTab` unchanged for `tab=queue`; `openFreeRoute()`/`openDetail()` call the shell's `openTab` so the rendered view follows the strip click; `FreeRouteTab` mounts `FreeRouteLadder` into the `data-ladder` slot from the raw `freetier.ladder` block (null renders nothing). Spec selectors cross-checked against the real components: strip `[data-free-strip]` renders only with a `freetier.summary` (supplied by the test), tab buttons `.nc-tower-work-tabs__btn[data-tab]`, queue panel `[data-tab-panel="queue"]`, ladder rungs `.free-route-ladder__rung[data-lane]`, `cleanTab` keeps `ship`/`pipeline` tokens so the placeholder branch renders. `workView.spec.js` asserts no Queue-only tab list, so no baseline break expected from the new tab.
- Test execution retried and still blocked in this sandbox: symlinking the shared `/media/4TB/nc-tower/node_modules` gives `EACCES` on `vitest/vitest.mjs` under `node` inside cbox (file mode 777 but the sandbox user cannot read the mount); no in-repo `node_modules`; `npm install` forbidden. Importer must run `npx vitest run src/__tests__/freeRouteTab.spec.js` (and `src/__tests__/workView.spec.js` as baseline) where modules are installed.
- Harness screenshot still not taken: `docs/plans/assets/work-page-redesign/harness/vite.config.cjs` hardcodes `/tmp/wp-shot` and the live checkout `/media/4TB/nc-tower/vitest.config.cjs`, and its `axios-stub.js` imports a `board.json` that is not in this clone — none runnable from the sandbox. Expected output when shot by the importer: `docs/plans/assets/nc-tower-tfs-2/free-tab.png`.
- `[x] TFS-2` above means code-complete; STATUS stays PARTIAL until the importer runs the spec green and takes the screenshot.
## Found, not fixed
- docs/plans/assets/work-page-redesign/harness/vite.config.cjs:2 hardcodes the live checkout and /tmp paths; harness cannot build from a fresh clone as-is.
- src/views/Work.vue:809 openFreeRoute/openDetail locate WorkShell via `$children.find(name)` instead of using the slot-provided `openTab`; works, but brittle if the shell is ever wrapped.
STATUS: PARTIAL
