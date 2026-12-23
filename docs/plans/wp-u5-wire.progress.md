# wp-u5-wire progress

Branch: `feat/wp-u5-wire`
Worktree: `/media/4TB/nc-tower-wt/wp-u5-wire`
Base `main`: `46c8b4d` (includes `feat/nc-tower-wp-u6-fold` and `feat/nc-tower-tfs-2-free`)
Push: no

## Items

| Item | Status | Commit |
| --- | --- | --- |
| 1. Merge `main` and inspect current Work / Pipeline shell and `docs/plans` | done | `46c8b4d` (already at `main`) |
| 2. Wire `FreeRouteLadder` into `FreeRouteTab` `[data-ladder]` mount point | done | already on `main` via TFS-2 (`4d2610c`) |
| 3. Register `free` tab in `WorkShell` `detailTabs` and render `FreeRouteTab` | done | already on `main` via TFS-2 (`4d2610c`) & TFS-3 (`7101201`) |
| 4. Add missing `mount()` tests (ladder mount/absent via `Work` at `?view=detail&tab=free`, 1 s ticker cleanup on tab switch) | done | `9970c22` |
| 5. Full vitest suite, template-refs, gitleaks, and progress files | done | this commit |

## Notes on existing `main` wiring

- `src/views/Work.vue` already registers `{ id: 'free', label: 'Free' }` in `detailTabs` alongside `queue` and `pipeline` (landed in TFS-2 `4d2610c`; label `'Free'` preserved to match TFS-2's done-when contract and existing test).
- `src/views/Work.vue` already renders `<FreeHealthPanel :board="sourceBoard" />` and `<FreeRouteTab :board="sourceBoard" />` when `view === 'detail' && tab === 'free'`, and `openFreeRoute()` opens the `free` tab in `WorkShell` and updates `?view=detail&tab=free`.
- `src/components/work/FreeRouteTab.vue` already mounts `<FreeRouteLadder :ladder="ladder" />` inside `[data-ladder]`, passing `null` when `freetier.ladder` is absent so the ladder renders nothing without throwing (`Not reported yet` when `freetier` or `tiers` is absent).
- Added the two missing end-to-end `mount()` tests in `src/__tests__/freeRouteTab.spec.js` (`9970c22`):
  - `?view=detail&tab=free` renders `<FreeRouteLadder>` inside `[data-ladder]` when `freetier.ladder` is present, and renders cleanly with an empty `[data-ladder]` when absent.
  - Switching away from the Free tab destroys `FreeRouteTab` and clears its 1 s countdown ticker (`clearInterval` called, `ticker === null`, `nowMs` stops advancing).

## Verification

- Targeted spec: `TMPDIR=/media/4TB/tmp npx --no-install vitest run --reporter=dot src/__tests__/freeRouteTab.spec.js`
  - `Test Files  1 passed (1)`
  - `Tests  21 passed (21)`
- Full suite: `TMPDIR=/media/4TB/tmp npx --no-install vitest run --reporter=dot`
  - `Test Files  47 passed (47)`
  - `Tests  619 passed (619)`
- `node scripts/check-template-refs.mjs`: `template refs OK — every name used in a template is declared`
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`: `no leaks found`
- `git diff --check main..HEAD` and `git merge-base --is-ancestor main HEAD`: exit 0
- `cmp docs/plans/wp-u5-wire.progress.md /home/vdroners/claude-jobs/wp-u5-wire.progress.md`: exit 0 (identical)
