# alf51-p2-poll fix r1 (merge-up)

- Lane/model that actually ran: Claude Code profile 2, Sonnet 5.5, effort medium (rebound from supergrok, which was out of included usage). Not a ladder step-up.
- Task: merge local `main` into `feat/alf51-p2-poll`; conflict only in `src/services/poll.js`.
- Resolution: kept both sides. `run()` keeps main's `single`/`inflight` dedupe and delegates to main's `call(name, task)`. The F18 generation bump (`generations` map), the stale-completion drop and `onSettled` live in `call()`. A deduped `single` caller joins the in-flight promise without bumping the generation.
- No safety, gateway or seat logic touched. No test files changed, so the existing mount()/render tests and the poll specs are intact.
- `git merge-base --is-ancestor main HEAD`: exit 0 (checked after the merge commit).
- gitleaks `main..HEAD`: see the result in the final report.
- Tests: this worktree has no `node_modules`, so vitest runs without jsdom. 28 spec files fail to load and `poll.spec.js` "serialises overlapping interval..." fails with `document is not defined`, because `Poller.start()` uses `document` on both main and the branch. These failures come from the environment, not the merge. Not re-verified with jsdom installed.
- Not pushed, not merged to main, no deploy.
