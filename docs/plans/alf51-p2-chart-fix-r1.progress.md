# alf51-p2-chart fix r1 (merge-up)

- Lane actually run: Claude Code profile 2, Sonnet 5.5, effort medium (rebound from supergrok, SuperGrok out of usage).
- Merged local `main` into `feat/alf51-p2-chart`; one conflict, `src/components/TowerChart.vue` (render() dataset colours).
- Resolution: kept the branch's "caller's set spread last" defaults and comment, and main's `canvasColour` border/fill logic (a fill-only series gets a matching border; a second series without colour uses the text colour). Main's logic is a superset of the branch's index>0 nudge, so nothing was dropped.
- No safety, gateway or seat logic touched. No tests removed or weakened.
- Tests: not run. No node_modules in this worktree, and jest fails on babel config via npx. Needs rerun by the reviewer.
- Not pushed. Commit trailer per dispatcher header.
