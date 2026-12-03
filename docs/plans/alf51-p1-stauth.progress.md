# ALF-51 P1-TWR-STACKAUTH

Model: gpt-6.2-sol | Effort: medium | Family: Codex | Cost: unavailable in this session

| Item | Status | Commit |
| --- | --- | --- |
| 1. Pinned-file stack authorization | done | 51c59b4 |
| 2. Fail-first regression tests, fix and commit | done | 51c59b4 |
| 3. Main integration, gitleaks and clean worktree | done | 51c59b4 (verified revision) |

- [x] 1. Pinned-file stack authorization (commit 51c59b4)
- [x] 2. Fail-first regression tests, fix and commit (commit 51c59b4)
- [x] 3. Main integration, gitleaks and clean worktree (verified commit 51c59b4)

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

## Verification

- Rebase at start and merge at finish both found the branch current with local main (`84b5e17`).
- Post-merge sidecar run in the worktree: `TMPDIR=/media/4TB/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider` from `sidecar/`. Result: 165 passed.
- The host `fasttest --full` targets GCS and Fleet Ops PHP/JS and creates Docker containers. This sidecar-only job used the complete sidecar pytest suite and `cmp` for the progress copies.
- Gitleaks against `main..HEAD`: no leaks found. Worktree clean at the verified revision.
- Both sidecar launch manifests pass the sidecar environment through. The lab mounts the stack paths read-only at their host paths. Deployment must supply explicit pins and appropriate mounts. Live execution was outside this job.

## Compose write paths

| Entry point | Trigger | Client or proxy gate | Sidecar gate | Regression test |
| --- | --- | --- | --- | --- |
| `sidecar/app.py:2999` direct stack action | Human | Ops confirmation, CSRF-protected Tower POST | Sidecar token and exact pin before Docker | Direct refusal and pinned restart argv |
| `sidecar/app.py:2971` detached stack job | Human request, detached execution | CSRF-protected Tower POST | Sidecar token and exact pin before job state or launch | Detached refusal and pinned pull argv |
| `sidecar/app.py:2977` container recreate | Human | CSRF-protected Tower POST | Sidecar token, existing container allowlist, exact pin before Compose-backed pull or recreate | Unpinned and incomplete refusal, Compose argv, regular container recreation |

The Ops stack inventory uses the same resolver to show only usable pins.

## Found, not fixed

- `README.md:123` still lists the former directory setting. The replacement is documented in the capability matrix.
- `src/views/Ops.vue:217` still says “pinned dirs” in the stack summary.
- `sidecar/app.py:1491` Compose-backed recreate takes the first file from multi-file Compose metadata, as on the base.
