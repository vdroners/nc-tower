# alf51-p1-tlong — P1-TWR-LONGOPS

Builder: Codex | Model: gpt-6.2-sol | Effort: medium | Family: GPT | Cost: unavailable from this session

- [x] 1. Run long Ops actions as detached jobs with durable status | done | commit 6467aa733d5f6db1c679034b4c8ba5a692cdd024
- [x] 2. Fail-first tests with real Vue mount, implementation, and commit by path | done | commit 6467aa733d5f6db1c679034b4c8ba5a692cdd024
- [x] 3. Integrate local main, re-run specs, scan with gitleaks, and verify a clean worktree | done | main `43bd5c137fdd9740e20cd8597202e4c31d2b5a92` merged | sidecar 4 passed, targeted Vitest 4 passed in 1 file, related Vitest 160 passed in 13 files

Test counts before commit: Tower Vitest 240 passed in 16 files, including 4 jsdom mounts at 1280 and 1024 px. Sidecar unittest 167 passed, including 4 detached-job tests. Tower has no PHPUnit config or vendor runner. The host PHP shim uses Docker exec, so PHP verification is limited to inspection of the three proxy timeout changes.

Known traps: 15–16 (confirmed status and visible poll failures), 19–21 (real rendered confirmation and status, baseline red), 25 (shared dependency directories read only), 30 (mirror verification log), 33 (unique scratch dirs), 37 and 74 (preserve existing token, admin and CSRF boundaries before enqueue), 60 (check systemd flags and host-path bind mapping, execute the generated inner shell only with a temporary fixture), 75 (checkbox item status).

Found, not fixed:
- sidecar/app.py:1508 — Container recreate still uses a synchronous command sequence, separate from the three F14 actions using the established host job types.
- src/__tests__/workControls.spec.js:444 — Existing Work controls suite emits a modal focus-trap warning, with all assertions passing.

## Fail-first on local main

Vitest (jsdom, 1280 and 1024 px) against scratch sources from the original local main commit and sidecar request fixtures.

