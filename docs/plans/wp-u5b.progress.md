# wp-u5b progress (Free route cascade ladder)

Worktree: `/media/4TB/nc-tower-wt/wp-u5b`
Branch: `feat/wp-u5b` from `46217ae`
Push: no

| Item | Status | Commit |
| --- | --- | --- |
| 1. Rungs in rank order (rank 1 at the top) | done | 53e57fb |
| 2. Job token on the current rung | done | 53e57fb |
| 3. Handoff and wait arrows | done | 53e57fb |
| 4. Disabled and timeout text marks | done | 53e57fb |
| 5. Text alternative | done | 53e57fb |
| 6. Empty jobs and missing ladder | done | 53e57fb |
| 7. Phone scroll pane, Nextcloud colours, no chart library | done | 53e57fb |
| 7b. SVG label stays inside the drawing | done | 2143cf0 |
| 8. Suite proof and identical progress copies | done | 4aa3fb9 |
| 9. Timeout with no clock, and timeout_until alone | done | d7728f0 |

The ladder is one presentational component. Items 1–7 share `FreeRouteLadder.vue` and landed in one commit; each acceptance check is its own `mount()` test. Item 9 adds two more `mount()` cases in `d7728f0`.

## What landed

`FreeRouteLadder` draws `freetier.ladder` as a vertical SVG ladder. Rungs sort by numeric rank, rank 1 at the top. Each job in `ladder.jobs` is a token on the rung whose `lane` matches `job.lane` (an idle rung still shows the token; a rung status does not invent one). Handoff arrows are solid, `data-action="handoff"`, labelled with the reason and "handed off". Wait arrows are dashed (`stroke-dasharray="6 4"`, class `free-route-ladder__arrow--wait`, `data-action="wait"`) and labelled "waited". Disabled and timeout rungs use `is-muted` and the text `disabled` or `timeout until 8:50 PM`. The visible text alternative lists the same rungs and `job: from → to · reason · waited/handed off`. An empty `jobs` list keeps the rungs and draws no tokens or arrows. A missing ladder (`null`, a non-object, or an omitted prop) renders nothing and does not throw.

Timeout clocks go through `formatReset` in `src/services/workboard.js` (America/Los_Angeles). The fixture `until` of `2026-12-03T20:50:00-08:00` displays `timeout until 8:50 PM`. Raw ISO is not shown. A rung with neither `until` nor `timeout_until` stays the word `timeout` and invents no clock; that case is a `mount()` test. `timeout_until` alone shows the same Pacific clock. A missing reason stays "—".

Phone (max-width 599px, the Work page breakpoint): the drawing pane caps at 16rem and scrolls vertically. The text alternative is a sibling and stays visible. Wider viewports cap the same pane at 28rem. Colours are Nextcloud CSS variables only. No D3, mermaid, canvas, chart library, icon font, or `v-html`. No `npm install`.

U5 is not in this worktree (`FreeRouteTab` / `data-ladder` are absent). The component is mounted by its spec. When U5 lands, the slot is `<FreeRouteLadder :ladder="freetier.ladder" />`. This slice does not edit `Work.vue`.

## UI test notes (Alfred)

Builders do not drive a browser. There is no Free route tab on this branch to open. After U5 merges and imports the component:

- URL: Work page, Detail, Free route tab.
- Expect a vertical ladder, rank 1 at the top, a job token on that job's lane, solid "handed off" arrows and dashed "waited" arrows, grey text plus the words `disabled` and `timeout until 8:50 PM`, and a readable rung and handoff list under the drawing.
- Narrow the window under 600px: the drawing scrolls inside a short pane; the list below it stays on the page.
- A board with no `freetier.ladder` shows no ladder and does not throw.
- A timeout rung with no clock shows the word `timeout`. `timeout_until` alone shows `timeout until 8:50 PM`.

## Proof

Targeted, after `d7728f0`: `TMPDIR=/media/4TB/tmp npx --no-install vitest run src/__tests__/freeRouteLadder.spec.js` — 1 file, 12 passed.

Full NC Tower vitest, after `d7728f0`:

```
Test Files  16 passed (16)
     Tests  248 passed (248)
```

The earlier proof, after `2143cf0`, was 1 file / 10 tests and 16 files / 246 tests. Item 9 added the two timeout clock cases.

No Python files changed. The workboard unittest suite was not re-run.

`fasttest --full /media/4TB/nc-tower-wt/wp-u5b`:

```
fasttest: /media/4TB/nc-tower-wt/wp-u5b is not an nc-gcs checkout
EXIT=1
```

`bash ~/claude-jobs/reviews/cmp.sh` on that log:

```
summary:
EXIT=1
new failures vs baseline:
baseline failures now passing:
OCA\NcFleetOps\Tests\Unit\PageControllerAccessTest::testIndexReturns403WhenUserLacksGroupAccess
OCA\NcGcs\Tests\Unit\Controller\ProxySafeRedirectsTest::testProxyControllersDisableRedirectFollow
OCA\NcGcs\Tests\Unit\Services\Wave4FrontendCleanupTest::testSimPublicHostHasNoLabDefault
src/__tests__/catchup/b08-bingo-into-hud.spec.js
src/__tests__/components/FlightModePanel.mount.spec.js
src/__tests__/live-forms/live-forms.spec.js
src/__tests__/services/mavlink-ws-idempotent-connect.spec.js
src/__tests__/services/mavlink-ws-ping.spec.js
src/__tests__/stores/webui-bug-sweep.spec.js
src/__tests__/utils/postflight-armed-time.spec.js
src/__tests__/utils/postflight-record-autofill.spec.js
```

New failures vs baseline: none. The 11 baseline names are nc-gcs tests this rejected run never executed. They are not NC Tower results.

`cmp` of this file with `~/claude-jobs/wp-u5b.progress.md` and `~/claude-jobs/ft-wp-u5b-grok.progress.md` prints nothing.

## Known traps

- WT-2: a missing ladder renders nothing. No fake rungs, tokens, or zero counts.
- WT-5: Vue 2.7 options API only. No `<script setup>`. Styles are scoped SCSS on the component.
- WT-7: the timeout clock uses the existing Pacific `formatReset` helper. Raw ISO is not displayed.
- WT-8: board strings are interpolated. A reason containing an `<img>` tag stays text. No `v-html`.
- WT-9: colours are Nextcloud CSS variables. The SFC has no hex colour. The mount test checks that.
- WT-13: the token comes from `ladder.jobs`, not from rung status. The fixture job sits on an idle rung. Disabled rungs are marked, not counted as busy.
- 15: a missing time or reason is not replaced with a guess. The component sends no commands.
- 19: behaviour is asserted with `mount()`. The chart-library check also reads the SFC, because a missing import does not appear in the DOM; the mount still requires an `svg` and no `canvas`.
- 25: no `npm install` and no new dependency. Tests used the existing live `node_modules`.
- 30: this file records the vitest counts, the `fasttest --full` rejection, and the `cmp.sh` output, and matches the copies under `~/claude-jobs/`.

Traps about seats, arm locks, paperwork writes, and gateway refusals do not apply. This slice does not write a record or send a command.

## Files

- `src/components/work/FreeRouteLadder.vue` (498 lines)
- `src/__tests__/freeRouteLadder.spec.js` (238 lines)
- `src/__tests__/fixtures/freeRouteLadder.json`

Four files with this progress note. Under the slice cap of about 6 files and 500 lines excluding tests.
