# ALF-51 P1-TWR-STACKAUTH

Model: gpt-6.2-sol | Effort: medium | Family: Codex | Cost: unavailable in this session

| Item | Status | Commit |
| --- | --- | --- |
| 1. Pinned-file stack authorization | done | 51c59b4 |
| 2. Fail-first regression tests, fix and commit | done | 51c59b4 |
| 3. Main integration, gitleaks and clean worktree | done (round 4 merge) | see merge commit |

- [x] 1. Pinned-file stack authorization (commit 51c59b4)
- [x] 2. Fail-first regression tests, fix and commit (commit 51c59b4)
- [x] 3. Main integration, gitleaks and clean worktree (round 4: local main merged; earlier "verified 51c59b4" claims were stale)

Items 1 and 2 form one change. The regression tests ran against the base before the fix.

Test counts: fail-first 7 failed, 4 passed. Fixed: 11 focused tests passed and 165 sidecar tests passed.

## Fail-first output

```text
F.FF.FFF.F.                                                              [100%]
=================================== FAILURES ===================================
____ StackAuthorizationTests.test_absent_pins_disable_actions_and_inventory ____
test_stack_auth.py:117: in test_absent_pins_disable_actions_and_inventory
    self.assertEqual(result.get("error"), "forbidden_or_missing_file")
E   AssertionError: None != 'forbidden_or_missing_file'
_ StackAuthorizationTests.test_detached_job_rejects_unpinned_file_before_creating_state _
test_stack_auth.py:51: in test_detached_job_rejects_unpinned_file_before_creating_state
    self.assertEqual(result, {"ok": False, "error": "forbidden_or_missing_file", "http": 403})
E   AssertionError: {'ok': False, 'error': 'nsenter_missing', 'http': 503} != {'ok': False, 'error': 'forbidden_or_missing_file', 'http': 403}
E   - {'error': 'nsenter_missing', 'http': 503, 'ok': False}
E   ?            ^^  ^^                    ^
E
E   + {'error': 'forbidden_or_missing_file', 'http': 403, 'ok': False}
E   ?            ^^^^^^^  ^^         +++++           ^
_______ StackAuthorizationTests.test_direct_action_rejects_unpinned_file _______
test_stack_auth.py:32: in test_direct_action_rejects_unpinned_file
    self.assertEqual(result.get("error"), "forbidden_or_missing_file")
E   AssertionError: None != 'forbidden_or_missing_file'
_______ StackAuthorizationTests.test_inventory_offers_only_pinned_files ________
test_stack_auth.py:111: in test_inventory_offers_only_pinned_files
    self.assertEqual([Path(row["file"]).relative_to(self.root) for row in rows], [Path("compose.yaml")])
E   AssertionError: Lists differ: [PosixPath('compose/compose.extra.yaml'), PosixPath('compose.yaml')] != [PosixPath('compose.yaml')]
E
E   First differing element 0:
E   PosixPath('compose/compose.extra.yaml')
E   PosixPath('compose.yaml')
E
E   First list contains 1 additional elements.
E   First extra element 1:
E   PosixPath('compose.yaml')
E
E   - [PosixPath('compose/compose.extra.yaml'), PosixPath('compose.yaml')]
E   + [PosixPath('compose.yaml')]
_ StackAuthorizationTests.test_missing_directory_and_symlink_pins_are_refused __
test_stack_auth.py:132: in test_missing_directory_and_symlink_pins_are_refused
    self.assertEqual(result.get("error"), "forbidden_or_missing_file")
E   AssertionError: None != 'forbidden_or_missing_file'
_ StackAuthorizationTests.test_recreate_checks_pin_before_pull_or_reconstruction _
test_stack_auth.py:68: in test_recreate_checks_pin_before_pull_or_reconstruction
    self.assertEqual(result.get("error"), "forbidden_or_missing_file")
E   AssertionError: None != 'forbidden_or_missing_file'
_ StackAuthorizationTests.test_recreate_with_incomplete_compose_metadata_is_refused _
test_stack_auth.py:80: in test_recreate_with_incomplete_compose_metadata_is_refused
    self.assertEqual(result.get("error"), "compose_metadata_incomplete")
E   AssertionError: None != 'compose_metadata_incomplete'
=========================== short test summary info ============================
FAILED test_stack_auth.py::StackAuthorizationTests::test_absent_pins_disable_actions_and_inventory
FAILED test_stack_auth.py::StackAuthorizationTests::test_detached_job_rejects_unpinned_file_before_creating_state
FAILED test_stack_auth.py::StackAuthorizationTests::test_direct_action_rejects_unpinned_file
FAILED test_stack_auth.py::StackAuthorizationTests::test_inventory_offers_only_pinned_files
FAILED test_stack_auth.py::StackAuthorizationTests::test_missing_directory_and_symlink_pins_are_refused
FAILED test_stack_auth.py::StackAuthorizationTests::test_recreate_checks_pin_before_pull_or_reconstruction
FAILED test_stack_auth.py::StackAuthorizationTests::test_recreate_with_incomplete_compose_metadata_is_refused
7 failed, 4 passed in 0.14s
```

