# wb-ft6-home progress

STARTED 2026-11-30T16:40:00-08:00

Branch: feat/wb-ft6-home. Push: no.
Base fast-forwarded from c59331f to b815eac so the line sits on the D1 Home tile and the FT4 `freetierInfo` chips.

- [x] FT6-1 — muted free-lane line on the Home work tile, and the Home tile tests — done — f69a2d6
- [x] FT6-2 — this progress file — done — this commit

The Home tile keeps the D1 layout. When the board has a `freetier` object, one muted line reads `free lanes N busy · OR X left`. N is `freetierInfo(board).laneBusy` (lanes whose status is building or reviewing). X is `orRemaining`. A missing or non-object `freetier` omits the line, including `freetier: null`, so a zero is not shown as a live reading. A reported zero stays on the line. When `or_remaining` is not a finite number, the line uses an em dash instead of inventing 0.

The same helper reads the raw board and the sidecar `{ok, data}` wrapper. No new API.

No compose file, Dockerfile, `.env`, or `info.xml` was edited. Sidecar, collect.py, and the E and F control paths were not changed.

## Files

| File | Commit |
|---|---|
| `src/views/Home.vue` | f69a2d6 |
| `src/__tests__/homeWorkTile.spec.js` | f69a2d6 |
| `docs/plans/wb-ft6-home.progress.md` | this commit |

## Tests

`npx vitest run src/__tests__/homeWorkTile.spec.js`

13 tests, OK. With freetier, the hint is `free lanes 1 busy · OR 808 left` (and `OR 12 left` through the `{ok, data}` wrapper). A live zero renders `free lanes 0 busy · OR 0 left`. With no freetier, and with `freetier: null`, the hint element is absent and the tile still shows the problem count.

`npx vitest run`

11 files, 209 tests, OK.

## UI

Alfred, plain F5, at `/apps/nc_tower/`.

When the work board has a freetier object, the Work board tile shows a muted line under the problem count and provider dots: `free lanes N busy · OR X left`. N is lanes building or reviewing. X is OpenRouter calls remaining. When freetier is missing, that line is absent and the rest of the tile still renders.

## Found, not fixed

- A freetier object with no finite `or_remaining` shows `OR — left`.
- `laneBusy` still counts a disabled lane left at building or reviewing, matching FT4. The collector does not emit that combination.

STATUS: DONE
