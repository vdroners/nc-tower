# nc-tower-wp-u6-fold-fix-r1 progress

- Merged local `main` into `feat/nc-tower-wp-u6-fold` (no rebase/reset/push).
- Single conflict: `src/components/work/DispatchBoard.vue` template. Both sides added blocks after the snapshot line: main's TFS-14 lists (Needs Sarge / Landed / Alerts) and this branch's wp-u6 Problems group section. Kept both: lists first, then Problems, then columns. Script section merged cleanly (showOlder data + needsRows etc.).
- No safety/gateway/seat logic touched.
- `vitest run`: 46 files, 514 tests passed. No tests removed or skipped.