Known traps: 16 (missing or invalid pins refuse with a visible error), 21 (run regression tests before editing production code), 29 (audit every Compose writer), 30 (mirror the progress file and record test counts), 37 (authorize before any Docker mutation or detached job state write), 60 and 69 (check configuration wiring and report deployment verification limits), 75 (record completion with checkboxes).

## Verification (round 4, supersedes earlier rounds)

- Earlier rounds recorded verification only and did not integrate main; the branch was 82 commits behind local `main`. Round 4 ran `git merge main` (merge commit, no rebase, no force). `git merge-base --is-ancestor main HEAD` now succeeds.
- Merge conflict: one, in `sidecar/app.py` `job_start`. This branch returned 403 for `forbidden` / `forbidden_or_missing_file`, else 400. Main added a status map that also covers the backup-script errors. Resolution: kept main's map, which already contains `forbidden_or_missing_file: 403`, so both intents hold.
- Semantic adaptation: main (merged texec work) removed the direct `stacks_mutate`; stack actions now go only through `job_start("stack-action")`. `test_stack_auth.py` direct-action tests now call `job_start` / `_job_argv`. `test_ops_jobs.py` fixture now sets `COMPOSE_FILES` instead of the removed `COMPOSE_DIRS`.
- Configuration wiring: `README.md`, `sidecar/.env.example`, `sidecar/docker-compose.yml` use `NC_TOWER_COMPOSE_FILES` (correction, round 5: `docker-compose.yml` still interpolated the retired `NC_TOWER_COMPOSE_DIRS` until fix r5; now fixed and covered by `ComposeManifestWiringTests`). `sidecar/docker-compose.lab.yml` passes `NC_TOWER_COMPOSE_FILES` through from the environment; the old directory list is removed and operators must pin exact files (empty means fail-closed). `src/views/Ops.vue` stack summary no longer says "pinned dirs".
- Tests from `sidecar/` with `TMPDIR=/media/4TB/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider`: `test_stack_auth.py` + `test_ops_jobs.py` 15 passed; full sidecar suite 183 passed. One run showed a transient `test_parity.py` disk statvfs mismatch (live filesystem usage drift); it passed on re-run.
- The host `fasttest --full` targets GCS and Fleet Ops and creates Docker containers; not run. Live deployment not exercised.
- Gitleaks v8.21.2 (docker) on `main..HEAD`, including the merge commit: 6 commits scanned, no leaks found. Worktree clean after the final commit.
- Both sidecar launch manifests pass the sidecar environment through. Deployment must supply explicit pins and mounts.

## Compose write paths

| Entry point | Trigger | Gate | Regression test |
| --- | --- | --- | --- |
| `POST /stacks/{up,down,restart,pull,rebuild}` via `job_start("stack-action")` | Human, CSRF-protected Tower POST | Sidecar token, exact pin in `_job_argv` before job state or launch | Unpinned refusal, pinned argv, absent/missing/symlink pins |
| `POST /containers/<name>/recreate` via `container_recreate` | Human | Sidecar token, container allowlist, exact pin before Compose-backed pull or recreate | Unpinned and incomplete refusal, Compose argv, regular recreation |

The Ops stack inventory (`stacks()`) uses the same resolver. Line numbers omitted deliberately: they shifted after the main merge.

## Found, not fixed

- `_compose_recreate_target` takes the first file from multi-file Compose metadata, as on the base.
