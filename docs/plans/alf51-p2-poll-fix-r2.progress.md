# alf51-p2-poll fix round 2 (gate: rev-alf51-p2-poll-fix-r1.r1)

- F1: Poller.run() now never overlaps runs of one task. While a run is active,
  further calls share a single queued follow-up that starts after the active run
  settles, so loaders that write state directly (Ops Host) end on the newest
  response. `single` tasks still share the in-flight run. Public API unchanged
  (add/start/stop/refresh/run/onSettled); `launch()` is a new internal helper.
- F2: poll.spec.js now covers interval + manual refresh through the public API
  with a loader that writes state directly (no generation check). Three of the
  new tests fail on the previous poll.js and pass now. Old tests that relied on
  concurrent runs were replaced. A minimal `document` stand-in keeps the spec
  runnable without happy-dom.
- F3: copied docs/plans/alf51-p2-poll.progress.md to ~/claude-jobs/.

## Proof (TMPDIR=/media/4TB/tmp, no npm install)
- `npx --no-install vitest run src/__tests__/poll.spec.js`: 7 passed.
- Broader `npx --no-install vitest run`: other specs fail to load on the
  unresolved package imports such as `vue` (the worktree has no node_modules;
  the reviewer saw the same class of failure on main). Not caused by this change.
- `node --check` clean on both changed JS files; `git diff --check` clean.
