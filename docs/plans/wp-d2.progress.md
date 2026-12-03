# wp-d2 progress: Pipeline and triage blocks

Branch `feat/wp-d2` from `main 46217ae`. Push allowed: NO.

- [x] `tools/workboard/pipeline.py` (new): `build_pipeline` (counts by status/builder, in-flight chains, per-item newest verdict with builder and reviewer family, `superseded`, `ended_at`) and `build_triage` (uncleared `STOP-*`/`PUSHDEPLOY-*`, last 30 `suppressed.jsonl` rows). Commit 90a7122.
- [x] `collect.py`: wires both blocks (`_attach_pipeline`, own cache namespace, any failure leaves blocks absent); `fu-queue-stopped` no longer emitted. 90a7122.
- [x] `sidecar/workboard.py`: allowlist sanitizers `_sanitize_pipeline` / `_sanitize_triage` (WT-1; otherwise the board sanitizer drops the new blocks). 90a7122.
- [x] Tests: `tools/workboard/tests/test_pipeline.py` (12) and updated `test_collect.py`.

## FU queue removal (WT-3, trap 17)
Sarge's r2 ruling (9:36/9:39 AM PT 12/3, plan section 2 and WP-D2) removes the retired FU queue. Only the `fu-queue-stopped` Needs Sarge item is removed here. `.fu-queue.stop` is still read for the compatibility `queues[]` summary. No other control or warning was removed.

## Bounded reads
Directories are listed with `os.scandir` (stat only). Reviews: one open per selected item (8 KB). Triage flags: first 2 KB. Digest: last 64 KB. queue/chains JSON: 2 MB cap. The 3 MB ftq queue is not touched. Tests spy on `open()` with 1,200 triage and 1,200 review files and assert 1 review open, 0 triage opens. Perf test: full collector pass under 8 s (the existing budget in `test_armed.py`) with large state; it ran in well under 1 s.

## Verification
- `python3 -m unittest discover -s tools/workboard/tests`: 572 tests OK.
- `python3 -m unittest sidecar.test_workboard`: 93 OK. `tools/workboard/tests/test_workboard_install.sh`: ok.
- **`fasttest` could not run**: it refuses this worktree ("not an nc-gcs checkout"), so `fasttest` and `fasttest --full` were NOT run, and `cmp.sh` was not found on PATH. Counts above are from direct unittest runs.

## Known traps
16 and WT-2: blocks omitted when the source is absent, never zero. 17/WT-3: see ruling above. WT-1: sanitizers added with a test. WT-10: ids matched against `^[a-z0-9][a-z0-9._-]{0,79}$`, test uses `alf51-p1-oest-fix-r2`, no SHAs emitted. WT-12: no shared page fixture exists yet (that is D5); tests build synthetic files shaped like the live ones. 27: all ruling items done. 28-29, 34-40, 63 do not apply (no seat/lock/blob writes).

## Found, not fixed — needs Alfred
- `fasttest` / `cmp.sh` unavailable for this worktree (see above).
- `superseded` is a heuristic (a later `-rN` / `-fix-rN` sibling, status `superseded`, `superseded_by`, or "superseded" in the note). Worth confirming against Sarge's idea of superseded.
- `triage` flag ids are the file name lower-cased (`stop-alf51-a`), not the raw name.

## Fix round 1 (merge up with main)
- Merged local `main` `1bde0f8` into the branch (merge commit `c6c6e2a`), clean; `merge-base --is-ancestor main HEAD` exit 0.
- Fresh counts: `test_pipeline` 12 OK; `discover -s tools/workboard/tests` 590 OK; `sidecar.test_workboard` 93 OK; gitleaks no leaks.
- Details: `docs/plans/wp-d2-fix-r1.progress.md`.
