# alf28-tu0 progress

STARTED 2026-12-01T22:18:14Z  CAP 80
Verified 2026-12-01 by linking `node_modules` to the live checkout (`/media/4TB/nc-tower/node_modules`). No `npm install`.

## Traps that apply

E14, E15, E16, E17, T-a, T-b, T-c, T-d, 19, 25.

## Items

- [x] TU0-1 Extract `WorkHeader.vue` (desktop strip and phone compact line). Commit 6053f3e.
- [x] TU0-2 Extract `FreeLanesPanel.vue` (Free lanes section). Commit f49bc12.
- [x] TU0-3 Keep job sections in `Work.vue`. No `WorkSectionCard.vue`. Moving the section body would drag controls, drag-and-drop, and dialogs out of the view and risk a behavior change. The brief allows this.
- [x] TU0-4 `src/__tests__/workSplit.spec.js`: four real `mount()` cases (Vue 2 `$mount`, the repo convention). `@vue/test-utils` is not installed, and trap 25 forbids `npm install`. Commits 71051a7, f2e3ccf.
- [x] TU0-5 Whole-suite vitest, zero new failures.

## Vitest

Before, parent of the split (`6053f3e^`): 14 files, 228 passed, 0 failed.
After, this branch (`d8196c9`, code unchanged by the count note): 15 files, 232 passed, 0 failed.
Harness set (`workSplit`, `workView`, `workControls`, `workUsagePanel`): 4 files, 54 passed, 0 failed.

Existing specs were not edited. Focus-trap stderr in `workControls` is the same before and after.

## Found, not fixed

None. WorkSectionCard was a choice, not a gap.

STATUS: DONE
