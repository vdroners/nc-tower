# pc-tu-holds-ui progress

STATUS: DONE (UI); collector hook still open on `pc-tu-hook`

## Verify-first (ALF-28 BUILD-PLAN TU-holds-ui)

| Item | Open on branch? | Evidence |
| --- | --- | --- |
| TU-0 `FreeLanesPanel.vue` / Work split | No — done | `src/components/work/FreeLanesPanel.vue:1`; `docs/plans/alf28-tu0.progress.md` STATUS DONE |
| TU-holds-data (`holds.py`) | No — done | `tools/workboard/holds.py:68` `group_holds`; `docs/plans/alf28-tuholds.progress.md` STATUS DONE |
| `feat/alf28-tuholds` + `feat/alf28-tureasons` on branch | No — merged | `git merge-base --is-ancestor 1ac35e7 HEAD`; merge `d6442e3` feat/alf28-tureasons |
| TU-hook `board.held_batches` on collector | **Yes — open** | `tools/workboard/collect.py` — no `group_holds` import (grep 2026-12-06); live boards omit batched holds until `pc-tu-hook` |
| TU-holds-ui “Ready to merge (held)” section | Was open | This slice: `src/services/workHolds.js`, `HeldMergeBatches.vue`, `Work.vue`, `alf28Holds.spec.js` |

ALF-57 / twd: Work sections and Free-lane hold rows unchanged except additive `HeldMergeBatches` when `held_batches` is present; not superseded.

## Shipped (HU-1 / HU-2)

- [x] HU-1 — “Ready to merge (held)” section: chain batches with `progress_text`, ready badge, repo list, per-job gate verdict chips; ungrouped jobs; hidden when `held_batches` absent (read-only).
- [x] HU-2 — `src/__tests__/alf28Holds.spec.js`: four real `mount()` cases (absent, batches + progress + ready, ungrouped, severity/defaultOpen).

## Tests (2026-12-06 PT)

`fasttest` / `fasttest --full`: EXIT=0 message only — runner refuses nc-tower worktree (`fasttest: … is not an nc-gcs checkout`). No `cmp.sh` counts from that runner.

NC Tower worktree vitest (`node_modules` → symlink `/media/4TB/nc-tower/node_modules`, vite cache in `mktemp -d`):

```
npx --no-install vitest run src/__tests__/alf28Holds.spec.js src/__tests__/workSplit.spec.js
 Test Files  2 passed (2)
      Tests  8 passed (8)
```

```
npx --no-install vitest run src/__tests__
 Test Files  22 passed | 1 failed (23)
      Tests  309 passed | 1 failed (310)
```

Pre-existing failure (out of slice): `workboardCommands.spec.js` allowlist drift — not touched.

```
python3 -m unittest tools/workboard/tests/test_holds.py
Ran 7 tests … OK
```

## Found, not fixed — needs Alfred

- **TU-hook / `board.held_batches`:** Collector does not yet attach `group_holds()` output. The held-merge section stays hidden on live Work until `feat/pc-tu-hook` (or equivalent) lands; UI + mount tests use fixture `held_batches` matching `tools/workboard/holds.py` `group_holds()` return shape (`batches`, `ungrouped`, `as_of`).

## Known traps

- **19 / 20:** Real `mount()` on `HeldMergeBatches` with explicit `board.held_batches`; no source greps; section is not seat-gated (read-only).
- **27:** TU-hook dependency recorded above, not left silently open.
- **30:** `fasttest --full` unavailable on nc-tower worktree; direct vitest/python counts pasted; external copy must match via `cmp`.
- **T-a:** `heldBatchesModel` returns `show: false` when `held_batches` is missing; never invents batch counts or “0 ready” claims.
- **T-b / T-d:** Display-only client; `as_of` and progress text come from board fields, not client clock or grouping logic.
- **T-c:** No writes to collector, queue, or manifest; read-only UI.
- **E14–E17:** Gate verdict shown as returned (`pass` vs non-pass chip styling); missing verdict → `unknown`, not hidden as pass.