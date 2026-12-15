# nc-tower-tfs-16 land audit — fix round 1 (fix-forward)

Branch fix/nc-tower-tfs-16-fixfwd, from local main 6b60175 (TFS-16 already landed; not reverted).
Audit: rev-nc-tower-tfs-16-landaudit.md — VERDICT FIX NEEDED. Push: not done. No merge, deploy or restart.

## F1 (blocker) — stale snapshot shown as fresh — FIXED
- Cause: `finiteNow` in src/services/dispatchBoard.js did `Number(nowMs)`; `Number(null) === 0`
  is finite, so DispatchBoard's default `nowMs: null` (Work.vue passes none) gave now = 0,
  age 0, stale false, "snapshot 0s old".
- Fix: null, undefined and '' now mean "no clock given" and use `Date.now()`; other
  non-finite values already fell back to `Date.now()`.
- Test: new mount() case in src/__tests__/dispatchBoard.spec.js renders DispatchBoard with NO
  `nowMs` prop and a read_at one hour before the real clock; asserts data-stale="true",
  "stale", "1h old", and not "0s old". Verified it FAILS on the pre-fix service
  (1 failed | 5 passed) and passes with the fix.

## Screenshot (audit finding 2) — RE-TAKEN from the real component
- docs/plans/assets/nc-tower-tfs-16/pipeline.png is now a render of the shipped
  DispatchBoard.vue / SliceCard.vue, mounted under vitest/happy-dom with mock board data
  (9 slices, all seven columns, two rescue lines, "snapshot 1m old"), the DOM and the
  components' compiled styles dumped to HTML, screenshotted by headless google-chrome.
  Chips read the column label, rescue text is "rescued · why · id · at", no "· N slices"
  suffix — i.e. what the code produces. Only NC CSS variables and the chip/muted rules from
  App.vue are hand-stubbed. Recipe: render-pipeline.spec.js in the same directory;
  README.txt rewritten (no longer calls it a harness screenshot).
- Mock data, not live.

## Other audit findings
- Earlier blocker 1 (red freeRouteTab spec): already fixed, confirmed by the audit.
- Earlier blocker 3 (progress claims): test output is now recorded below.
- Minor: Date.now() is evaluated once per computed run; the age re-ages when the board
  refreshes. Left as is (audit: fine if the board polls).

## Tests
`npx --no-install vitest run` (node_modules symlinked from /media/4TB/nc-tower):
Test Files 43 passed (43); Tests 481 passed (481) (480 + the new case). No fasttest used.
