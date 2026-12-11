# th-payload progress
STARTED 2026-12-06T15:27:00-08:00  CAP 80

Known traps that apply: 15, 16, 19, 25, 67.

- [x] F1 — done — 9ed5c36 — inbox_recent {} and [null] still settle Home. Ops alerts keep "warn + critical". An unhealthy container finding still renders. Sanitize was already in af65300. The mount had been frozen on the first All clear because the workboard mock omitted headerInfo.
- [x] F2 — done — 9ed5c36 — containers: [{}] and nas_mounts: [{}] render Needs attention on Home and the widget. Empty lists stay All clear. Usable status / nas.ok checks were already in af65300. Same re-render fix.
- [x] F3 — done — 72042e2d938a0767d9d8a2fe3807f7d232d3cd2e — listAppUpdates marks a listing malformed when any row has no usable id, or the envelope is not a list. assess warns "App update check incomplete". Home shows Needs attention and "listing incomplete", not All clear / up to date. A usable list with no update field stays zero updates and All clear. A usable row's pending update is still reported when a sibling row is rejected.
- [x] FIXROUND — done — bc81b78 — earlier mount settle; superseded for the banner freeze by 9ed5c36 and for the zero-update reading by the F3 commit.

## Found, not fixed
- Home has no "Waiting for health checks" string. The banner is StatusBanner ("All clear" / "Needs attention" / "Critical"). F1 is proved by a settled verdict plus the Ops alerts reason.
- src/services/workboardCommands.js WORKBOARD_VERBS drifts from sidecar/workboard_command.py VERBS. Pre-existing on this branch (not in the th-payload diff). Fails src/__tests__/workboardCommands.spec.js. Out of scope: Work-tab verb allowlist.
STATUS: DONE