```text
 ❯ src/__tests__/opsLongJobs.spec.js (4 tests | 4 failed) 4550ms
     → expected '' to contain 'Running'
     → expected '' to contain 'Failed (exit 5)'
     → expected '' to contain 'Running'
     → expected '' to contain 'Failed (exit 5)'
AssertionError: expected '' to contain 'Running'
AssertionError: expected '' to contain 'Failed (exit 5)'
 Test Files  1 failed (1)
      Tests  4 failed (4)
FEFFFFF
======================================================================
ERROR: test_launch_failure_remains_visible_by_id (test_ops_jobs.OpsJobsTests.test_launch_failure_remains_visible_by_id)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 111, in test_launch_failure_remains_visible_by_id
    self.assertEqual(response["error"], "systemd_run_failed")
                     ~~~~~~~~^^^^^^^^^
KeyError: 'error'

======================================================================
FAIL: test_backup_wrapper_records_fixture_process_exit (test_ops_jobs.OpsJobsTests.test_backup_wrapper_records_fixture_process_exit)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 84, in test_backup_wrapper_records_fixture_process_exit
    self.assertEqual(code, 202, started)
AssertionError: 200 != 202 : {'ok': True, 'script': '/tmp/tmpufapxlsy/bin/backup.sh', 'exit': 0, 'stdout': '', 'stderr': ''}

======================================================================
FAIL: test_legacy_ops_paths_accept_immediately_and_persist_results (test_ops_jobs.OpsJobsTests.test_legacy_ops_paths_accept_immediately_and_persist_results) (kind='stack-action')
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 62, in test_legacy_ops_paths_accept_immediately_and_persist_results
    self.assertEqual(code, 202, started)
AssertionError: 200 != 202 : {'ok': True, 'action': 'rebuild', 'file': '/tmp/tmpsf9lzoz0/compose.yaml', 'exit': 0, 'stdout': '', 'stderr': ''}

======================================================================
FAIL: test_legacy_ops_paths_accept_immediately_and_persist_results (test_ops_jobs.OpsJobsTests.test_legacy_ops_paths_accept_immediately_and_persist_results) (kind='image-pull')
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 62, in test_legacy_ops_paths_accept_immediately_and_persist_results
    self.assertEqual(code, 202, started)
AssertionError: 200 != 202 : {'ok': True, 'image': 'fixture/widget:1', 'exit': 0, 'stdout': '', 'stderr': ''}

======================================================================
FAIL: test_legacy_ops_paths_accept_immediately_and_persist_results (test_ops_jobs.OpsJobsTests.test_legacy_ops_paths_accept_immediately_and_persist_results) (kind='backup')
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 62, in test_legacy_ops_paths_accept_immediately_and_persist_results
    self.assertEqual(code, 202, started)
AssertionError: 200 != 202 : {'ok': True, 'script': '/tmp/tmpsf9lzoz0/bin/backup.sh', 'exit': 0, 'stdout': '', 'stderr': ''}

======================================================================
FAIL: test_rejected_requests_do_not_create_jobs_or_run_commands (test_ops_jobs.OpsJobsTests.test_rejected_requests_do_not_create_jobs_or_run_commands) (path='/stacks/up', body={'file': '/tmp/tmphajs1cqz/compose.yaml', 'service': '--bad'})
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 103, in test_rejected_requests_do_not_create_jobs_or_run_commands
    self.assertEqual(self.request("POST", path, body, authorized)[0], expected)
AssertionError: 200 != 400

======================================================================
FAIL: test_rejected_requests_do_not_create_jobs_or_run_commands (test_ops_jobs.OpsJobsTests.test_rejected_requests_do_not_create_jobs_or_run_commands)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/tmp/alf51-p1-tlong-sidecar-base.rfQZl8/sidecar/test_ops_jobs.py", line 105, in test_rejected_requests_do_not_create_jobs_or_run_commands
    self.run.assert_not_called()
  File "/usr/lib/python3.12/unittest/mock.py", line 905, in assert_not_called
    raise AssertionError(msg)
AssertionError: Expected '_run' to not have been called. Called 1 times.
Calls: [call(['/usr/bin/docker', 'compose', '-f', '/tmp/tmphajs1cqz/compose.yaml', 'up', '-d', '--bad'], timeout=180)].

----------------------------------------------------------------------
Ran 4 tests in 0.020s

FAILED (failures=6, errors=1)
```

## Final verification

- `git merge main` reported already up to date. `git merge-base --is-ancestor main HEAD` exited 0 at 8d937f3e06344cea905abd25d5c6c3ceb12e1c20.
- Full Tower Vitest rerun passed 240 tests across 16 files.
- Full sidecar unittest rerun passed 167 tests.
- The implementation range passed gitleaks before the progress commit. Final verification repeats the scan across the full branch and compares both progress files.
- Systemd and Docker were verified through fixtures and static host checks only. Cost is unavailable in session telemetry.

## Round 1 mergetest fix

- Done in `82fa027`. The long jobs spec inherits Tower's `happy-dom` configuration. All 4 targeted tests passed in 1 file.
- `fasttest` and `fasttest --full` exited 1 because the helper requires an NC GCS checkout. The direct Tower suites matched the prior Tower counts: 240 Vitest tests across 16 files and 167 sidecar tests passed.
- `cmp.sh` on the Tower verification summary reported 16 passed files, `EXIT=0`, and an empty new-failures list. Its NC GCS baseline is for a different repository.
- Known traps: 30 applies. This entry records full suite counts, and `cmp` confirmed the repository and home copies match.

## Round 2 merge verification

- Local main merged without conflicts. The Ops long-jobs and container-output specs both passed.
- Sidecar `test_ops_jobs.py`: 4 passed. Targeted `opsLongJobs.spec.js`: 4 passed in 1 file. Vitest related run: 160 passed in 13 files.
- ESLint's default invocation exited 2 because the repository has no ESLint configuration. With the installed Nextcloud preset, the nine application files reported 82 errors and 437 warnings, all present in the merge parents. The four documentation harness scripts reported 14 errors and are identical to local main.
- The round 2 job log records the merge commit and the final ancestry and gitleaks checks.
