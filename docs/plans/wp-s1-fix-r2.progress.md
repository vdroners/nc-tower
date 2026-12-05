# wp-s1 fix round 2 progress (SAFETY)

Fix round 2 of at most 3 after the Codex re-review `rev-wp-s1` (FIX NEEDED on `ca6f9de`, findings F1 to F10) and Alfred's line review r2 (`linereview-wp-s1.r2.md`, 2026-12-04: F1-F4, F6-F10 confirmed, F5 rejected). Branch `feat/wp-s1`, worktree `/media/4TB/nc-tower-wt/wp-s1`. Push allowed: NO. Not pushed, not merged, not deployed, nothing restarted or installed, no version bump. Claude Opus (high).

Commits on this round (author Sarge, trailer `Co-authored-by: cc (model: opus)`), each run green on the staged tree (`git checkout-index` copy, both Python suites) before committing:

- `c177a81` S1: no short writes.
- `f22f4bc` S2, S3: at-least-once ingest, `--ingest-only`, ingest lock, unit templates.
- `be0b3f8` S4: lazy replay lookup.
- `b7c338a` S5, S6, S7, plus the two new test files (all fix-r2 Python tests).
- `9539700` S8: PHP `repeated_key` report and its test.
- this docs commit (S9).

The Python tests are in one commit with S5-S7 because each test file covers several items; S1-S4 commits were green against the existing suites.

## Fail-first (new tests against a `git archive` copy of `ca6f9de`, before any fix)

Copy at `/media/4TB/tmp/wp-s1-ff.hOhGsD`; the two new test files and the extended PHP test were copied in.

- Runner `python3 -m unittest discover -s tools/workboard/tests -p test_runner_s1_fix2.py`: **Ran 23, FAILED (failures=13, errors=5)**.
  - S1: `'{' != '{"outcome": "ok", "pad": …}\n'` (one-byte writes left one byte), end-to-end resume ERROR (done file not JSON), `True is not False : zero` (`_audit_started` true after a zero-byte write), `None != 'audit_unavailable' : pushdeploy_resume` for both modes (the guarded verb ran).
  - S2: `test_s2_interrupt_after_first_line_loses_nothing` `Items in the second set but not the first: mark_grade, move_builder` (two lines lost); docstring `'at-least-once' not found`.
  - S3: `1 != 0` (ingest ran with the lock held); `--ingest-only` processed the pending command (`False is not true`); unit template `FileNotFoundError … workboard-audit-ingest.service`.
  - S5: `None != 'stale_overage'` (expired-in-wait approval accepted), `stale_overage` instead of approved for the board-off case, `None != 'until_past'` (shorten wrote an expired deadline as `adjusted`).
  - S6: `TypeError: unhashable type: 'list'` (twice: the pass test and the direct `_wake` test); `RuntimeError: boom sk-FAKE…` escaped `process_pending`.
  - S7: `False != True : 503` (no warning); outcome test `0 != 1` warnings.
  - Six passed at HEAD, as intended (controls): `test_s2_failed_append_advances_only_past_appended_lines`, `test_s2_completed_ingest_is_not_repeated`, `test_s2_shrunk_or_replaced_mirror_resets`, `test_s3_default_argv_still_processes_pending`, `test_s3_concurrent_ingest_during_an_ingest_adds_no_duplicate` (HEAD moved the cursor first, so no duplicate; it guards the new order), `test_s7_raising_notifier_warns_once`.
- Sidecar `python3 -m unittest discover -p test_workboard_s1_fix2.py`: **Ran 10, FAILED (failures=6, errors=2)**: S1 `True is not False : zero_writes`, `OSError not raised`, JSON decode ERROR on one-byte writes, `2 != 1 : only write_all calls os.write`; S4 three `Tuples differ: ('<new uuid>', False) != ('<first uuid>', True)` (pending→processing, processing→done, both), `module 'workboard_command' has no attribute '_list_folder'`. Passed at HEAD (controls/pins): `test_s4_unrelated_vanished_files_are_ignored`, `test_f5_expired_retry_refuses_until_past_and_writes_nothing`.
- PHP (`php:8.2-cli`, `--network none`, read-only mount) `WorkboardRefusalReportTest.php`: **20 passed, 1 failed**: `FAIL preview repeated_key branch logs and reports before the 400`.

