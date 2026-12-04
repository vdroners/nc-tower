# wp-u1 fix round 1 (ALF-62, feat/wp-u1)

## Result
- [x] Merge up: local `main` (c707e11, includes feat/wp-d4) merged into the branch (no rebase/force). `git merge-base --is-ancestor main HEAD` exits 0. One conflict, `src/views/Work.vue` (main wrapped the page in `WorkShell`); resolved by keeping the WorkShell wrapper and placing WorkStatusBar / NeedsYou / FreeRouteStrip inside it. No safety, gateway or seat logic touched. One WP-U1 test (`ticks the countdown...`) looked up the strip one level too shallow after the WorkShell wrapper; it now finds the component recursively.
- [x] Item 1, Needs Sarge on the Work page: DONE. `Work.vue` emits `needs-sarge-count` (null when the board cannot be read, shown as "?") next to the unchanged `problem-count`; `App.vue` listens and still does not poll the board on Work (WT-4/WT-6, one snapshot). The Work-tab Needs Sarge badge and the tab groups come from the folded nav (read from `feat/alf28-tunav`, not stacked on it).
- [x] Item 2, complete Ops CRIT count: DONE. `src/services/opsAttention.js` lists every `assess()` input Ops uses (host, containers, SMART, SMART history, GPU, fans, inbox, backup, storage/RAID, posture/cert, kernel log, hardware, NC jobs/setup checks/bruteforce/shares, packages, system). Other pages fetch it all every 30 s; the Ops page itself emits `ops-crit-count` from its verdict (no second poll). If some feed fails and no CRIT is found the badge shows "?", never zero. App updates are left out (WARN only).
- Tests (mount, no source greps): `src/__tests__/navAttention.spec.js`, 14 cases. Work page with 2 asks shows badge "2" with one board poll; no asks hides it; unreadable board shows "?". Ops CRIT via SMART, GPU, RAID, certificate, kernel log, setup check each shows "1" with inbox/containers/host clean; one failing feed keeps the count; clean = no badge; failed feed only = "?"; Ops page real component shows 1 with one `/tower/smart` call; clean Ops page = no badge.

## Proof (Tower worktree, TMPDIR=/media/4TB/tmp, no npm install)
- merged main SHA: c707e11fa6de9261f22b07c0afc4dd64fb0d504e
- Focused `npx --no-install vitest run src/__tests__/navAttention.spec.js src/__tests__/workNeedsYou.spec.js src/__tests__/appNavBadge.spec.js`: Test Files 3 passed (3), Tests 30 passed (30).
- Broader `npx --no-install vitest run`: Test Files 21 passed (21), Tests 293 passed (293).
- gitleaks `--log-opts=main..HEAD`: no leaks found (run before the fix commit; rerun result in the final summary).
- Progress copies: `cmp` of both pairs, output empty (checked after the last edit).

## Known traps
19 (all new tests mount App/Work/Ops, no source greps); 20 (Ops and Work are mounted for real so the badges are not passing because they are hidden); 25 (no npm install, shared node_modules untouched); 27 (both folded items done, none left open); 30 (Tower-worktree vitest counts and cmp above, no invented fasttest); 32 (merged current main so WP-D4 and this slice are tested together).
