# ALF-62 wp-u0 fix round 1 (merge up with local main)

Blocker from rev-wp-u0.r1.md: `git merge-base --is-ancestor main HEAD` failed. Fixed by merging local `main` into `feat/wp-u0` (no rebase, no force, no reset).

- Merged main SHA: 5a725ea85fd83a666edeaed1363ba2bfb306e7a7
- Merge commit: 379c819 "Merge main into feat/wp-u0"
- `git merge-base --is-ancestor main HEAD` -> exit 0
- Conflict: one file, src/views/Work.vue (two hunks), UI only. Does not touch safety, gateway or seat logic. Resolution: kept both sides. main's "Accepted commands awaiting status" list and its `commandsToCheck` computed now sit inside the `<WorkShell>` slot above the error/loading/board content; our `updatedMs` computed is kept alongside.
- Tests (TMPDIR=/media/4TB/tmp, `npx --no-install vitest run`, no npm install): focused workShell.spec.js + workView.spec.js: 2 files, 30 passed. Full run: 19 files, 268 tests passed (was 16 files / 246 at the gate; main brought new specs). All mount()-based.
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: no leaks found.

## Not done / needs Alfred
- Gate major (trap 30): `fasttest --full` / `cmp.sh` counts do not exist; fasttest refuses nc-tower checkouts (known harness limit, not changed). Vitest counts above are the proof. The `cmp` of the two progress copies is run and prints nothing.
- Minors (aria-live on "Updated", slice-size overage) deferred to U8 / later per the brief.

Known traps: 19/20 (no new tests; existing mount tests re-run, nothing hidden by seat); 25 (no npm install, shared node_modules untouched); 27 (the only ruling item is the merge, done; minors listed above as deferred by the brief); 30 (counts pasted, copies identical, fasttest limit stated); 33 (no rm of tmp). Other listed traps do not touch this merge, which only resolves a UI template conflict.
