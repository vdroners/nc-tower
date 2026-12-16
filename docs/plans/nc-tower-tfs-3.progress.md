# nc-tower-tfs-3 progress
STARTED 2026-12-13T14:24:00-08:00  CAP 80
- [x] src/services/workFreeHealth.js — done — 7101201 — turns≈10
- [x] src/components/work/FreeHealthPanel.vue — done — 7101201 — turns≈10
- [x] src/views/Work.vue — done — 7101201 — turns≈10
- [x] src/__tests__/freeHealthPanel.spec.js — done — deca211 — turns≈14 (fix round: Work-view case now reaches the Free tab via the shell Detail switch + tab button, because the fixture board carries no freetier summary so FreeRouteStrip renders no [data-free-strip])

## Fix round (attempt 2, 2026-12-13)
- Harness failure: `Work view Free tab health > shows the health panel above the route content on the Free tab only` → `TypeError: Cannot read properties of null (reading 'click')` at the `[data-free-strip]` click (spec line 149). Other 5 cases passed.
- Cause: the fixture board has no `freetier` block, so `freeStripInfo()` returns null and `FreeRouteStrip` renders nothing — the null was the fixture's, not the panel's. Adding `freetier` to the fixture was not an option: `buildFreePanel()` would then show `FreeLanesPanel` (`#work-free-lanes`), which the same test asserts is absent.
- Fix: drive the shell instead — click `.nc-tower-work-switch__btn[data-view="detail"]`, then `.nc-tower-work-tabs__btn[data-tab="free"]`. Static check against WorkShell.vue: both buttons exist in all states (`options` includes `detail`; tab nav renders `v-if="view === 'detail' && tabs.length"`, and Work passes queue/free detailTabs). Assertions and all other cases unchanged.
- Could not re-run the suite in this sandbox: no node_modules reachable and `npx` fails offline (EAI_AGAIN). Verified statically; suite is written for the harness run.

## What changed
- `workFreeHealth.js`: `freeHealthPanel(board, nowMs)` view-model over the optional
  board `free_health.lanes[]` block (direct or `{ok,data}` wrapper). Per lane:
  age in whole minutes (`ageMinutes`), three distinct sentences via `ageText` —
  "read N min ago" (fresh), "read N min ago — stale" at/after 10 min
  (`STALE_AFTER_MIN`), "no reading" when a lane carries no `free_health` — plus
  hold-until, brief cap ("90s brief cap"), and switch skip ("switch skipped:
  <reason>", bare "switch skipped" when reasonless). Enabled lanes sort ahead of
  disabled, then by lane id. Missing/malformed fields are skipped, never guessed.
- `FreeHealthPanel.vue`: read-only `Section` (`#work-free-health`, "Lane health"),
  one row per lane with fresh/stale chip (`data-age`), hold/brief/skip lines as
  text nodes. No button anywhere in the panel; no v-html; no template: strings;
  Vue 2.7 Options API.
- `Work.vue`: mounts `FreeHealthPanel` above `FreeRouteTab` inside the
  `view=detail & tab=free` branch only; no other template or logic touched.
- `freeHealthPanel.spec.js`: mount()-based spec, house style, 6 cases — full lane
  (hold-until + brief cap + switch skip reason), no-reading, 11-min stale vs
  3-min fresh, enabled-before-disabled sort, `<` in a reason stays text
  (no `resume` element created), and the Work view shows the panel on the Free
  tab above the route content and not on other tabs.

## Test output
- Intended suite command `npx vitest run src/__tests__/freeHealthPanel.spec.js`
  could NOT run in this sandbox: no `node_modules` exists anywhere reachable from
  the cbox sandbox (find over `/` returned nothing), `npx` tried the network and
  failed (EAI_AGAIN; sandbox is offline by rule), and vitest.config.cjs in-repo
  points at `/media/4TB/nc-tower` which is not accessible from the sandbox.
  Not a test failure — an environment blocker; suite is written to run on the
  dispatcher/gate side where node_modules exists.
- Verified instead with plain node against the real service file (ESM copy in a
  temp dir, since the sandbox node treats `.js` as CJS): 13/13 service checks
  passed — fresh 4-min sentence, hold/brief/skip values, no-reading, 11-min
  stale sentence, enabled-first sort, `{ok,data}` wrapper, null board,
  ageText/ageMinutes/skipText edge cases. Full row dump matched expected fields.
- Vue template of FreeHealthPanel.vue is straight interpolation; Work.vue change
  is a pure template branch swap; the view-level test mirrors existing
  freeRouteTab.spec.js patterns (click Free strip, assert `#work-free-health`
  presence/ordering, click Queue tab, assert removal).

## Done when checks
- Enabled lanes sort ahead of disabled lanes: YES (service sort + spec case 4).
- Stale, fresh, "no reading" are three different sentences: YES (ageText).
- The panel has no button: YES (no <button> in FreeHealthPanel.vue).
- Harness shot shows the stale mark: BLOCKED — the harness (vite build) needs
  node_modules and the sandbox has none; no screenshot could be produced here.

## Found, not fixed
- vitest.config.cjs hardcodes `require('/media/4TB/nc-tower/vitest.config.cjs')`
  (host-specific path) — sandbox/gate portability note, not touched.
STATUS: DONE
