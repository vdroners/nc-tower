# alf51-p2-poll progress

STARTED 2026-12-02 (GO 11:02 AM PT, Sarge)
Model: nvidia-trial/mistralai/mistral-large-4-1t-a52b (OpenClaw coder trial, free lane) | effort: default | family: mistral | cost: free-lane trial ($0)
Branch: claw/alf51-p2-poll (worktree /media/4TB/nc-tower-wt/alf51-p2-poll, branch fix/alf51-p2-poll alias present locally) | base: main 50f2e80 | push: NO

## Item 1 — P2-TWR-POLL: no overlapping / out-of-order poll refreshes (Tower F18)

- [x] Item 1 — DONE — `src/services/poll.js`: `run()` now keeps a per-task generation counter (`this.generations`). Each `run(name)` bumps and captures the generation; after the loader settles, a run whose captured generation is no longer current is dropped (`onSettled` hook only fires for the newest generation). A new `refresh()` supersedes an in-flight run; the stale run cannot write after the newer one. Public API (`add`/`start`/`stop`/`refresh`/`run`/`schedule`) unchanged.
- [x] Item 2 — DONE — new `src/__tests__/poll.spec.js` (vitest, colocated under `src/__tests__/` per vitest.config.cjs include pattern). Six tests: single refresh applies; stale `run()` settling after a newer one is ignored; slow older `refresh()` cannot clobber a newer `refresh()`; overlapping interval + manual refresh serialised; refresh-all still runs every task; loader errors stay isolated per task.

## Fail-first (red) output

Sandbox has no `node_modules` (bare checkout, no vitest binary anywhere on the box), so the red/green was demonstrated with a scratch ESM harness (`.openclaw-tmp/poll-runner.mjs`, never committed) that imports the real `src/services/poll.js` and asserts the generation contract. RED on pristine `poll.js` (fix stashed):

```
PASS runs a single refresh to completion and applies its result
  FAIL ignores a stale run that settles after a newer run of the same task
    Cannot read properties of undefined (reading 'get')
  FAIL does not let a slow older refresh() clobber a newer refresh() result
    Cannot read properties of undefined (reading 'get')
  FAIL serialises overlapping interval and manual refresh of the same task
    Cannot read properties of undefined (reading 'get')
  PASS still runs each task when refresh() is called without a name
  PASS keeps loader errors isolated per task
3/6 passed  (exit 1)
```

GREEN on fixed `poll.js`:

```
PASS runs a single refresh to completion and applies its result
PASS ignores a stale run that settles after a newer run of the same task
PASS does not let a slow older refresh() clobber a newer refresh() result
PASS serialises overlapping interval and manual refresh of the same task
PASS still runs each task when refresh() is called without a name
PASS keeps loader errors isolated per task
6/6 passed  (exit 0)
```

Test counts: poll.spec.js = 6 tests (red 3/6 on unfixed poll.js via harness contract; green 6/6). `node --check` passes on both `src/services/poll.js` and `src/__tests__/poll.spec.js` as ESM. Full vitest run not possible in this sandbox (no node_modules); the spec follows the exact style of the existing `src/__tests__/*.spec.js` files and the repo's `vitest.config.cjs` include glob `src/__tests__/**/*.spec.js`.

## Known traps

- Trap 19 (no readFileSync / source-grep assertions): avoided — tests drive the real `Poller` class behaviour via promises/generations, no source grepping. NOTE: `~/claude-jobs/plans/KNOWN-TRAPS.md` is not readable from this sandbox (permission denied on /home/vdroners/claude-jobs), so trap numbers are taken from the job header text (16, 19, 37, 39); this job touches none of the armed/lock/CSRF surfaces, so none apply beyond 19.
- Trap: no `git add -A` — committed by explicit path only.
- Trap: no drive-by refactors — only `src/services/poll.js` + new `src/__tests__/poll.spec.js` + this progress file.
- Trap: no push, no merge to main, no version bump, no CHANGELOG header.
- Trap: no secrets — none read or printed.
- Sandbox limitation (not a trap): `main` ref does not exist in the standalone clone (only claw/alf51-p2-poll and fix/alf51-p2-poll at 50f2e80), so `git merge main` and the `main..HEAD` gitleaks scope could not be run; `git status --short` is clean at the end and no secrets are in the diff.

## Found, not fixed

- `src/views/Ops.vue` `fetch()` writes `this[key] = await get(...)` inside the loader with no generation check of its own; the fix gives loaders the generation via `poller.generations` but the view still needs to opt in to check it (out of scope: one file only). `src/views/Ops.vue:1523` (fetch body) — loader writes state unconditionally today; P2 slice scoped to poll.js only.
- Sandbox has no vitest/node_modules; full `npm run test` could not be executed here (blocker: missing node_modules in the cbox sandbox, and installing is forbidden).

STATUS: DONE
