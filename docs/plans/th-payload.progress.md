# th-payload progress
STARTED 2026-12-06T15:27:00-08:00  CAP 80
- [x] F1 — done — af65300 — turns≈12 — Home.vue opsAlertCount sanitizes inbox_recent ({}, [null]); mounted Home tests for both payloads
- [x] F2 — done — af65300 — turns≈12 — health.js rows()/usableContainer/usableNasMount: containers:[{}] and nas_mounts:[{}] warn instead of All clear; valid empty lists stay complete; mounted Home + Widget tests
- [x] F3 — done — af65300 — turns≈12 — appstoreOcs.js usableAppRow rejects rows without a string id; valid no-update listing preserved; OCS envelope tests
- [x] FIXROUND — done — bc81b78 — turns≈20 — mountWith now awaits Home.refresh() so nas_mounts:[{}] is judged after smart settles (was All clear); OCS cases use vi.importActual so the file-level mock no longer stubs listAppUpdates (valid no-update listing was 0)
## Found, not fixed
- src/views/Home.vue:188 — banner "Waiting for health checks" string not present on current main (banner is StatusBanner busy/Refreshing…); F1 addressed via updatedAt/stall-free render instead
- KNOWN-TRAPS.md at /home/vdroners/claude-jobs/plans/ unreadable from sandbox (outside workspace); no trap numbers could be listed
- src/services/workboardCommands.js:19 — WORKBOARD_VERBS drifts from sidecar/workboard_command.py VERBS (retired fu_queue_*/reorder_queue/approve_deploy still listed, pushdeploy_pause/revoke_overage missing); pre-existing, fails src/__tests__/workboardCommands.spec.js:63. Fix needs the Work-tab retired-verb slice (src/views/Work.vue:34,40,119,782 + src/__tests__/workControls.spec.js) — out of this slice's scope.
STATUS: DONE
