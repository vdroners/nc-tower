# alf51-p2-sort fix r1 (merge-up)

- Lane/model that ran: Claude Code profile 2, Sonnet 5.5, effort medium (rebound from supergrok).
- Merged local `main` into `fix/alf51-p2-sort` (merge commit, no rebase/force).
- Conflict: `src/components/DataTable.vue` only (not safety/gateway/seat).
- Resolution: kept main's typed comparators (`sortType`, `sortBy`, version/epoch/ip/bytes) and this branch's `compareCell`; main's `auto` comparator now delegates to `compareCell`, so the branch's version/ISO-timestamp handling still applies to untyped columns. `sorted` uses main's `compare(...)`.
- Tests: `dataTableSort.spec.js` (9) and `dataTableTypedSort.spec.js` (8) mount the component and pass; none weakened or skipped. Full suite not run: this worktree has no installed node_modules (used temporary symlinks, removed).
- No push, no deploy, no version bump.
