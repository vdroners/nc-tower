# alf51-p-tw-rec-fix-r1: fix round 1 (P-TWR-RECREATE, ALF-51 Track B, Tower F5)

- Builder: Claude Code (cc), model Claude Opus 5.5 (`claude-opus-5-5`), effort high, family Anthropic/Claude. Config dir `~/.claude-profile2` (profile 2).
- Cost: the builder can't see it in this session (no per-job meter). Take it from the dispatcher meter.
- Branch `fix/alf51-p-tw-rec`, worktree `/media/4TB/nc-tower-wt/alf51-p-tw-rec`. Started from the reviewed tip `49a57a1` (main `1a10836`). Push: NO.
- Review: `~/claude-jobs/reviews/rev-alf51-p-tw-rec.md` (VERDICT: FIX NEEDED, F1 major, F2 minor). Scope: F1 and F2 only.
- Files changed: `sidecar/app.py`, `sidecar/test_container_recreate.py`, this file.

## Items

- [x] 1. F1: by-name lookups in the recreate rollback are container-typed (commit `eb314f5`)
- [x] 2. F1 tests: image fallback, network fallback, Compose exit 0 with no container, fail-first (commit `eb314f5`)
- [x] 3. F2: fix-r1 progress copies identical; original pair checked (commit: the commit that adds this file)

| item | status | commit |
|---|---|---|
| 1. F1 fix | done | `eb314f5` |
| 2. F1 tests (fail-first) | done | `eb314f5` |
| 3. F2 progress copies | done | this file's commit (see "Progress copies" for the cmp result) |

## F1: what changed

- New `_inspect_container_only(name)` (`sidecar/app.py:1436`). It runs `docker inspect --type container <name>` and returns the same `(dict | None, error)` shape as `_inspect_container_raw`. It never falls back to an image, network or volume.
- `_replacement_running` (`sidecar/app.py:1495`) and the by-name lookup in `_restore_previous` (`sidecar/app.py:1517`) now use it.
- Not changed: the shared `_inspect_container_raw` (`sidecar/app.py:1425`), the first lookup in `container_recreate` (`sidecar/app.py:1612`), and the by-id lookup of `previous_id` in `_restore_previous` (`sidecar/app.py:1513`). An id is unambiguous there.
- I used `inspect --type container`, not `container inspect`. Either works. With this form the first argv word stays `inspect`, so the existing call-order expectation in `test_previous_container_removed_only_after_replacement_proven` didn't need to change.
- Effect:
  - On the rebuild path, a failed replacement whose name matches a local image or network now restores the previous container: it is renamed back and started. No `rm -f` is sent to the image or network id.
  - On the Compose path, an exit 0 with nothing under the name now reports `replacement_missing` instead of `replacement_not_running`. When the previous container still exists, it is restored too.
- The guarantee still holds: the code never removes the only working container first. The rollback only removes a container that `inspect --type container` returns under the name, and only while the previous container still exists (as before).
- Why I didn't use the reviewer's other option (only remove a 64-hex id): a network id is also 64 hex characters. The network test covers this case.

## F1 tests (`sidecar/test_container_recreate.py`)

FakeDocker now models how the Docker CLI resolves names:
- A plain `inspect <name>` with no container of that name returns an entry from `self.images` or `self.networks`.
- `inspect --type container <name>` never falls back. It answers `No such container: <name>`.
- `rm` of an id that is not a container fails, as before.
- `images` and `networks` are empty by default, so existing tests behave exactly as before.
- New Compose mode `exit0_no_container`: Compose exits 0, the old container is stopped and renamed aside, and nothing is created.

New tests:
- `test_failed_run_restores_previous_when_an_image_has_the_name`: image `sha256:eee...` tagged `fixture-app:latest`, and `run` fails at create. Asserts:
  - the error is `replacement_failed` and `previous_running` is true;
  - the old container runs under its own name again;
  - no `rm` call was made, and the image id never appears in any argv.
- `test_failed_run_restores_previous_when_a_network_has_the_name`: the same checks, with a network whose id is 64 hex.
- `test_dead_replacement_is_still_removed_when_an_image_has_the_name`: a guard test. The container-typed lookup still finds a real replacement that won't start and removes it. Only the previous container is left, running. This one passes on both the old and the new code. It is there to prevent over-correction.
- `test_compose_exit_zero_without_container_is_missing_not_an_image`: image of the same name, Compose mode `exit0_no_container`. Asserts:
  - reason `replacement_missing` and error `replacement_failed`;
  - the previous container runs under the name;
  - no `rm` call was made.

### Fail-first (new tests run against the unfixed `sidecar/app.py`, at `49a57a1`)

```
E   AssertionError: 'replacement_failed_previous_down' != 'replacement_failed'
E    : {'method': 'reconstructed', 'exit': 125, 'stdout': '', 'stderr': 'create failed', 'ok': False, 'name': 'fixture-app', 'error': 'replacement_failed_previous_down', 'reason': 'replacement_run_failed', 'previous_running': False, ...}
E   AssertionError: 'replacement_failed_previous_down' != 'replacement_failed'
E    : {'method': 'reconstructed', 'exit': 125, 'stdout': '', 'stderr': 'create failed', 'ok': False, 'name': 'fixture-app', 'error': 'replacement_failed_previous_down', 'reason': 'replacement_run_failed', 'previous_running': False, ...}
E       AssertionError: 'replacement_not_running' != 'replacement_missing'
E        : {'method': 'compose', ..., 'exit': 0, 'ok': False, 'name': 'fixture-app', 'error': 'replacement_failed_previous_down', 'reason': 'replacement_not_running', 'previous_running': False, ...}
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_failed_run_restores_previous_when_a_network_has_the_name
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_failed_run_restores_previous_when_an_image_has_the_name
FAILED test_container_recreate.py::ComposeRecreateTests::test_compose_exit_zero_without_container_is_missing_not_an_image
3 failed, 18 passed in 0.15s
```

