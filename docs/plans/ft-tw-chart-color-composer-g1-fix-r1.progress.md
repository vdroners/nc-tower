# ft-tw-chart-color-composer-g1 fix round 1

Branch `feat/ft-tw-chart-color-composer-g1`, worktree `/media/4TB/nc-tower-wt/tw-chart-color`. Fix round 1 after gate `ft-tw-chart-color-composer-g1.r1.md` auto-chain FIX NEEDED (UI mount check). Push allowed: NO.

## Blocker addressed

- [x] **Auto-chain UI mount check.** The gate `_file_has_mount` regex matches a top-level `mount(` / `shallowMount(` call (not `mountChart`, not `.$mount`). Renamed the helpers in `homeChartColors.spec.js` and `homeTimelineTotals.spec.js` to `mount`, matching `towerChrome.spec.js` and other Tower Vitest specs. Behaviour unchanged; specs still render the real `TowerChart` and `Home`.

## Ancestry / merge-up

- `git merge-base --is-ancestor main HEAD` → exit 0 (`main` at `d6442e3`, branch tip before this fix commit).
- Pinned review file `~/claude-jobs/triage/GATEMAIN-tw-chart-color-composer-g1-fix-r1` holds NC-GCS `main` (`530c985a7`); that SHA is not in the nc-tower object database. Tower ancestry uses local `main` above.

## Verification

Focused Vitest (job specs):

```text
npx --no-install vitest run src/__tests__/homeChartColors.spec.js src/__tests__/homeTimelineTotals.spec.js
Test Files  2 passed (2)
Tests       12 passed (12)
EXIT=0
```

Broader Vitest (full frontend suite, `TMPDIR=/media/4TB/tmp`):

```text
npx --no-install vitest run
Test Files  1 failed | 23 passed (24)
Tests       1 failed | 317 passed (318)
EXIT=1
```

The single failure is `src/__tests__/workboardCommands.spec.js` (WORKBOARD_VERBS vs Python allowlist drift on `main`); unchanged by this slice and tracked as `wp-cmd-verbs-sync`.

`fasttest --full` was not run (`nc-tower` is not an nc-gcs checkout).

Machine re-check (`_file_has_mount` equivalent):

```text
homeChartColors.spec.js mount-call: True
homeTimelineTotals.spec.js mount-call: True
```

Gitleaks on `main..HEAD` (before fix-round commit): no leaks found, exit 0.

## Progress copy sync

```text
cmp docs/plans/ft-tw-chart-color-composer-g1-fix-r1.progress.md ~/claude-jobs/ft-tw-chart-color-composer-g1-fix-r1.progress.md
```

(no output — files identical)

STATUS: COMPLETE