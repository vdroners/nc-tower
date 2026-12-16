# nc-tower-tfs-19 progress
STARTED 2026-12-15T16:50:00-08:00  CAP 80
- [ ] TFS-19 — partial — fcdcd2b — left: required Vitest command and real Work-harness screenshot blocked by sandbox tooling

## What changed
- Added NeedsSargeList.vue, LandedList.vue and AlertsList.vue as Vue 2.7 Options API read-only components.
- Added distinct empty text, null "no reading" text, and text-node rendering. No buttons, Grant/Land verbs, v-html or script setup.
- Added dispatchLists.spec.js: four mount cases (six expanded tests) for one waiting row, one landed row, one alert, and each null/empty state.

## Tests
- `npx vitest run src/__tests__/dispatchLists.spec.js`: FAILED TO START; no node_modules in the clone, offline npm registry returned EAI_AGAIN. Shared /media/4TB/nc-tower/node_modules entries are not readable/executable inside cbox (Permission denied).
- `node --check` on the spec copied as .mjs: PASS.
- Baseline/full suite: not run because Vitest is unavailable. No passing mount-test result is claimed.

## Done-when checks
- Distinct empty sentences: implemented and specified; mount execution pending.
- No Grant or Land button: implemented and specified; mount execution pending.
- Alert is a text node: implemented and specified; mount execution pending.
- Harness screenshot: NOT PRODUCED. The copied existing Work harness could not build because shared Vite is Permission denied; no screenshot filename exists to record. The final Chrome probe was denied by the command allowlist and did not execute.

## Found, not fixed
- src/services/workboard.js:783 needsSargeRows normalizes missing and malformed lists to an empty array, so callers must preserve the original null state for honest "no reading" display.
STATUS: PARTIAL
