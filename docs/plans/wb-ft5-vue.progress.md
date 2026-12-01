# wb-ft5-vue progress

STARTED 2026-11-30T16:05:00-08:00

Branch: feat/wb-ft5-vue. Push: no.
Base fast-forwarded from c59331f to main 935bd53 so the section sits on the FT4 header chips and the existing queue controls.

- [x] FT5-1 — Free lanes section in `src/views/Work.vue` and `src/__tests__/workView.spec.js` — done — 96713a4
- [x] FT5-2 — this progress file — done — ac51dc2

Read-only Free lanes section under the header, after the queue controls and the stale banner. It uses the FT4 `freeLine` and `orText` chips (`Free N/M busy · OR x/y`). A cooldown with `remaining_s` greater than 0 adds a count and a name such as `nvidia 4m`.

- Lane rows from `board.freetier.lanes`: id, model with the provider prefix removed, trial or promoted badge, status chip, job id, and today's built / failed / gate pass / fix counts when any are above zero.
- Catalog line when `catalog` is an object: `catalog: +N new, D dead, X disabled, P proposed`, plus age when `age_s` is set. Dead is amber. Disabled is muted.
- Escalations and holds list job id and state when the lists are non-empty.
- Digest line and `at` when the collector left them.
- The section starts open when a lane is building, reviewing, disabled, or dead, or when there is an escalation, a hold, or a dead or disabled catalog entry.
- A missing or non-object `freetier` hides the section. The rest of the page still renders.
- Phone header (under 600px) appends `· Free N/M busy · OR x/y` and wraps instead of scrolling sideways.
- No buttons in this section start or stop a job. The section refresh reloads the board, the same as the other sections.

No compose file, Dockerfile, `.env`, or `info.xml` was edited. Sidecar, collect.py, and the C2, D1, E, and F control paths were not changed.

## Files

| File | Commit |
|---|---|
| `src/views/Work.vue` | 96713a4 |
| `src/__tests__/workView.spec.js` | 96713a4 |
| `docs/plans/wb-ft5-vue.progress.md` | ac51dc2 |

## Tests

`npx vitest run src/__tests__/workView.spec.js`

14 tests, OK. The same run included `src/__tests__/workControls.spec.js`: 14 tests, OK. The queue pause and start controls still render.

This worktree has no `node_modules`. Vitest 3.2.7 ran through a symlink to `/media/4TB/nc-tower/node_modules`.

## UI

Alfred, plain F5, SITL or the lab board at `/apps/nc_tower/work`.

When the board has a `freetier` object, Free lanes is the first section. The head summary is the busy line, the OR chip, and any cooldown names. A building lane shows a status chip and a trial or promoted badge. On a phone-width window the compact header includes `Free N/M busy · OR x/y`. When `freetier` is absent, that section is gone and Needs Sarge is still the first section.

## Found, not fixed

- Cooldown names (`nvidia 4m`) are formatted in the view. FT4's header chip is only the count.
- A quiet free-tier block starts collapsed. The summary stays in the section head.

STATUS: DONE
