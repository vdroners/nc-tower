# alf28-turouteui progress (PNG-harness continuation)
STARTED 2026-12-14T06:52:00 CAP 80
- [x] harness PNGs — done — see commit sha below

## Setup note
This branch did not contain the slice (feat/alf28-turouteui, 60ad10e was not an ancestor), so it was merged in locally first (no production code or test edits by this slice). node_modules is a symlink to a sibling worktree's install (git-ignored, not committed).

## PNGs (real headless Chrome 158 screenshots, mock data only, no network)
Real App.vue + Work.vue + WorkHeader.vue rendered via webpack harness in docs/plans/alf28-turouteui-harness/ (`build.sh` rebuilds). Mock routes copied from alf28RouteStrip.spec.js. Nextcloud global CSS is absent, so styling is plain; the content is what the real components emit.
- docs/plans/alf28-turouteui-harness/01-desktop-route-strip.png — 1280px Work header with route strip: SuperGrok 3/20 (CLI-reported cost), Cursor 40% [warn/stale], Claude paused until Thu 3 Dec 4 AM PT, OR 800/1000 left, Gemini 4 today, Nvidia unknown: no lanes for provider.
- docs/plans/alf28-turouteui-harness/02-phone-route-line.png — 420px: one compact line with the same facts plus "costs CLI-reported".
- docs/plans/alf28-turouteui-harness/03-no-routes-control.png — control, routes absent: strip hidden, no "0 routes"; header otherwise unchanged.
PNG commit sha: 95480e15e1149f7920feea2a9fcb55e2d61a414d (docs(harness): alf28-turouteui PNGs); recorded here in a follow-up commit.

## Tests (npx vitest run, this branch)
- alf28RouteStrip.spec.js: 5 passed (5)
- full suite (after main merge 965da83): Test Files 40 passed (40), Tests 465 passed (465)

## Found, not fixed
- Desktop strip renders as bare text without Nextcloud CSS, so chip/bar styling is not visible in these PNGs.
STATUS: DONE
