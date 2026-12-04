# alf51-p1-texec — P1-TWR-EXEC

Builder: Codex. Model: gpt-6.2-sol. Effort: medium. Family: GPT-6.2 Sol. Cost: unavailable in session telemetry.

- [x] 1. Bind exec to the approved diagnostic argv | done | (commit d3c06bccbe2ead656084e2f65041f81a87bef7fe)
- [x] 2. Fail-first tests, fix, and commit by path | done | (commit d3c06bccbe2ead656084e2f65041f81a87bef7fe)
- [x] 3. Integrate main and verify ancestry | done | (commit efb1602c57098a5bf5831fd2bb7cd22ca3f84595)

Test counts: initial focused run 11 tests with 4 failing subtests; fixed focused run 11/11 passing; post-merge full sidecar suite 155/155 passing. Both used mocked Docker and fixture authorization.
Known traps: 16 (explicit refusal for unapproved argv), 21 (run red on base), 23 (replace basename acceptance as explicitly required by this job), 30 (run the complete sidecar suite and compare both progress copies), 37 (refuse before Docker exec), 75 (checkbox progress with commit).
Found, not fixed:

- src/views/Ops.vue:730 — The dialog has an editable argv field and generic command copy. UI changes are outside the declared backend slice.

Scope: The Exec dialog default is the approved diagnostic. The existing sidecar spec is included because it encoded basename-based acceptance and the brief requests regression coverage. The UI was used to identify its default and had no edits.

## Initial verification

