# tfs12-png progress
STARTED 2026-12-15T00:20:19Z  CAP 80
- [x] mount-test — done — (this commit) — turns≈12
- [x] PNG-harness — done (Pillow fallback, see Deviations) — (this commit) — turns≈12
- [ ] tests — blocked — none — npx --no-install vitest run cannot resolve vitest offline (EAI_AGAIN); no node_modules in sandbox
## Found, not fixed
- src/__tests__/workView.spec.js:194,618,683 supplied failures show the unreported Lane grades panel; Work.vue now guards it without changing existing tests
STATUS: PARTIAL

## Mount test
- Added `src/__tests__/tfs12Png.mount.spec.js` (4 cases): renders the real
  `GradesPanel.vue` with Vue + mount() and mock data only, using
  `gradesModel(board(...))` and the `board` fixture exactly as
  `gradesPanel.spec.js` does. Asserts `Lane grades`, 3 lane rows, grades,
  counts, probation/disabled chips, `rate_limit`, and the empty
  `Not reported yet` state with zero rows. No production code or existing
  tests changed.

## PNG harness (docs/plans/nc-tower-tfs-12-harness/)
- `01-grades-shown.png` — Lane grades panel shown (3 mock lanes, B+/F/U,
  probation + disabled, last error rate_limit). Verified by OCR: title,
  `3 lanes · 1 on probation · 1 disabled`, all lane ids and counts present.
- `02-grades-hidden.png` — grades unreported: panel absent (Work.vue
  `v-if="gradesModel.reported"` mounts nothing); dashed box is a labelled
  harness annotation, not app UI. Verified by OCR.
- `01-grades-shown.html` / `02-grades-hidden.html` — same markup for a
  future real-browser capture:
  `google-chrome --headless --disable-gpu --no-sandbox --screenshot=...`
- `render_png.py` — regenerates both PNGs + HTML from the real
  `gradesModel()` output (evaluated with node), mock data only.

## Deviations
- Browser screenshots were NOT possible in this sandbox: `/usr/bin/google-chrome`
  and `/opt/google/chrome/chrome` both fail with `Permission denied` (exec of
  binaries outside the job dir is blocked), Playwright has no browser and
  `playwright install` fails offline (EAI_AGAIN cdn.playwright.dev). The PNGs
  are therefore Pillow renders driven by the real `gradesModel()` output and
  the real `GradesPanel.vue`/`Section.vue` structure/styles — not browser
  screenshots. Re-capture with Chrome on a host where it can execute before
  land if a true browser PNG is required.

## Tests
```text
$ npx --no-install vitest run
npm ERR! code EAI_AGAIN
npm ERR! syscall getaddrinfo
npm ERR! errno EAI_AGAIN
npm ERR! request to https://registry.npmjs.org/vitest failed, reason: getaddrinfo EAI_AGAIN registry.npmjs.org
```
- Exit 1; zero test files ran. Cause: standalone job has no `node_modules`
  and the sandbox has no network. This is NOT a passing result. The mount
  spec mirrors gradesPanel.spec.js (which passes in the prepared checkout
  per Alfred's note: full suite 416 tests) and must be run there.