## Items

- [x] **S1 (F1) no short writes.** `c177a81`. `workboard_command.write_all` (`sidecar/workboard_command.py:720`) loops over `os.write`; a return that is not a positive int, or any error, raises `OSError(EIO)`. Used by `append_audit` (`:734`, returns False) and `_atomic_write` (`:856`, raises before `os.replace`, so no partial file is published). The runner imports the same function (`allowlist().write_all`) in `_append_line` (`runner.py:239`), `_atomic_json` (`:212`), and also in `write_approval` (`:1154`) and `_write_cursor` (`:1722`), the two other single-`os.write` sites (same pattern, F1's "same single-write pattern"). `_audit_started` (`:1405`) already returned False on `OSError`, so an incomplete `started` line now refuses `audit_unavailable`. No `os.write(` remains in `runner.py`; the sidecar has exactly one (in `write_all`), pinned by a test.
  - Tests: `test_s1_one_byte_per_call_still_writes_whole_lines_and_files`, `test_s1_one_byte_per_call_end_to_end_resume`, `test_s1_audit_started_false_on_zero_or_short_then_error`, `test_s1_guarded_verbs_refuse_without_mutating_on_incomplete_write` (resume, run-now, clear-flag, approve; both modes; ENABLED absent, no argv, flag present, no approval) (runner); `test_s1_append_audit_and_atomic_write_complete_on_one_byte_writes`, `test_s1_append_audit_false_on_zero_or_short_then_error`, `test_s1_atomic_write_raises_and_never_publishes_a_partial_file`, `test_s1_write_all_is_the_one_helper` (sidecar). The failing `os.write` is selective (only the fd open on the canonical log, found via `/proc/self/fd`), so done/ and the mirror still work.
- [x] **S2 (F2) ingest is at-least-once.** `f22f4bc`. `ingest_sidecar_audit` (`runner.py:1772`) → `_ingest_locked` (`:1802`): the cursor is written in a `finally` after the append loop, at `position` = end of the last appended (or skipped non-sidecar) line. A failed append breaks the loop, so the cursor stops before that line; an interrupt (any `BaseException`) also stops there. A hard kill between an append and the cursor write re-ingests that batch on the next run (duplicates possible, loss not). Docstring rewritten ("Delivery is at-least-once … it never skips a line"). Shrunk/replaced mirror and corrupt-cursor handling unchanged.
  - Tests: `test_s2_interrupt_after_first_line_loses_nothing` (Kill(BaseException) on the second append; a fresh Config ingests the other two; each once, the first at most twice), `test_s2_failed_append_advances_only_past_appended_lines`, `test_s2_completed_ingest_is_not_repeated` (incl. a fresh Config), `test_s2_shrunk_or_replaced_mirror_resets` (in-place truncate; new inode via `os.replace`), `test_s2_docstring_promises_at_least_once`. Existing `test_r6c_*` still pass.
- [x] **S3 (F3) ingest without a queued command.** `f22f4bc`.
  - `runner.py:1887` `main`: argparse with one flag. `--ingest-only` calls only `ingest_sidecar_audit` and returns 0; no arguments = one `process_pending` pass as before; an unknown argument exits 2 (argparse).
  - Ingest lock: `with _flock(<mirror dir>/.ingest.lock, blocking=False)` (`INGEST_LOCK_NAME`, `runner.py:1697`) around the whole ingest; when held (`Refuse`), return 0 with no output. `_flock` is the existing flock + per-path thread lock, so a nested in-process ingest is also skipped.
  - Templates: `tools/workboard/launcher/systemd/workboard-audit-ingest.service` (oneshot, `ExecStart=/usr/bin/python3 @INSTALL_REPO@/tools/workboard/runner.py --ingest-only`, `WorkingDirectory=@INSTALL_HOME@`, no User/Group, same header as `workboard-runner.service`) and `workboard-audit-ingest.timer` (`OnBootSec=2min`, `OnUnitActiveSec=60s`, `AccuracySec=10s`, `Unit=workboard-audit-ingest.service`, `WantedBy=timers.target`; "Not enabled by this repo"). README lists both and the enable line (commented, like the runner path). `test_install.sh` checks the rendered ingest service. `SOURCES.md` does not list units (grepped), unchanged.
  - Tests: `test_s3_ingest_only_ingests_and_processes_no_pending_command`, `test_s3_default_argv_still_processes_pending`, `test_s3_held_ingest_lock_skips_quietly` (test holds the flock on a second fd: 0 lines, no stderr; after release, one ingest), `test_s3_concurrent_ingest_during_an_ingest_adds_no_duplicate` (a second ingest fires mid-append, returns 0; each line once), `test_s3_unit_templates_parse_and_use_ingest_only` (section/key parse; no raw estate path outside comments; no `systemctl`).
  - Extra checks (no install): rendered the service with the installer's `sed` into a temp dir and ran `systemd-analyze --user verify` on it and the timer: rc 0. Sandbox smoke: `env -i HOME=<tmp> WORKBOARD_COMMANDS_DIR=<tmp>/ops/commands python3 tools/workboard/runner.py --ingest-only` → rc 0, one canonical line, `.ingest.lock` and `.audit-ingest.cursor` created next to the mirror; `--bogus` → rc 2.
  - `test_install.sh` fails at HEAD too, before the render step (`dry-run refused`: `live file drifted since baseline` for `joblock.sh`, `clawjob`, `launch-fu.sh`, `chain-w3.sh` against its pinned `BASE=efaa7c1`). Pre-existing, not in this slice; the new lines are covered by the checks above instead.
- [x] **S4 (F4) replay lookup during a runner move.** `be0b3f8`. `_list_folder` (`workboard_command.py:883`, one sorted listing of uuid-named `.json`) and `_iter_command_payloads` (`:893`): folders in movement order `pending, processing, done` (`COMMAND_FOLDERS`, `:880`), each listed only after the previous one was fully read. A file that vanished between listing and read (`FileNotFoundError`) triggers one retry per (folder, uuid): the scan restarts at that folder and lists it and the next ones again. A uuid already read is skipped. `_matching_uuid` (`:936`) consumes it lazily and stops at the first match. The runner takes no submit lock.
  - Tests (hook: `Path.read_text` wrapped so an action runs once per path just before its first read, i.e. after that folder was listed): `test_s4_pending_to_processing_between_list_and_read_still_replays`, `test_s4_processing_to_done_between_list_and_read_still_replays` (done written before processing removed, as `_finish`), `test_s4_both_moves_in_one_lookup_still_replay`, `test_s4_unrelated_vanished_files_are_ignored`, `test_s4_lookup_lists_lazily_in_movement_order` (list pending, read, list processing, list done). Each replay returns the first uuid with `idempotent: true` and writes no new pending file.
- [x] **S5 (F6) clock after the lock.** `b7c338a`. `_do_approve_overage` (`runner.py:1250`) and `_do_shorten_overage` (`:1274`) take `now = _now(cfg)` inside `with _overage_lock(cfg)` and use it for `_requested_until` (window: `until_past` / `until_over_cap`), `_live_overage_until`, the `not_a_shortening` test and `_overage_payload`. `_confirmed_overage_until` (board facts, no clock) stays before the lock.
  - Tests (clock injected; the patched lock moves it +120 s before acquiring the real lock): `test_s5_live_approval_expiring_in_the_wait_vs_board_on_is_stale` (file unchanged), `test_s5_live_approval_expiring_in_the_wait_is_no_approval` (board off: `approved`, `replaced_until` null, `duration_s` from the later clock, `at` = later clock), `test_s5_shorten_whose_until_passed_in_the_wait_is_until_past` (file unchanged, no tmp left, no `adjusted` in the mirror).
- [x] **S6 (F7) malformed stored record.** `b7c338a`. `_wake` (`runner.py:1553`) returns at once unless the verb is a `str`. `_finish` (`:1607`), after `done/` is written: `_audit` and `_wake` each in `try/except Exception` with one fixed word (`audit step failed`, `wake notice failed`), then the processing file is removed as before. Other set-membership on the verb (`_ensure_on_board`, `_dispatch`) runs only on a record that passed `validate_stored`, where the verb is a str (checked by grep).
  - Tests: `test_s6_bad_verb_types_are_refused_and_the_pass_continues` (verb `["x"]`, `{"v":1}`, `7`, `null`: each `bad_type:verb`, done file, canonical line, no exception; a valid pause queued after them runs; `processing/` empty), `test_s6_post_step_exception_is_logged_and_the_pass_continues` (`_audit` raises with a fake secret on the first command: both done, `processing/` empty, `workboard-runner: audit step failed`, no exception text in stderr), `test_s6_wake_ignores_a_non_str_verb`.
- [x] **S7 (F8) notifier return value.** `b7c338a`. `_wake` keeps the `notify(...)` return; `None`, a bool, or an int outside 200..299 → `_warn("wake notice failed")`, same as an exception (which now returns after its one warning). `jobqueue.notify_webhook` returns the HTTP status, an error code, or None (read, not changed). The command outcome never changes.
  - Tests: `test_s7_non_2xx_or_none_warns_200_does_not` (503, None, 300, 199 warn; 200, 299 do not), `test_s7_raising_notifier_warns_once`, `test_s7_outcome_unchanged_on_a_503` (resume still ok, ENABLED written, one warning).
- [x] **S8 (F9) `repeated_key` preview refusal reported.** `9539700`. `TowerController::workboardPreview` (`TowerController.php:546-550`): the `repeated_key` branch calls `$this->logWorkboardRefusal(<session uid>, $params['verb'] ?? null, 'repeated_key')` (Nextcloud log line plus the sidecar refusal report via `workboardRefusalReport`, so the verb is a safe token or `invalid`), then returns the same 400.
  - Tests (`WorkboardRefusalReportTest.php`, static helpers and a source check, no bootstrap, trap 70): report for `repeated_key` keeps verb and reason; a list verb is `invalid`; `workboardRepeatedKey` detects `account=p2&account=p1`; the preview branch calls `logWorkboardRefusal(` with `'repeated_key'` and `$params['verb'] ?? null` before `return new DataResponse`; the 400 body is unchanged. 21 passed.
- [x] **S9 (F10) progress copies.** this docs commit. `docs/plans/wp-s1.progress.md` gained a fix-round-2 pointer and was copied to `~/claude-jobs/wp-s1.progress.md` (the only earlier difference was the fix-round-1 pointer line missing from the `~/claude-jobs` copy). This file was copied to `~/claude-jobs/wp-s1-fix-r2.progress.md`. `cmp` output is under "Progress copies" below.

## Rulings

- **Gate F5 (r2), rejected by Alfred, no code change.** An exact overage retry whose `until` has already passed is refused `until_past` by `validate_request` before the replay lookup. Fail-safe: nothing is queued or executed twice, and the first response already carried the uuid (the status endpoint answers for it). It only arises when `until` is inside the 10-minute replay window of expiring; the UI minimum is 15 minutes, and stateless PHP cannot tell a replay from a new expired request. Pinned by `test_f5_expired_retry_refuses_until_past_and_writes_nothing` (first submit queued; the same body 400 s later is `until_past`, a fresh key too; still exactly one pending file).
- **Gate F8 of round 1** (pause and revoke without a preview hash) stays ruled out, unchanged.

## Tests (after, on `9539700`)

- `cd sidecar && python3 -m unittest discover -p "test_*.py"`: **Ran 272 tests, OK** (262 before; 10 new).
- `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` (repo root): **Ran 713 tests, OK** (690 before; 23 new).
- PHP, throwaway `php:8.2-cli`, `--network none`, read-only mount, all `tests/unit/Workboard*Test.php`: `WorkboardCommandRateLimitTest.php` 22 passed, 0 failed; `WorkboardHardLimitsTest.php` 211 passed, 0 failed; `WorkboardQueryWhitelistTest.php` 33 passed, 0 failed; `WorkboardRefusalReportTest.php` **21 passed, 0 failed**. `php -l` clean on `TowerController.php` and `WorkboardRefusalReportTest.php`.
- `fasttest`: not run (it refuses nc-tower checkouts). No JS changed; vitest not run.
- `git diff --check main..HEAD`: clean. `git merge-base --is-ancestor main HEAD`: exit 0 (local main `4eda5e33`).
- gitleaks: `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` → `10 commits scanned. scanned ~312995 bytes (312.99 KB) in 283ms. no leaks found` (before this docs commit). Fixtures use only `sk-FAKE…` / `tok-FAKE…`.
- No earlier test was changed.

## Write-path audit (traps 29, WT-14): writes changed this round

| file:line | what it writes | human / automatic | client gate | server gates | test |
|---|---|---|---|---|---|
| `sidecar/workboard_command.py:720` `write_all` | the bytes of the caller's open fd, all or `OSError` | automatic | — | progress check per call | `test_s1_*` |
| `workboard_command.py:734` `append_audit` | mirror line via `write_all`; False if incomplete | automatic | — | as before (known keys, 0660, O_NOFOLLOW) | `test_s1_append_audit_*` |
| `workboard_command.py:856` `_atomic_write` | `pending/<uuid>.json` via tmp + `write_all`; raises before `os.replace` | automatic on POST | — | as before | `test_s1_atomic_write_*` |
| `workboard_command.py:893` `_iter_command_payloads` / `:936` `_matching_uuid` | nothing (read); decides whether `submit_command` writes | automatic | — | lazy ordered listing, one retry per vanished file | `test_s4_*` |
| `tools/workboard/runner.py:239` `_append_line` | canonical log line via `write_all` | automatic | — | incomplete → `OSError` → `_audit_started` False → `audit_unavailable` | `test_s1_*` |
| `runner.py:212` `_atomic_json` | `done/<uuid>.json` etc. via `write_all` | automatic | — | as before | `test_s1_one_byte_*` |
| `runner.py:1154` `write_approval` | approval file via `write_all` (tmp removed on error) | automatic | — | as before | runner suite |
| `runner.py:1250` `_do_approve_overage`, `:1274` `_do_shorten_overage` | approval file | automatic | — | clock sampled after `.overage.lock`; window, live, `not_a_shortening`, payload all on it | `test_s5_*` |
| `runner.py:1607` `_finish` | `done/` (unchanged), then audit, wake, processing unlink, each unable to abort the pass | automatic | — | fixed-word warnings | `test_s6_*` |
| `runner.py:1553` `_wake` | webhook via jobqueue (no local write) | automatic | — | str verb only; non-2xx/None = warning | `test_s6_wake_*`, `test_s7_*` |
| `runner.py:1772` `ingest_sidecar_audit` / `:1802` `_ingest_locked` / `:1722` `_write_cursor` | canonical log lines; `.audit-ingest.cursor` after the appends; `<mirror dir>/.ingest.lock` (flock file, 0644) | automatic (path-triggered runner pass, or the timer) | — | non-blocking flock, skip when held; cursor after append | `test_s2_*`, `test_s3_*`, `test_r6c_*` |
| `runner.py:1887` `main --ingest-only` | only the ingest writes above | automatic (timer) | — | touches no command | `test_s3_ingest_only_*` |
| `tools/workboard/launcher/systemd/workboard-audit-ingest.{service,timer}` | templates only, nothing installed | human (Alfred installs) | — | — | `test_s3_unit_templates_*`, `test_install.sh` lines |
| `lib/Controller/TowerController.php:548` `workboardPreview` | Nextcloud log line + refusal POST to the sidecar (mirror line `detail: php`) | automatic after a `repeated_key` preview | — | `workboardRefusalReport` safe tokens; best effort | `WorkboardRefusalReportTest.php` |

Re-grepped the lines added this round (`git diff ca6f9de..HEAD`, non-test `.py`/`.php`) for `os.write|write_all|_atomic_write|_atomic_json|write_approval|append_audit|_append_line|_write_cursor|unlink|os.rename|os.replace|O_CREAT|flock|urlopen|curl_init|logWorkboardRefusal` after the last edit: 13 hits, every one in the table above.

## Known traps

1, 2: every refusal still precedes the write it guards; the S5 window and live checks now run under the lock, right before `write_approval`; an incomplete `started` line refuses before the mutation (S1). 6: `_atomic_write` no longer publishes a partial pending file; the replay lookup re-lists after a vanished file instead of skipping it. 15: post-step failures in `_finish` are logged, the outcome in `done/` is unchanged; a handler exception is still `unknown`. 16: missing or short writes, a notifier that returns None, and a held ingest lock each give a visible fixed word or a defined result (0, `audit_unavailable`), never silence about a mutation. 28: no table changed; the fixture is untouched. 29, WT-14: table above. 46: the new behaviour is exercised through `process_pending`/`submit_command` and `main`, not only helpers. 51: `--ingest-only` and the timer template are the production wiring for ingest; the unit is not enabled here (Alfred). 68: the submit lock is unchanged and the runner still does not take it; the new ingest lock is the existing `_flock` (flock + per-path thread lock), non-blocking. 70: PHP test uses static helpers only, no constructor changes. 74: no `#[NoCSRFRequired]` and no route added. WT-1: no collector field added this round.

## Deploy notes (for Alfred)

1. **Ingest timer (S3).** Run the installer as before; it renders `workboard-audit-ingest.service` into `~/.config/workboard/systemd/`. `install.sh` renders only `*.service` and `*.path`, so copy `tools/workboard/launcher/systemd/workboard-audit-ingest.timer` there by hand (it has no placeholders). Then `systemctl --user daemon-reload` and enable/start `workboard-audit-ingest.timer` the same way as `workboard-runner.path`. The timer and the path-triggered runner share `<mirror dir>/.ingest.lock` (created on first use in `/media/4TB/ops/workboard`, 0644, owner vdroners).
2. **Sidecar image rebuild** for S1 (`write_all` in `append_audit`/`_atomic_write`) and S4 (lazy lookup). The runner imports `sidecar/workboard_command.py` from its own checkout, so runner and sidecar should deploy from the same commit (as in r1).
3. **Nextcloud app update** for S8 (`TowerController.php`).
4. **Collector `head`**: already noted in r1 (run-now refuses `head_not_reported` until the collector with `repos[*].head` has run).
5. **At-least-once ingest**: after a crash mid-ingest, the canonical log can hold a duplicate sidecar line (same `at`, `uuid`, `verb`, `outcome`). Readers should treat an identical repeated line as one event.
6. `tools/workboard/launcher/tests/test_install.sh` already fails at `ca6f9de` (and here) on drift against its pinned base; not touched beyond the two unit checks.

7. **Round 3 runner and sidecar.** Deploy both from the same revision so both writers use the shared append helper. Their service identities need read and write access to their existing audit and event logs for tail repair. The first command pass creates `<commands>/.runner.lock`. A full pass finalizes stranded processing entries as `unknown / runner_interrupted`. The ingest timer continues to ingest mirror records only.

## Progress copies

```
$ cmp docs/plans/wp-s1.progress.md ~/claude-jobs/wp-s1.progress.md; echo "exit $?"
exit 0
$ cmp docs/plans/wp-s1-fix-r2.progress.md ~/claude-jobs/wp-s1-fix-r2.progress.md; echo "exit $?"
exit 0
$ cmp docs/plans/wp-s1-fix-r1.progress.md ~/claude-jobs/wp-s1-fix-r1.progress.md; echo "exit $?"
exit 0
```

(`cmp` prints nothing when the files are identical.)
