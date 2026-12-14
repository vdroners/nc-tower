# alf28-tuholdui progress (PNG rescue, branch feat/tuholdui-png-rescue)

## Harness PNGs (docs/plans/alf28-tuholdui-harness/)
Rendered from THIS branch with headless Chrome 158 against a webpack bundle of the real
App.vue (page=work) + Work.vue + HeldMergeBatches.vue. Data is mock only
(mock-board.js; `@nextcloud/axios` aliased to mock-axios.js). No network, no live data.
No production code or existing tests changed.

- work-view-held-batches-desktop.png (1280x1700, md5 2c30c5be1bb5cb21caa802b67b7656ac):
  Work page, "Ready to merge (held)" section open: summary "2 batches · 4 held · 1 ready to merge",
  "as of" line, batch a08in (1 of 2 ready; one pass, one fix_needed job), batch wb (ready badge),
  and the Ungrouped list (solo-hold, pass).
- work-view-held-batches-narrow.png (420x2000, md5 1ee7e62f0420b6c1c9f153da36fbc628): same page at phone width.

Caveat (honest display): Nextcloud's theme CSS variables are not present outside a live
Nextcloud, so chips and cards look plainer than on a real server (e.g. the warn chip colour
is not visible). The layout and content are what the components really render. The earlier
nc_tower-apps/system PNGs in git history (6bca511) are of unrelated pages and are not
used as evidence here.

## Tests (npx --no-install vitest run alf28Holds workboard workControls workView specs)
Test Files 4 passed (4); Tests 115 passed (115). happy-dom prints AbortError noise at
teardown; exit is clean. node_modules was symlinked from a sibling worktree (git-ignored).

Commit sha: see `git log -1` on feat/tuholdui-png-rescue (recorded below).

PNG commit sha: dcc6713
