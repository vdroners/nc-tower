# wp-u4 progress

Branch: `feat/wp-u4` from `46217ae`. Push: NO.

STATUS: DONE

## Items

- [x] Remove the FU queue section and the Start runner, Pause, Save order, and drag-reorder controls. Update the mount tests that asserted them. — `5d17c3a320f895493c368382aeddb9a93895f540`
- [x] Next up (merged next five, why waiting) and the Queue tab (ftq counts, jobadvance queue, chains, held reasons). "+n more" opens the Queue tab. A FU `queues[]` fixture is ignored. — `6dda18a3c468438bd7adafaa924ef1488b2f0935`

## r2 ruling

Sarge's r2 ruling in `docs/plans/work-page-redesign.md` (F7, section 3.2 Queue, section 7 WT-3) removes the retired FU queue and its controls. It is not demoted. This slice deletes that block from `Work.vue` and does not render `fu_queue_pause`, `fu_queue_resume`, or `reorder_queue`. The allowlist verbs stay until WP-S1. Other job controls (Answer, Stop, Mark grade, Requeue, Move builder, Approve deploy, Acknowledge) stay, and the mount tests that used Pause as a sample button now use Answer.

The Work page header no longer shows the `FU queue:` chip. `headerInfo().queueChips` is unchanged, so the Home tile contract stays (WT-4).

## Known traps

- **WT-3 / 17:** The FU queue is the ruled exception. Every other existing control stays reachable on the Work page and is still covered by `workControls.spec.js`.
- **WT-4:** `problem-count` is still emitted from `load()`. `workboard.js` queue chips and the tile specs were not edited. Mount tests that named the removed DOM (`workControls.spec.js`, `workView.spec.js`, `workUsagePanel.spec.js`) were updated in this slice.
- **WT-8:** Job titles, reasons, and counts are text interpolation. No `v-html`. A mount test feeds an `<img>` title and reason and asserts no image node.
- **WT-2:** Missing `freetier.queue` and `pipeline` render "Not reported yet". They do not become zeros. Live boards omit those blocks until WP-D1, WP-D2, and WP-D5 land; the page stays up.
- **30:** `fasttest` refuses this nc-tower worktree. Tower vitest counts are below. The two progress copies match under `cmp`.

## Tests (2026-12-06 PT)

`fasttest /media/4TB/nc-tower-wt/wp-u4` and `fasttest --full /media/4TB/nc-tower-wt/wp-u4`:

```
fasttest: /media/4TB/nc-tower-wt/wp-u4 is not an nc-gcs checkout
```

Exit 1 both times. No `cmp.sh` counts from that runner. No `npm install`. `node_modules` is a symlink to `/media/4TB/nc-tower/node_modules`.

Tower worktree vitest (`npx vitest run` in `/media/4TB/nc-tower-wt/wp-u4`):

```
Test Files  16 passed (16)
     Tests  238 passed (238)
```

Focused mount files in that run: `workNext.spec.js` 5, `workControls.spec.js` 13, `workView.spec.js` 20, `workUsagePanel.spec.js` 17, `workSplit.spec.js` 4, `homeWorkTile.spec.js` 14, `workboard.spec.js` 71. The new behaviour is asserted by mounting `Work`, not by reading source.

`cmp` of this file and `~/claude-jobs/wp-u4.progress.md` prints nothing.

## UI test notes

Alfred, after merge, on the Work tab at `/apps/nc_tower/work`. This job did not open a browser.

- A board that still has `queues[]` id `fu-queue` shows no Start runner, Pause, Save order, drag rows, or `FU queue:` header chip.
- When `freetier.queue` or `pipeline` is present, Next up lists five waiting jobs and a "+n more" button. The button opens the Queue tab (`?view=detail&tab=queue`) with ftq state counts, the jobadvance waiting list, chains in flight, and held reasons.
- When those blocks are absent, Next up and the Queue tab say "Not reported yet".
- Answer, Stop, grade, requeue, move builder, approve deploy, and acknowledge still open from their cards.

## Found, not fixed — needs Alfred

None. The live collector does not emit `freetier.queue` or `pipeline` on this branch; that is WP-D1, WP-D2, and the WP-D5 sanitizer, which this slice does not start. Until they merge, the new panels say "Not reported yet".
