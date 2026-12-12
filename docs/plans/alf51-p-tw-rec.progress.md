# alf51-p-tw-rec — P-TWR-RECREATE (ALF-51 Track B, Tower F5)

- Builder: Claude Code (cc), model Claude Opus 5.5 (`claude-opus-5-5`), effort high, family Anthropic/Claude. Profile 2 (Pro).
- Cost: the builder can't see it in this session (Pro subscription lane, no per-job meter). Take it from the dispatcher meter.
- Branch `fix/alf51-p-tw-rec`, worktree `/media/4TB/nc-tower-wt/alf51-p-tw-rec`. Rebased onto main `6cffb42` at start. `git merge main` before finishing was a no-op because main was still `6cffb42`. Push: NO.
- Declared file: `sidecar/app.py`. Tests: new `sidecar/test_container_recreate.py`, updated `sidecar/test_stack_auth.py` (2 recreate tests, see "Changed expectations").
- **Progress-file copy:** the builder was denied permission to write `~/claude-jobs/alf51-p-tw-rec.progress.md`. Only this committed copy exists. The dispatcher should copy it out (`cp docs/plans/alf51-p-tw-rec.progress.md ~/claude-jobs/`) so `cmp` passes (trap 30).

## Items

- [x] 1. Recreate must not remove the only working container before the replacement is proven, and must use every Compose file. (fix commit on this branch: "fix(sidecar): recreate keeps the previous container until the replacement runs")
- [x] 2. Fail-first tests, then the fix, then commit by path. No UI file changed, so no mount() test applies. The Ops.vue recreate dialog is unchanged. A failed recreate now returns `ok:false`, which the existing `_result` path turns into HTTP 500.
- [x] 3. Main merged (no-op, see above). gitleaks clean. Worktree clean.

| item | status | commit |
|---|---|---|
| 1 | done | fix commit on this branch (same commit as this file) |
| 2 | done | same |
| 3 | done | same |

## What changed (`sidecar/app.py`)

- `container_recreate` (`app.py:1590`)
  - Refuses with `inspect_missing_id` before any write (trap 37) when inspect returns no container Id. Every rollback step finds the previous container by its Id.
  - Override checks (`apply_recreate_overrides`) now run **before** `docker pull`, so a bad override is refused before the first host write.
  - Rebuild path (no Compose labels, or operator overrides):
    1. `stop <id>`
    2. `rename <id> <name>-nctower-prev-<id12>`
    3. `docker run --name <name>`
    4. Wait `RECREATE_SETTLE_SECONDS` (3 s), then inspect. The replacement must have a new Id, `State.Running` true, and must not be restarting.
    5. Only then `rm <previous id>`.
  - Rebuild failures:
    - Run exits non-zero, times out, or the new container stops at once: `_restore_previous` force-removes the failed replacement, renames the previous container back and starts it.
    - Backup rename fails: the previous container is started again and `run` never happens.
    - Final `rm` of the previous container fails: the recreate still reports ok, with a warning that names the stopped backup.
  - Compose path: `docker compose -p <project label> -f <every file in config_files> up -d --force-recreate --no-deps <service>`.
    - Every listed file must pass `_resolve_compose_file`. Otherwise it returns 403 `forbidden_or_missing_file` before any docker call.
    - A missing project, service or files label gives `compose_metadata_incomplete`. An unsafe project or service name, or a blank file entry, gives `compose_metadata_invalid`.
    - `--no-deps` per trap 61.
    - After `up` it runs the same running check. Exit 0 with a dead replacement no longer reports `ok:true`.
  - Failure results carry:
    - `error`: `replacement_failed` if the previous container is running again, `replacement_failed_previous_down` if not.
    - `reason`, `previous_running`, `previous_id`, and the run or compose output.
    - The run's own `error` (e.g. `timeout`) can't overwrite the recreate `error`.
- New helpers:
  - `_compose_recreate_target` (`:1442`) now returns the project, all files and the service.
  - `_replacement_running` (`:1474`), `_restore_previous` (`:1488`), `_recreate_failed` (`:1519`).

## Compose limit

During `up --force-recreate`, Docker Compose removes the previous container itself. Modern Compose creates the new container, stops and removes the old one, renames the new one, then starts it. If the **start** fails after that, the previous container is gone and the sidecar can't restore it. The sidecar now reports this as `ok:false`, `error: replacement_failed_previous_down`, `previous_running: false` (tested) instead of returning ok on exit 0. When Compose fails before it removes the old container (create failure in modern or legacy Compose), the previous container stays running, or is put back running, under its name (tested).

## Tests

Run: `cd sidecar && python3 -m pytest -q <files>`.

