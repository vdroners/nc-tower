# wp-cmd-verbs-sync progress

Branch: `feat/wp-cmd-verbs-sync`. Worktree: `/media/4TB/nc-tower-wt/wp-cmd-verbs-sync`. Push allowed: NO. Not pushed, not deployed, nothing restarted. No version bump.

Bring the JS client and `allowlistFromPython()` in line with sidecar `VERBS` (WP-S1 already landed the allowlist). Do not change `sidecar/workboard_command.py` `VERBS`, `HARD_LIMITS`, or `RETIRED_VERBS`. Do not edit `src/views/Work.vue` or `src/__tests__/workControls.spec.js` (wp-u4 removes the retired controls).

Items 1–3 share one commit. The equality assertion is red if the parser, the JS list, and the post case are not updated together.

## Items

- [x] 1. Fix `allowlistFromPython()` so it collects every `VERBS` key, including compact one-line entries. Status: done. Commit `8eeef43`.
- [x] 2. Update `WORKBOARD_VERBS` to match sidecar `VERBS` exactly, same order, no retired verbs, no never-in-UI verbs. Status: done. Commit `8eeef43`.
- [x] 3. Point `workboardCommands.spec.js` cases that post `fu_queue_pause` at a still-legal verb (`ack_problem`). Status: done. Commit `8eeef43`.
- [x] 4. Add this progress file, run vitest (file + full) and gitleaks, confirm `main` is an ancestor of `HEAD`. Status: done. This file is the docs commit. The hash is recorded in `~/claude-jobs/wp-cmd-verbs-sync.progress.md` after the commit.

## Commits

- `8eeef43` fix(workboard): sync JS command verbs with sidecar VERBS

`WORKBOARD_VERBS` order, matching `sidecar/workboard_command.py` `VERBS`: `ack_problem`, `mark_grade`, `answer_needs_sarge`, `stop_job`, `requeue_findings`, `move_builder`, `pushdeploy_pause`, `pushdeploy_resume`, `pushdeploy_run_now`, `pushdeploy_clear_flag`, `approve_overage`, `revoke_overage`, `shorten_overage`.

## Tests

- `TMPDIR=/media/4TB/tmp npx --no-install vitest run src/__tests__/workboardCommands.spec.js` (worktree `node_modules` has no packages; npx vitest 5.1.2): **Test Files 1 passed (1), Tests 7 passed (7)**. Start 10:42:48. Duration 360ms.
- Full `TMPDIR=/media/4TB/tmp npx --no-install vitest run` with this worktree's own `node_modules` (cache dirs only, no `vue`): **Test Files 16 failed | 6 passed (22), Tests 3 failed | 151 passed (154)**. The 15 suite failures are `Cannot find package 'vue'`. The 3 test failures are `attentionSnooze` `localStorage is not defined` because happy-dom is not installed, so the config falls back to the node environment. This is the bare worktree, not this slice.
- Full run again with `node_modules` symlinked to the existing `/media/4TB/nc-tower/node_modules` (no `npm install`; symlink removed after the run) so Vite can resolve `vue`. Vitest **v3.2.7**. **Test Files 1 failed | 21 passed (22). Tests 5 failed | 301 passed (306).** Start 10:44:37. Duration 10.28s. `workboardCommands.spec.js` 7 passed. The 5 failures are all in `src/__tests__/workControls.spec.js`, which this slice was told not to edit. Each one posts a retired verb (`fu_queue_pause`, `approve_deploy`, or `reorder_queue`) through real `requestCommand`, which now returns `unknown_verb` and does not call axios. The page text shows `unknown_verb`.
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` after `8eeef43`: **1 commit scanned, no leaks found**. Re-run after the docs commit.
- `git merge-base --is-ancestor main HEAD`: **exit 0** before `8eeef43`. Recheck after the docs commit.

## Traps

- UI tests this slice touches keep calling real `requestCommand`. Nothing stubs the allowlist.
- `Work.vue` still has FU queue, reorder, and Approve deploy controls. After this lands, mergetest and land wp-u4 in the same merge-lock session if possible, so main is not left with buttons `requestCommand` rejects. Until then, `workControls.spec.js` stays red on those five cases (21 other files passed in the linked-install run).
- No `v-html`. No secrets. No `npm install`. No push. Sidecar Python, launchers, and S1/S2 safety logic were not changed.
