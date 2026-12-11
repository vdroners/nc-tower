# wp-u4 fix r1 progress

Branch: `feat/wp-u4`
Worktree: `/media/4TB/nc-tower-wt/wp-u4`
Push: NO. No version bump. Not merged to `main`.

## Items

- [x] Merge local `main` into `feat/wp-u4` and resolve the Work page onto `WorkShell` (Queue tab id `queue`, Next up, retired FU controls absent) — done `ef13f88e2423297f331d624be8429bc0cfd5ee2c`
- [x] Merge `feat/wp-cmd-verbs-sync` — done `1f71a5d15eba9f0061dfe40f4f97d72abbee4a34`
- [x] `git merge-base --is-ancestor main HEAD` exits 0. gitleaks `main..HEAD` reports no leaks (6 commits). Full vitest green — done

## Resolution

`main` (`d436ded`) is an ancestor of HEAD. The only content conflict was `src/views/Work.vue`.

Kept main's `WorkShell` (Simple/Detail, `?view=&tab=`, `WorkStatusBar`, `NeedsYou`, `FreeRouteStrip`, `RunningNow`). Registered `{ id: 'queue', label: 'Queue' }` on the shell `tabs` list. Next up and `WorkQueueTab` render from `v-slot="{ view, tab, openTab }"`. "+n more" calls `openTab('queue')`. No private `workTab` buttons.

Retired page controls stay absent: `fu_queue_pause`, `fu_queue_resume`, `reorder_queue`, `approve_deploy`. The Work page still ignores a legacy `queues[]` / FU chip. Mount tests still mount `Work` and drive the shell's Detail then Queue buttons.

`feat/wp-cmd-verbs-sync` merged clean. `WORKBOARD_VERBS` matches sidecar `VERBS`. `allowlistFromPython()` counts compact entries.

Safety, gateway, and seat logic were not in the conflict. Nothing invented there.

## Tests

`TMPDIR=/media/4TB/tmp npx --no-install vitest run` from `/media/4TB/nc-tower-wt/wp-u4`:

```
Test Files  30 passed (30)
     Tests  363 passed (363)
```

No other failures. No `npm install`. `node_modules` is the existing symlink.

gitleaks: `no leaks found`.

## UI test notes

Alfred, after merge, on the Work tab. This job did not open a browser.

- Simple view shows Next up. A board with `queues[]` id `fu-queue` shows no Start runner, Pause, Save order, drag rows, `FU queue:` chip, or Approve deploy.
- "+n more" switches the shell to Detail, Queue (`?view=detail&tab=queue`) and shows ftq counts, jobadvance rows, chains, and held reasons.
- Detail's Queue tab button opens the same panel. Missing `freetier.queue` and `pipeline` say "Not reported yet".
- Answer, Stop, grade, requeue, move builder, and acknowledge still open from their cards.
