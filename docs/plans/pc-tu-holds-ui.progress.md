# pc-tu-holds-ui progress

STATUS: DONE (UI). Collector hook stays open on `pc-tu-hook`.

## Items

| Item | Status | Commit |
| --- | --- | --- |
| Merge current Tower main (no rebase) | done | `33e56ecddd5ef43778c01a2e62689622213d9c54` |
| HU-1 Ready to merge (held) section | done | `5bbf1ab144e0c117493b0f22e970fa3ed02a5304` (kept; still present after the merge) |
| HU-2 mount() tests | done | `5bbf1ab144e0c117493b0f22e970fa3ed02a5304` |
| Re-verify on main `039f97f` and paste proof | done | this commit |

## Verify-first against main `039f97f16d6e9c19a0febf5c7632f227ab5cf536`

`5bbf1ab` did not contain main. Merge-base was `d6442e3`. Merge commit `33e56ec` (ort, Work.vue auto-merged). `git merge-base HEAD main` is `039f97f`. No rebase, no push.

| Item | Open on main? | Evidence |
| --- | --- | --- |
| TU-0 Free lanes / Work split | No — done | `main` has `src/components/work/FreeLanesPanel.vue`; `docs/plans/alf28-tu0.progress.md` STATUS DONE |
| TU-holds-data (`holds.py`) | No — done | `main:tools/workboard/holds.py:68` `group_holds`; `docs/plans/alf28-tuholds.progress.md` STATUS DONE |
| TU-holds-ui “Ready to merge (held)” | Yes — was open on main | `git ls-tree main` has no `src/components/work/HeldMergeBatches.vue` and no `src/services/workHolds.js`. `main:src/views/Work.vue:55` is `<FreeLanesPanel>` only (`git grep HeldMergeBatches main` had no hits). |
| TU-hook `board.held_batches` | Yes — open, other slice | `tools/workboard/collect.py:1940` `collect_board`; board dict at `:2037-2041` has no `held_batches`. `sanitize_workboard` at `:2046` drops unknown keys. Grep of `collect.py` for `held_batches` / `group_holds` found neither. `collect.py` was not in `d6442e3..main`. |
| ALF-57 / twd supersede | No | Main’s Work.vue delta vs `d6442e3` is only `AccountTiles` (now `src/views/Work.vue:24`). Grep of `FreeLanesPanel.vue`, `workFree.js`, and `Work.vue` for `hold_ready`, `held_batches`, and `Ready to merge` found no matches. |

## Shipped (HU-1 / HU-2)

- [x] HU-1 — “Ready to merge (held)” when `board.held_batches` is present: chain batches, `progress_text`, ready badge, repo list, per-job gate verdict chips, ungrouped jobs. Hidden when `held_batches` is absent. Read-only. Wired at `src/views/Work.vue:57`, `:231`, `:244`, `:330`, `:382-384`. Model: `src/services/workHolds.js:84` `heldBatchesModel`. View: `src/components/work/HeldMergeBatches.vue`.
- [x] HU-2 — `src/__tests__/alf28Holds.spec.js` mounts `HeldMergeBatches` for absent board, batches with progress and ready badge, and ungrouped jobs. Severity and `defaultOpen` are asserted on `heldBatchesModel` for the same fixture.

## Tests (2026-12-06, after merge `33e56ec`)

`fasttest --full /media/4TB/nc-tower-wt/pc-tu-holds-ui` exit 1:

```
fasttest: /media/4TB/nc-tower-wt/pc-tu-holds-ui is not an nc-gcs checkout
```

`cmp.sh` is not next to `fasttest` (`/home/vdroners/.local/bin` contains `fasttest` only). No `cmp.sh` counts.

Vite cache was `/tmp/pc-tu-holds-ui-vite-cache` (shared `node_modules` symlink was not used as the cache). The overlay config was not committed.

```
npx --no-install vitest run --config vitest.local.config.cjs src/__tests__/alf28Holds.spec.js src/__tests__/workSplit.spec.js
 Test Files  2 passed (2)
      Tests  8 passed (8)
```

```
npx --no-install vitest run --config vitest.local.config.cjs
 Test Files  1 failed | 30 passed (31)
      Tests  1 failed | 376 passed (377)
```

```
python3 -m unittest tools/workboard/tests/test_holds.py
Ran 7 tests … OK
```

## Found, not fixed — needs Alfred

- **TU-hook / `board.held_batches`:** `collect_board` (`tools/workboard/collect.py:2037`) never attaches `group_holds()`, and `sanitize_workboard` (`:2046`) drops unknown keys. The held section stays hidden on a live board until `pc-tu-hook` attaches the object after sanitize. This slice does not write the collector.
- **`workboardCommands.spec.js` allowlist drift:** one failure, `uses the same verb list as the runner allowlist`. Those files match `main` (`git diff --name-only main` on `src/services/workboardCommands.js`, the spec, and `tools/workboard` was empty). Out of this slice.

## Known traps

- **19 / 20:** `alf28Holds.spec.js` calls `mount(HeldMergeBatches, …)` and asserts DOM text and chips. No source-text grep tests. The section is not seat-gated; it renders whenever `model.show` is true.
- **27:** The holds view is implemented. The collector hook is a different slice and is listed under Found, not fixed, with file:line.
- **30:** `fasttest --full` refusal is pasted above. `cmp.sh` is not installed, so there are no counts. This file matches `/home/vdroners/claude-jobs/pc-tu-holds-ui.progress.md`.
- **T-a:** `heldBatchesModel` (`workHolds.js:86-95`) returns `show: false` when `held_batches` is missing or not an object. It does not invent a batch list.
- **T-b / T-d:** `as_of` and `progress_text` are copied from the board (`workHolds.js:63-64`, `:125`). No client clock and no client grouping.
- **T-c:** The view only emits the existing board `refresh`. It does not write the collector, queue, or manifest.
- **E14–E17:** A non-`pass` verdict gets `nc-tower-chip--warn` (`HeldMergeBatches.vue:26-28`). An empty verdict becomes `unknown` (`workHolds.js:36`).

## UI test notes (Alfred)

Page: `/apps/nc_tower/work` (Work tab). Section title “Ready to merge (held)” (`#work-held-merge`), below Free lanes. It stays hidden until the board JSON includes `held_batches` from the collector hook. With that object present, expect batch labels, `progress_text`, a ready chip only when `ready` is true, repo names, and gate-verdict chips (`pass` plain, anything else warned). No commands. Not a SITL screen.
