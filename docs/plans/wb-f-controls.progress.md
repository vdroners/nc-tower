# Work board F — controls UI on the Work tab

Branch: feat/wb-f-controls · Base: feat/wb-e-runner b34c062

- [x] F1 `workboardCommands.js` — `49db52e`
- [x] F2 dialogs and Work.vue — `986109c`
- [x] tests — `986109c` (commands below were run on this commit, before this progress file)

Each hash is a commit object (`git cat-file -t`).

## Report

### Files

No Dockerfile, compose file, `.env`, or `info.xml` was edited. `src/services/workboard.js` was not edited. Slice E files were not edited. `npm run build` rewrote `js/`; those bundle files were restored and are not in these commits.

| File | Commit | Lines |
|---|---|---|
| `src/services/workboardCommands.js` | 49db52e | 483 new |
| `src/__tests__/workboardCommands.spec.js` | 49db52e | 200 new |
| `src/components/WorkControlDialog.vue` | 986109c | 307 new |
| `src/__tests__/workControls.spec.js` | 986109c | 593 new |
| `src/views/Work.vue` | 986109c | 1420 (numstat +704 / −2) |

`wc -l` on `986109c`: 483, 307, 1420, 593, 200.

### Tests

Commands run on `986109c`, from `/media/4TB/nc-tower-wt/wb-f-controls`:

- `npx vitest run src/__tests__/workControls.spec.js src/__tests__/workboardCommands.spec.js` — Test Files 2 passed (2), Tests 20 passed (20)
- `npx vitest run` — Test Files 9 passed (9), Tests 169 passed (169)
- `npm run build` — exit 0. `template refs OK`. webpack 5.109.2 compiled with 2 warnings (asset size on `nc_tower-app.js` and one vendor chunk) in 14739 ms

The mount file follows `workView.spec.js`: Vue 2.7, happy-dom, `@nextcloud/axios` mocked, `fetchBoard` mocked with `vi.mock` while the real pure helpers stay. Coverage there is click and type behaviour: each dialog's text, Resume wording for running / paused / no runner, the deploy button staying disabled until the typed text equals `DEPLOY <version>`, stop requiring a reason, phone hold-to-confirm (release at 4 s cancels, 5 s sends), reorder old to new with a STARTed row left in place, openclaw disabled on a security row, `requested -> done` and `refused (<reason>)`, 429 and 403 messages, one POST for two clicks, and a draft that stays on the item that opened it. The verb constant is compared to the names read from `sidecar/workboard_command.py`.

### Behaviour

Each control POSTs one allowlisted verb and then polls. The card shows `requested -> done` or `refused (<reason>)`. HTTP 429 becomes "Too many requests, wait a minute" and 403 becomes "Admin only". A dialog keeps one idempotency key for its retries. Buttons stay disabled while that request is pending. Drafts, pending flags, and outcomes are keyed by the item or queue id, so a refresh or another card does not inherit them. Text is interpolation only.

Pause copy is "Pause after <current> finishes? Nothing running is stopped." A live runner shows "Runner running" and no start button. Paused with no live runner, and no runner, both say "Starts a new runner for N waiting rows (<first> first)." The button label is "Start runner".

Reorder is drag plus up/down, then a Save order dialog of old to new. STARTed rows stay put. Grade is a fixed A–F select (A, B, C, D, F) plus an optional note. Stop names the job, builder, elapsed, and verified progress, says uncommitted work may be lost, and requires a reason. Under 600 px the confirm control is a 5 s hold. Requeue defaults to the same builder and says the row is held until Alfred writes the prompt. Move builder is queued or held rows only, shows the board's usage text, and disables openclaw on `type: security` rows. The builder list is grok, cursor, and openclaw. Answer shows the exact text before send and, after done, who answered first. Approve deploy stays disabled until the typed text equals `DEPLOY <version>` with no trim. The dialog says the server refuses the command if anything is armed or airborne, and that Alfred still runs the deploy. Ack has no dialog; the undo link sends `ack_problem` again with note `undo`, because the allowlist has no separate undo verb.

### UI

Alfred, after merge, on the Work tab at `/apps/nc_tower/work`. This job did not open a browser. A running FU queue shows "Runner running" and Pause. Pause opens the "nothing running is stopped" dialog. A paused queue with no live runner shows Start runner and the "Starts a new runner…" sentence. Phone width is under 600 px: Stop uses Hold to confirm. Nothing here merges, pushes, deploys, or restarts a service. The runner re-checks the command before it runs.

STATUS: DONE
