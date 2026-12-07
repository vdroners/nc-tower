# th-payload progress
STARTED 2026-12-06T15:27:00-08:00  CAP 80
- [x] F1 — done — af65300 — turns≈12 — Home.vue opsAlertCount sanitizes inbox_recent ({}, [null]); mounted Home tests for both payloads
- [x] F2 — done — af65300 — turns≈12 — health.js rows()/usableContainer/usableNasMount: containers:[{}] and nas_mounts:[{}] warn instead of All clear; valid empty lists stay complete; mounted Home + Widget tests
- [x] F3 — done — af65300 — turns≈12 — appstoreOcs.js usableAppRow rejects rows without a string id; valid no-update listing preserved; OCS envelope tests
## Found, not fixed
- src/views/Home.vue:188 — banner "Waiting for health checks" string not present on current main (banner is StatusBanner busy/Refreshing…); F1 addressed via updatedAt/stall-free render instead
- KNOWN-TRAPS.md at /home/vdroners/claude-jobs/plans/ unreadable from sandbox (outside workspace); no trap numbers could be listed
STATUS: DONE