- Full suite: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s sidecar -p 'test_*.py' -v`. Ran 155 tests, OK.
- `fasttest --full` and the review `cmp.sh` target nc-gcs PHP and JS suites. This Tower slice used the complete sidecar suite and byte-for-byte `cmp` for its progress files.
- Gitleaks found no leaks in `main..HEAD` before recording the initial results.

## Fail-first output

```text
test_approved_diagnostic_runs (test_exec.ContainerExecAllowlistTests.test_approved_diagnostic_runs) ... [audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=ls argc=2 exit=0
ok
test_cmd_must_be_an_argv_list (test_exec.ContainerExecAllowlistTests.test_cmd_must_be_an_argv_list) ... ok
test_container_outside_allow_list_stays_forbidden (test_exec.ContainerExecAllowlistTests.test_container_outside_allow_list_stays_forbidden) ... [audit] 2026-12-03T06:32:23Z container exec name=other_box denied
ok
test_empty_container_allow_blocks_diagnostic (test_exec.ContainerExecAllowlistTests.test_empty_container_allow_blocks_diagnostic) ... [audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box denied
ok
test_interpreter_and_fetcher_paths_rejected (test_exec.ContainerExecAllowlistTests.test_interpreter_and_fetcher_paths_rejected) ... ok
test_interpreters_fetchers_shells_and_package_managers_rejected (test_exec.ContainerExecAllowlistTests.test_interpreters_fetchers_shells_and_package_managers_rejected) ... ok
test_metacharacters_still_rejected (test_exec.ContainerExecAllowlistTests.test_metacharacters_still_rejected) ... ok
test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) ... [audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=ls argc=1 exit=0

  test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls']) ... FAIL
[audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=ls argc=2 exit=0
  test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls', '-l']) ... FAIL
[audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=ls argc=3 exit=0
  test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls', '-la', '.']) ... FAIL
[audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=pwd argc=1 exit=0
  test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['pwd']) ... FAIL
test_missing_or_wrong_token_does_not_run (test_exec.ExecRouteAuthTests.test_missing_or_wrong_token_does_not_run) ... ok
test_post_with_no_configured_token_is_token_required (test_exec.ExecRouteAuthTests.test_post_with_no_configured_token_is_token_required) ... ok
test_token_still_rejects_python3_and_runs_ls (test_exec.ExecRouteAuthTests.test_token_still_rejects_python3_and_runs_ls) ... [audit] 2026-12-03T06:32:23Z container exec name=twatest_exec_box cmd=ls argc=2 exit=0
ok

======================================================================
FAIL: test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls'])
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/media/4TB/nc-tower-wt/alf51-p1-texec/sidecar/test_exec.py", line 133, in test_unapproved_diagnostic_argv_is_refused_before_exec
    run.assert_not_called()
  File "/usr/lib/python3.12/unittest/mock.py", line 905, in assert_not_called
    raise AssertionError(msg)
AssertionError: Expected '_run' to not have been called. Called 1 times.
Calls: [call(['/usr/bin/docker', 'exec', 'twatest_exec_box', 'ls'], timeout=30, max_output=200000)].

======================================================================
FAIL: test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls', '-l'])
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/media/4TB/nc-tower-wt/alf51-p1-texec/sidecar/test_exec.py", line 133, in test_unapproved_diagnostic_argv_is_refused_before_exec
    run.assert_not_called()
  File "/usr/lib/python3.12/unittest/mock.py", line 905, in assert_not_called
    raise AssertionError(msg)
AssertionError: Expected '_run' to not have been called. Called 1 times.
Calls: [call(['/usr/bin/docker', 'exec', 'twatest_exec_box', 'ls', '-l'], timeout=30, max_output=200000)].

======================================================================
FAIL: test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['ls', '-la', '.'])
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/media/4TB/nc-tower-wt/alf51-p1-texec/sidecar/test_exec.py", line 133, in test_unapproved_diagnostic_argv_is_refused_before_exec
    run.assert_not_called()
  File "/usr/lib/python3.12/unittest/mock.py", line 905, in assert_not_called
    raise AssertionError(msg)
AssertionError: Expected '_run' to not have been called. Called 1 times.
Calls: [call(['/usr/bin/docker', 'exec', 'twatest_exec_box', 'ls', '-la', '.'], timeout=30, max_output=200000)].

======================================================================
FAIL: test_unapproved_diagnostic_argv_is_refused_before_exec (test_exec.ContainerExecAllowlistTests.test_unapproved_diagnostic_argv_is_refused_before_exec) (cmd=['pwd'])
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/media/4TB/nc-tower-wt/alf51-p1-texec/sidecar/test_exec.py", line 133, in test_unapproved_diagnostic_argv_is_refused_before_exec
    run.assert_not_called()
  File "/usr/lib/python3.12/unittest/mock.py", line 905, in assert_not_called
    raise AssertionError(msg)
AssertionError: Expected '_run' to not have been called. Called 1 times.
Calls: [call(['/usr/bin/docker', 'exec', 'twatest_exec_box', 'pwd'], timeout=30, max_output=200000)].

----------------------------------------------------------------------
Ran 11 tests in 0.546s

FAILED (failures=4)
```

## Fix round 1

Builder: Codex. Model: gpt-6.2-sol. Effort: medium. Family: GPT-6.2 Sol. Cost: unavailable in session telemetry.

- [x] 1. Run the Tower sidecar suite in pregate | done | (commit 43d766dd2c7fc6223256681fec3d3077b0282495)

The installed gate hook loads `docs/plans/alf51-p1-texec.pregate.json` for this slice. The override runs the full Tower sidecar unittest suite.

Fail-first output from the installed hook (tests exit 1):

```text
fasttest: /media/4TB/nc-tower-wt/alf51-p1-texec is not an nc-gcs checkout
```

Verification: 155/155 sidecar tests passed. The installed hook passed for both the plain slice name and the Composer job name. Gitleaks and tests passed in both runs. The bundle and lint checks reported their usual skips for this diff.

Known traps: 21 (reproduce the original gate failure), 25 (leave shared dependencies alone), 30 (run the complete Tower sidecar suite and compare progress copies), 75 (record item status and commit).

Found, not fixed: no new findings in this round.

## Fix round 2

Builder Codex, model gpt-6.2-astra, high effort, GPT-6.2 family. Cost unavailable in session telemetry.

- [x] 1. Merge local main and verify ancestry | done | (commit efb1602c57098a5bf5831fd2bb7cd22ca3f84595)
- [x] 2. Run full and focused sidecar tests and record counts | done | (commit ab691dbf51cee7825efafe49f4fc044b6fa3473a)
- [x] 3. Correct F1 and synchronize the repository and job progress copies | done

Before integration, `git merge-base --is-ancestor main HEAD` exited 1. Merge commit `efb1602c5` brought in local main `73848e71c14e49a2c5fe8331d2a9bab8197ff376`, after which the same check exited 0.

Known traps 21, 30, 62 and 75 apply. The ancestry check reproduced the gate failure. The full sidecar rerun, byte comparison of the progress copies, stale-SHA check and per-item commit tracker cover the round-two verification.

The following commands ran at `efb1602c57098a5bf5831fd2bb7cd22ca3f84595`.

| Command | Result |
| --- | --- |
| `TMPDIR=/media/4TB/tmp python3 -B -m unittest discover -s sidecar -p 'test_*.py'` | 163/163 passed on rerun |
| `TMPDIR=/media/4TB/tmp python3 -B -m unittest discover -s sidecar -p 'test_exec.py'` | 11/11 passed |

**Found, not fixed**

- `sidecar/test_parity.py:189` compares two live free-space readings on the root filesystem. They differed on the first full run (one failure in 163 tests). The unchanged suite passed on the second run.
