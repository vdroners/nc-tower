# alf51-p-tw-rec-fix-r2: fix round 2 (P-TWR-RECREATE, ALF-51 Track B, Tower F5)

- Builder: Claude Code (cc), model Claude Opus 5.5 (`claude-opus-5-5`), effort high, family Anthropic/Claude, profile 2.
- Cost: not visible to the builder in this session (no per-job meter). Take it from the dispatcher meter.
- Branch `fix/alf51-p-tw-rec`, worktree `/media/4TB/nc-tower-wt/alf51-p-tw-rec`. Started from the reviewed tip `6bf477c` (main `1a10836`). Push: NO.
- Review: `~/claude-jobs/reviews/rev-alf51-p-tw-rec-fix-r1.md` (VERDICT: FIX NEEDED, new F1 major). Scope: that F1 only.
- Files changed: `sidecar/app.py`, `sidecar/test_container_recreate.py`, this file.

## Items

- [x] 1. F1: the by-name rollback lookup ignores a result whose Name is not the requested name (commit `9d4a775`)
- [x] 2. F1 tests: hex-only name with an id-prefix match, rebuild path and Compose `exit0_no_container` path, fail-first (commit `9d4a775`)
- [x] 3. Progress copies identical, all three pairs checked (commit: the commit that adds this file)

| item | status | commit |
|---|---|---|
| 1. F1 fix | done | `9d4a775` |
| 2. F1 tests (fail-first) | done | `9d4a775` |
| 3. Progress copies | done | this file's commit (see "Progress copies") |

## F1: what changed

- `_inspect_container_only(name)` (`sidecar/app.py:1436`) now returns `(None, "name_mismatch")` unless the inspected row's `Name`, with the leading `/` stripped, equals `name`. A non-dict row gets the same result.
- Both callers get this automatically: `_replacement_running` (`sidecar/app.py:1503`) and the by-name lookup in `_restore_previous` (`sidecar/app.py:1525`). Neither caller changed. Both already treat `None` as "nothing under the name":
  - Rebuild path: `_restore_previous` sends no `rm`. It renames the previous container back and starts it.
  - Compose `exit0_no_container` path: `_replacement_running` returns `replacement_missing`, so the result is never `ok: true`. The rollback then restores the previous container, and no `rm` is sent.
- Not changed: the shared `_inspect_container_raw` (`sidecar/app.py:1425`), the by-id lookup of `previous_id` in `_restore_previous` (`sidecar/app.py:1521`), and the first lookup in `container_recreate` (`sidecar/app.py:1620`).
- The guarantee still holds: the code never removes the only working container first. The rollback can now only remove a container whose name is exactly the requested name, and only while the previous container still exists. A container this slice did not create or rename aside can no longer reach that `rm -f` through an id-prefix match.

## F1 tests (`sidecar/test_container_recreate.py`)

New fake `DaemonPrefixDocker(FakeDocker)`:
- It resolves a reference the way the daemon does: full id, then exact name, then a unique id prefix of **any** length. This applies with `--type container` too.
- `NAME` is `db` (`HEX_NAME`). It adds an unrelated running container, id `"db" + "a"*62`, named `unrelated-service`.
- Name conflicts (`run --name`, `rename`) are checked by exact name only, as in the daemon.
- `running_under_name` matches the exact name only, so a test can't mistake the unrelated container for the one under `db`.

Inert hooks added to the base `FakeDocker` so the subclass can override them:
- `name` (default `NAME`), used where the fake had the global `NAME` hard-coded;
- `name_taken(name)` (default `find(name) is not None`, which is exactly the old check).

Harness helpers:
- `use_docker(docker)` re-patches `app._run` with another fake.
- `assert_unrelated_container_untouched` checks that the unrelated container still exists, unchanged and running, and that its id never appears in any argv.

New tests:
- `test_daemon_fake_resolves_a_free_hex_only_name_by_id_prefix`: checks the model itself. While `db` is taken, `find('db')` is the previous container. Once it is renamed aside, `inspect --type container db` returns the unrelated container. Passes on both commits.
- `test_failed_run_never_removes_a_container_matching_the_hex_only_name_as_id_prefix` (rebuild path, `fail={'run-create'}`). Asserts:
  - error `replacement_failed`, reason `replacement_run_failed`, `previous_running` true;
  - the unrelated container is untouched;
  - the previous container is renamed back to `db` and is running;
  - no `rm` call was made.
- `test_dead_replacement_is_still_removed_under_a_hex_only_name`: a guard against over-correction. A replacement really named `db` that won't stay up is still removed. The previous container is restored and the unrelated one is untouched. Passes on both commits.
- `test_compose_exit_zero_without_container_ignores_a_hex_only_id_prefix_match` (Compose `exit0_no_container`). Asserts:
  - `ok` is not `True`, reason `replacement_missing`, error `replacement_failed`, `previous_running` true;
  - the unrelated container is untouched;
  - the previous container runs under `db` again;
  - no `rm` call was made.

### Fail-first (new tests run against `sidecar/app.py` at `6bf477c`)

The tests were added first. `git diff --quiet 6bf477c -- sidecar/app.py` confirmed `app.py` was unchanged, and then:

```
E   AssertionError: 'dbaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' not found in {'0123456789abcccccccccccccccccccccccccccccccccccccccccccccccccccc': {'name': 'db', 'running': True, 'labels': {}}}
E       AssertionError: unexpectedly identical: True
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_failed_run_never_removes_a_container_matching_the_hex_only_name_as_id_prefix
FAILED test_container_recreate.py::ComposeRecreateTests::test_compose_exit_zero_without_container_ignores_a_hex_only_id_prefix_match
2 failed, 23 passed in 0.18s
```

- Rebuild: the unrelated container was force-removed, as the review said.
- Compose: the result was `ok: true`.

### Green (after the fix, `9d4a775`)

- `cd sidecar && python3 -B -m pytest -q test_container_recreate.py test_stack_auth.py`: **37 passed** (33 last round, plus 4 new tests).
- `cd sidecar && python3 -B -m pytest -q .`: **307 passed** (303 last round, plus 4).
- Tower PHP unit scripts, each run with `docker run --rm --network none --pull never -v "$PWD":/app:ro -w /app php:8.2-cli php tests/unit/<file>.php`:
  - `UserSaveManagersTest.php`: exit 0, 10 passed, 0 failed
  - `WorkboardCommandRateLimitTest.php`: exit 0, 22 passed, 0 failed
  - `WorkboardHardLimitsTest.php`: exit 0, 211 passed, 0 failed
  - `WorkboardQueryWhitelistTest.php`: exit 0, 33 passed, 0 failed
  - `WorkboardRefusalReportTest.php`: exit 0, 21 passed, 0 failed

### Changed expectations (trap 23)

- None. No existing test's assertion or expected value was edited.
- The only removed lines in the test file (`git diff 6bf477c HEAD -- sidecar/test_container_recreate.py | grep '^-[^-]'`, 10 lines) are inside the `FakeDocker` fixture:
  - the global `NAME` became `self.name`, which defaults to `NAME`;
  - `self.find(x) is not None` became `self.name_taken(x)`, which is defined as exactly that in the base class.
- All earlier recreate tests pass unchanged, including the round 1 image and network fallback tests. `test_stack_auth.py` is untouched.

## Checks

- Main is still `1a10836`. `git merge-base --is-ancestor main HEAD` gave exit 0, so no merge was needed.
- `git diff --check main...HEAD`: clean (exit 0, no output).
- `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`, run after `9d4a775`: exit 0, "4 commits scanned", "no leaks found". Re-run after this file's first commit (`337e6e1`): exit 0, "5 commits scanned", "no leaks found". `git diff --check main...HEAD` was clean again, and `git merge-base --is-ancestor main HEAD` gave exit 0.
- `git status --short`: clean after the final commit.

## Progress copies (trap 30)

- I did not edit the earlier progress files.
- I could write under `~/claude-jobs/`, so this file was copied there after it was committed.
- The cmp output for all three pairs is in the builder's final report. It is not in this file, because adding it here would make the two copies differ.

## Known traps that apply, and how I avoided each

- **16 (fail closed with a visible reason):** a by-name result whose Name doesn't match is treated as "nothing under the name". Nothing is removed. The Compose path reports `replacement_missing`, never `ok`. A rollback that still can't bring the previous container back reports `replacement_failed_previous_down` with `previous_id`.
- **19 (behaviour tests, not greps):** the tests run `container_recreate` against a daemon-faithful Docker model. They assert which containers are left, under which name, and in which state, and which `rm` calls went out. No test reads source text.
- **21 (fail-first on the base):** red pasted above, from `6bf477c`'s `app.py`.
- **23 (changed expectations):** none; see above.
- **30 (progress copies identical):** cmp on all three pairs; see "Progress copies".
- **37 (refusal before the first write):** unchanged. Every refusal still runs before pull or stop. Only the rollback's by-name lookup changed.
- **61 (Compose `--no-deps`, surgical):** the Compose argv is unchanged. `test_every_compose_file_and_the_project_are_passed` still pins it.
- **59/60 (live proof):** not done, because the brief forbids live Docker actions. Before deploy: run one throwaway-container recreate with a hex-only name while another container's id starts with that name, and one with a container named after a local image (from round 1).
- **67 ("pre-existing"):** the first item under "Found, not fixed" was checked against main `1a10836`. Main has the same untyped lookup at `sidecar/app.py:1509`.

## Found, not fixed

- `sidecar/app.py:1620` (`container_recreate`, first lookup; it was `:1612` before this round's +8 lines). This still uses the untyped `_inspect_container_raw(name)`, as the brief ordered. It has two gaps:
  - **Id-prefix (the reviewer's note):** suppose an allow-listed, hex-only name is held by no container, but exactly one container's id starts with it. The lookup then picks that unrelated container. Its 64-hex id passes the id regex. The rebuild path would stop it, rename it aside, and build a replacement named after the request from its config. The Compose path would recreate that container's own service.
  - **Network fallback (round 1 note):** a network of that name gives `stop_failed` before any other write. An image is refused with `inspect_missing_id`.
  - Main `1a10836` has the same lookup (`sidecar/app.py:1509`), so this is not a regression of this slice. A follow-up should refuse before any write unless the inspected `Name` equals the requested name, for example by reusing `_inspect_container_only` there.
- The reviewer's other notes are out of scope and unchanged:
  - Compose removes the old container first;
  - orphan `<id12>_<name>` after a Compose timeout;
  - PHP 180 s vs sidecar ~280 s timeout;
  - the 3 s settle heuristic;
  - `--rm` containers.