Fail-first on base `6cffb42` (new test file, before the fix): **17 failed**
```
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_backup_remove_failure_after_success_is_a_warning_not_a_loss
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_backup_rename_failure_restarts_previous_and_never_runs
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_failed_run_keeps_previous_container_running
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_inspect_without_id_is_refused_before_any_write
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_invalid_override_is_refused_before_pull
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_previous_container_removed_only_after_replacement_proven
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_replacement_that_exits_at_once_is_not_reported_ok
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_rollback_failure_keeps_previous_and_names_it
FAILED test_container_recreate.py::ReconstructedRecreateTests::test_run_that_creates_but_cannot_start_is_rolled_back
FAILED test_container_recreate.py::ComposeRecreateTests::test_compose_create_failure_with_previous_up_reports_it_running
FAILED test_container_recreate.py::ComposeRecreateTests::test_compose_exit_zero_with_dead_replacement_is_not_ok
FAILED test_container_recreate.py::ComposeRecreateTests::test_compose_start_failure_after_compose_removed_previous_is_reported
FAILED test_container_recreate.py::ComposeRecreateTests::test_every_compose_file_and_the_project_are_passed
FAILED test_container_recreate.py::ComposeRecreateTests::test_legacy_compose_create_failure_restores_previous
FAILED test_container_recreate.py::ComposeRecreateTests::test_missing_project_label_is_refused
FAILED test_container_recreate.py::ComposeRecreateTests::test_unpinned_second_file_is_refused_before_any_write
FAILED test_container_recreate.py::ComposeRecreateTests::test_unsafe_project_label_is_refused
17 failed in 0.27s
```

After the fix:
- `test_container_recreate.py test_stack_auth.py`: **29 passed**.
- Full sidecar suite (`python3 -m pytest -q .`): **299 passed**.
- The tests use an in-memory Docker model (containers by Id and name; stop, start, rename, rm, run, inspect, compose). They assert **what is left running under the name**, not only the argv.
- `ruff check sidecar/app.py`: 1 error, F841 `by_path` at `app.py:821`. The same error is on main `6cffb42` (checked with `git show main:sidecar/app.py`) and is not in this slice's lines. No JS or Vue file changed, so eslint and `vitest related` have nothing to run on.

### Changed expectations (trap 23)

Two existing tests in `sidecar/test_stack_auth.py` asserted the old behaviour, which the brief rules is the bug:
- `test_recreate_without_compose_metadata_keeps_container_path` asserted the call order `stop, rm, run`. That order removes the container before the replacement runs, which is Tower F5 itself. Now `stop, rename, run, rm`. The fixture gains an `Id`.
- `test_recreate_uses_pinned_file_and_service` asserted a single-file argv with no project and no `--no-deps`. Now `-p fixture -f <file> up -d --force-recreate --no-deps fixture` (brief item 1 "honor all Compose files", plus trap 61). The `inspect()` fixture gains `Id` and `com.docker.compose.project` (Compose always writes that label).

Both tests still prove their original points: the rebuild path is chosen when there are no labels, and the pinned file and service are used.

## Known traps

Applies:
- **16** Fail closed: a missing Id or project, or any unpinned file, is refused with a named error.
- **37** Every refusal, including override checks, now runs before `docker pull` and before `stop`.
- **48** The destructive `rm` of the previous container runs only after the replacement is proven running.
- **59/60** No live container was created. Mount and daemon behaviour is modelled in unit tests only; see Found, not fixed.
- **61** The compose call names one service and uses `--no-deps`. No `down`, `rm` or `--remove-orphans`.
- **15** Exit 0 with a dead replacement is no longer `ok:true`.
- **19/21** Behaviour tests against a Docker model; the red run is pasted above.
- **23** Changed expectations are listed above.
- **67** The F841 lint error was checked against main.
- **30/75** Items are checkboxes. The `~/claude-jobs` copy couldn't be written (permission denied), see top.
- **25/33** No npm installs. Scratch files went under `/media/4TB/tmp`.

Not applicable: 39 (no flight locks touched), 24 (no gateway literal), PHP and Vue traps (no PHP or Vue file changed).

## Found, not fixed

- `sidecar/app.py:821`: F841 unused local `by_path` (ruff). Already on main.
- `sidecar/app.py:1590` (compose path): Compose's own recreate removes the previous container before the new one starts. The sidecar can't roll back a start failure after that; it now reports `replacement_failed_previous_down`. A full fix needs a recreate that doesn't go through `compose up`, which is a separate design.
- `sidecar/app.py:1442`: the `com.docker.compose.project.working_dir` label is ignored; Compose uses the first file's directory. A stack started with `--project-directory` somewhere else would resolve `.env` and relative mounts differently.
- `lib/Controller/TowerController.php:937`: PHP waits 180 s for `/recreate`. The sidecar's compose `up` can take 240 s, and the rebuild path up to about 280 s (stop 75 + rename 30 + run 120 + settle + rm). The UI can show a timeout while the sidecar is still finishing or rolling back. This was already true for compose before this slice.
- `sidecar/app.py:1650`: while the stopped backup exists (a few seconds), a Docker daemon restart would start a `restart: always` backup next to the replacement. Short window; not changed.
- `sidecar/app.py:1590`: on `stop_failed`, the function returns without starting the previous container again. Unchanged; a failed `docker stop` usually leaves the container running.
- No live-container proof (traps 59/60). The rename-aside, `docker run --name` and rollback steps were not run against a real daemon, because the standing rules forbid docker up/rm/stop/restart/recreate. The gate or Alfred should run one throwaway-container recreate before deploy.
