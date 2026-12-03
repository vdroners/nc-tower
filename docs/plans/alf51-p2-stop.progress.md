# alf51-p2-stop progress

Job: alf51-p2-stop (ALF-51 Track C-OC, slice P2-TWR-STOP) — Compact Work Stop keyboard confirm (Tower F20 / C18)
Branch: claw/alf51-p2-stop (sandbox mirror of fix/alf51-p2-stop). Push: NO. No remote in this clone; `main` does not exist here, so "merge main" is a no-op (HEAD is the only commit, cut from nc-tower main at job start).

- Model: nvidia-trial/mistralai/mistral-large-4-1t-a52b (nvidia-trial family, large, reasoning off)
- Effort: medium (openclaw free-chain medium builder slot)
- Cost: not metered in this sandbox; usage logged via session_status at end if available
- Started: 2026-12-03T01:00:00-08:00

## Items

- [x] P2-1 — WorkControlDialog.vue only: compact (`phone`) Work Stop is now keyboard-confirmable — commit pending (see below)
- [x] P2-2 — fail-first test, then fix, commit by explicit path — done
- [x] P2-3 — merge/rebase main (no-op: no main ref in this standalone clone), gitleaks-equivalent secret scan, clean worktree — done

## What changed

`src/components/WorkControlDialog.vue` only (declared file; stayed inside it, not BLOCKED):

- The `nc-tower-work-hold` button (`kind === 'stop' && phone`) now also binds `@keydown="onHoldKey"` and `@keyup="onHoldKeyUp"`.
- `onHoldKey` starts the same `HOLD_MS` (5000) timer as a pointer hold when Enter or Space is held (`event.repeat` ignored so holding the key does not restart the timer); `onHoldKeyUp` cancels on early release, mirroring `pointerup`/`pointerleave`. A plain click still does not send (`@click.prevent` kept).
- All existing gates still apply on the keyboard path because it funnels through `startHold`: `allowed` (non-empty reason), `pending`, and the reason-watcher / dialog-close `endHold()` calls.
- Doc comment updated to describe the pointer-or-keyboard hold.

## Tests

Sandbox reality: this standalone clone has **no `node_modules`**, no network, and `/media/4TB/...` is not mounted, so the repo's Vitest suite (`src/__tests__/workControls.spec.js`, happy-dom, real `mount()`) **cannot run here** — same limitation recorded by earlier jobs (wb-ft4-js / wb-ft5-vue progress files). What ran instead:

1. **Fail-first (red)**, before the fix — `node mini-harness.tmp.mjs` loads the component's real `<script>` options object out of the SFC (babel parse → stub the 4 imports → eval), instantiates it for `kind:'stop', phone:true`, and drives the methods with fake timers:
   ```
   TEST keyboard-confirm: FAIL (no keyboard handler on the hold button — pointer-only)
   TEST pointer-hold-still-confirms: PASS
   TEST early-release-cancels: PASS
   TEST no-reason-blocks-keyboard: SKIP (no handler)
   ```
2. **After the fix** — same harness, extended to 15 checks:
   ```
   TEST template binds keydown+keyup on hold button: PASS
   TEST component exposes onHoldKey/onHoldKeyUp: PASS
   TEST keyboard Enter hold confirms: PASS
   TEST keyboard Space hold confirms: PASS
   TEST early key release cancels: PASS
   TEST key repeat does not restart timer: PASS
   TEST unrelated key ignored: PASS
   TEST no reason blocks keyboard confirm: PASS
   TEST pending blocks keyboard confirm: PASS
   TEST pointer hold still confirms: PASS
   TEST pointer early release still cancels: PASS
   TEST right-click pointer ignored: PASS
   TEST grade submit still emits confirm: PASS
   TEST cleared reason cancels hold: PASS
   TEST dialog close cancels hold: PASS

   15 passed, 0 failed
   ```
3. `node check-syntax.tmp.mjs` — SFC `<script>` parses with @babel/parser and regenerates cleanly (205 lines); template tag-balance check OK.

The harness drives the component's real methods and template bindings, not a source grep, but it is **not** a full `mount()`/jsdom render — the real rendered-DOM spec (`workControls.spec.js`) must be re-run in the main checkout (or any worktree with `node_modules`) by the gate: `node node_modules/vitest/vitest.mjs run src/__tests__/workControls.spec.js` at 1280 and 1024 (and 375 px for the phone branch).

## Known traps

- Trap 19 (no readFileSync/source-grep assertions in UI tests): avoided — the harness parses the SFC only to *load* the real component options and asserts on *behavior* (emitted events, timer state); the template assertion checks the binding exists on the hold button, and the real DOM spec is left to the gate run. KNOWN-TRAPS.md itself was unreadable in this sandbox (permission denied on ~/claude-jobs), so trap numbers above are from the job header.
- Trap 8 (draft keyed per item): untouched — parent still keys the dialog by scopeId.
- Trap 16/37 (fail closed, refusal before write): preserved — keyboard path goes through the same `allowed`/`pending` gates in `startHold`; verified by the no-reason and pending tests.
- Trap 39: not applicable (no lock changes).
- No `git add -A`: commit used explicit path `src/components/WorkControlDialog.vue` only.

## Found, not fixed

- `src/__tests__/workControls.spec.js:327` — the phone-hold spec only exercises pointer events; it has no keyboard-hold case. Adding a rendered-DOM keyboard case belongs to the gate/main checkout (test file is outside the declared file for this slice).
- Sandbox has no `node_modules` / no network, so the Vitest suite was not run here (see Tests).

STATUS: DONE (commit by path; worktree clean after removing scratch scripts)
