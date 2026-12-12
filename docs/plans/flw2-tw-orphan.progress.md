# flw2-tw-orphan progress
STARTED 2026-12-12T00:45:00-08:00  CAP 80
- [x] flw2-tw-orphan — done — (this commit) — turns≈14
  - sidecar/app.py: `_remove_compose_orphans` runs only after a failed
    Compose recreate restore, in `_recreate_failed` (compose target only).
    Candidates come from `docker ps -a --format "{{json .}}"` filtered to
    names exactly `<12 hex>_<name>` whose id starts with those 12 hex chars;
    each is re-verified by container-typed id inspect (name, not-running,
    real Compose labels) before a plain `docker rm <id>` (never `-f`, never
    a name or an untyped by-name inspect). The previous container id and
    whatever is under the name after restore are excluded. Project/service
    come from the recreated container's verified Compose labels
    (`compose_target`). Removed/refused/failed are audited
    (`orphan_removed`, `orphan_refused`, `orphan_remove_failed`,
    `orphan_cleanup`); failure responses gain `orphans_removed` (only for
    Compose failures). Success and reconstructed (`docker run`) paths are
    untouched — no orphan lookup.
  - sidecar/test_container_recreate.py: FakeDocker gained a `ps -a` listing
    and a compose `timeout` mode; 7 new cases in ComposeRecreateTests —
    non-zero exit removes the matching stopped orphan and keeps the
    restored previous container (audit + response asserted; plain `rm`,
    no `-f`); timeout removes it; wrong id prefix kept; other Compose
    labels kept; running kept; restore failure (previous still sitting
    under its `<old-id12>_<name>` rename) never removes the previous
    container; Compose success does no orphan lookup (`ps` absent,
    `orphans_removed` absent).

## Fail-first (new tests before the app.py change)
```
FAILED ...::test_compose_timeout_removes_matching_stopped_orphan
FAILED ...::test_failed_compose_removes_matching_stopped_orphan_and_keeps_previous
FAILED ...::test_failed_compose_restore_failure_never_removes_the_previous_container
FAILED ...::test_orphan_whose_id_does_not_start_with_the_name_prefix_is_kept
FAILED ...::test_orphan_with_other_compose_labels_is_kept
FAILED ...::test_running_orphan_is_kept
6 failed, 26 passed in 0.43s   (KeyError: 'orphans_removed' — feature absent)
```

## Final test output
```
$ cd sidecar && python3 -m pytest -q -p no:cacheprovider test_container_recreate.py
................................                                         [100%]
32 passed in 0.28s

$ cd sidecar && python3 -m pytest -q -p no:cacheprovider
290 passed, 24 errors in 5.23s
```
Baseline (changes stashed): `283 passed, 24 errors`. The 24 errors are
pre-existing sandbox socket errors (`PermissionError: [Errno 1] Operation
not permitted` in HTTP-route tests) — unchanged, none are in
test_container_recreate.py. +7 passed, +7 new tests, no new failures.

## Found, not fixed
- (none noted)
STATUS: DONE
