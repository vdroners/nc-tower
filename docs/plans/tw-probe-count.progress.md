# tw-probe-count progress
STARTED 2026-12-05T14:45:00-08:00  CAP 80
- [x] nc_tower-20 — done — aec6b62 (imported prior lane: dedupe probe counts, keep probe rows), 34b1e4f (reset probesFailed on successful round so recovery works; spec rebuilt on findTools child-instance idiom with real failing-fetch recovery case), 390975c (scope assertions to configured links, excluding built-in informational tiles) — turns≈12
## Found, not fixed
- src/views/Tools.vue:150 dotFor marks a reachable-but-superseded tile 'idle' while metaFor says 'up' — mixed signal, cosmetic
- scripts/check-template-refs.mjs cannot run in the job sandbox (no node_modules; ERR_MODULE_NOT_FOUND at import) — pre-existing environment limit, not a code defect
- node_modules symlink supplied by test harness is not readable/executable inside cbox (EACCES) — full suite needs harness verification
STATUS: DONE
