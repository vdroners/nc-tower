# wp-d4 progress: WP-D4 pushdeploy block

Status: slice complete and green on the workboard unittest suite. Proof gaps are listed below.

- [x] `tools/workboard/pushdeploy_state.py`: state.json, scrubbed log tail, ENABLED stat, per-repo `git rev-list --count origin/main..main` (no fetch, 3 s timeout, `GIT_OPTIONAL_LOCKS=0`)
- [x] `collect.py`: `_attach_pushdeploy` adds `board["pushdeploy"]`; a failure leaves the key off
- [x] `tools/workboard/tests/test_pushdeploy_state.py`: 9 tests (missing state gives `enabled: false, last_run: null`; temp git repo with an unfetched upstream commit; git timeout via fake `git`; token masked; `.env` and config never read; collect attach)
- [x] Commit: see `git log` on `feat/wp-d4` (sha is not recorded in this file because the file is part of that commit)

## Results
- `python3 -m unittest discover -s tools/workboard/tests -t tools/workboard/tests`: Ran 569 tests, OK (before merge). After merging main (fix r1): see wp-d4-fix-r1.progress.md, 606 tests OK, 9 focused OK.
- `fasttest` and `fasttest --full`: NOT RUN. It exits with "not an nc-gcs checkout" for this nc-tower worktree. Because there is no full log, `cmp.sh` was not run either.

## Known traps
16 (see KNOWN-TRAPS.md; not read in detail, the block is read-only and fetches nothing). 33: scratch dirs come from `mktemp`/`tempfile.mkdtemp`, nothing is deleted. WT-1 (sanitizer deferred to WP-D5), WT-2 and WT-10 are noted in the reviewer file and not changed here. Traps 27-40 concern PHP/JS seat, lock and record paths and do not touch this slice.

## Found, not fixed, needs Alfred
- `sidecar/workboard.py` `sanitize_workboard` allowlists keys and drops unknown ones, so `pushdeploy` will not reach the written `workboard.json` until WP-D5 adds its sanitizer. This is the planned D5 scope, not done here.
- `fasttest --full` and `cmp.sh` cannot run on a nc-tower worktree; Alfred needs to supply the proof by another route.
- Default repo list is gcs and tower (paths from `~/.local/bin/pushdeploy.py`), hard-coded in `DEFAULT_REPOS`.