(The `...` marks where I shortened the long dicts in this file: the previous_id, and the Compose file paths in a temp dir.)

### Green (after the fix)

- `cd sidecar && python3 -B -m pytest -q test_container_recreate.py test_stack_auth.py`: **33 passed** (29 before this round, plus 4 new tests).
- `cd sidecar && python3 -B -m pytest -q .`: **303 passed** (299 before this round, plus 4).
- Tower PHP unit scripts, each run with `docker run --rm --network none --pull never -v "$PWD":/app:ro -w /app php:8.2-cli php tests/unit/<file>.php`:
  - `UserSaveManagersTest.php`: exit 0, 10 passed, 0 failed
  - `WorkboardCommandRateLimitTest.php`: exit 0, 22 passed, 0 failed
  - `WorkboardHardLimitsTest.php`: exit 0, 211 passed, 0 failed
  - `WorkboardQueryWhitelistTest.php`: exit 0, 33 passed, 0 failed
  - `WorkboardRefusalReportTest.php`: exit 0, 21 passed, 0 failed

### Changed expectations (trap 23)

None. No existing test's expected value was edited. The FakeDocker changes add to the model only: `images` and `networks` are empty by default, plus one new Compose mode. `test_stack_auth.py` is untouched; its recreate tests mock `_inspect_container_raw` and `_replacement_running`, and both still exist.

## Checks

- Main is still `1a10836`. `git merge-base --is-ancestor main HEAD` gives exit 0, so no merge was needed this round.
- `git diff --check main...HEAD`: clean (exit 0, no output).
- `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`: exit 0, "2 commits scanned", "no leaks found". This was run after `eb314f5`. Re-run after this file's commit: exit 0, "3 commits scanned", "no leaks found". `git diff --check main...HEAD` was clean again too.
- `git status --short`: clean after the final commit.

## Progress copies (F2, trap 30)

- I did not edit the original `docs/plans/alf51-p-tw-rec.progress.md`.
- I was able to write under `~/claude-jobs/` this round, so the builder made both copies.
- The cmp results are below. The commands ran after this file was committed and copied. Neither cmp printed anything.

```
$ cmp docs/plans/alf51-p-tw-rec.progress.md ~/claude-jobs/alf51-p-tw-rec.progress.md; echo cmp_orig_exit=$?
cmp_orig_exit=0
$ cmp docs/plans/alf51-p-tw-rec-fix-r1.progress.md ~/claude-jobs/alf51-p-tw-rec-fix-r1.progress.md; echo cmp_fix_r1_exit=$?
cmp_fix_r1_exit=0
```

## Known traps that apply, and how I avoided each

- **16 (fail closed with a visible reason):** a failed rollback still returns `replacement_failed_previous_down` with `previous_id`, and never `ok`. The Compose case now names the real reason (`replacement_missing`). If the container-typed inspect errors for some other reason, `current` is None and nothing is removed. A later conflicting rename then fails closed (same as before).
- **19 (behaviour tests, not greps):** the tests run `container_recreate` against a Docker model. They assert what is left running under the name and which `rm` calls went out. No test reads source text.
- **21 (fail-first on the base):** red pasted above, from the unfixed code.
- **23 (changed expectations):** none, see above.
- **30 (progress copies identical):** both cmp pairs, see "Progress copies".
- **37 (refusal before the first write):** unchanged. Every refusal still runs before pull or stop. Only the rollback lookups changed.
- **61 (Compose `--no-deps`, surgical):** the Compose argv is unchanged (`-p <project>`, every `-f`, `up -d --force-recreate --no-deps <service>`). `test_every_compose_file_and_the_project_are_passed` still pins it.
- **59/60 (live proof):** not done. The brief forbids live Docker actions in this round. The review asks for a throwaway-container recreate before deploy, including one named after a local image. That is still open for the deploy step.
- **67 ("pre-existing"):** the lines under "Found, not fixed" were checked against main `1a10836`.

## Found, not fixed

- `sidecar/app.py:1612` (`container_recreate`, first lookup): this still uses the untyped `_inspect_container_raw(name)`, as the brief ordered.
  - If no container has the name but a network does, the network's 64-hex id passes the id regex. The code then builds `docker run` args from the network object and sends `docker stop <network-id>`. That fails with `stop_failed` before any other write.
  - An image fallback is refused earlier with `inspect_missing_id`, because of the `sha256:` prefix.
  - Both fail closed, and `_name_allowed` gates the name first. The reason text is misleading, though. Same code on main `1a10836`.
- The reviewer's other notes are out of scope for this round and unchanged:
  - Compose removes the old container first;
  - orphan `<id12>_<name>` after a Compose timeout;
  - PHP 180 s vs sidecar ~280 s timeout (`TowerController.php:937`);
  - the 3 s settle heuristic;
  - `--rm` containers.
