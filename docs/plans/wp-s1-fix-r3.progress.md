# WP-S1 fix round 3 progress

- [x] T1 — one safe append helper | done | `4a2f1f6eb80a61b358425c991f1cb91058e62fa8`
- [x] T2 — terminal audit, guarded publish, orphan recovery | done | `79efa40c16da4707f909a60b748e0ce87818f5f9`
- [x] T3 — decoders and size cap | done | `8ede70072e56486c98b15dff0435e700ae57607b`
- [x] T4 — process verification and progress | done | `96a05cab600024edbd67f7b8e710d3ca9d475696`

## T1 — append tests

New tests in `sidecar/test_workboard_s1_fix3.py` and `tools/workboard/tests/test_runner_s1_fix3.py`. Fail-first on a `git archive` of `d6522b4` with the new test files copied in. Excerpts from unittest output:

```text
test_t1_failed_append_does_not_corrupt_the_next_line
json.decoder.JSONDecodeError: Expecting ':' delimiter: line 1 column 8 (char 7)
test_t1_concurrent_three_byte_writes_do_not_interleave
json.decoder.JSONDecodeError: Expecting ':' delimiter: line 1 column 6 (char 5)
test_t1_ingest_retries_the_line_after_a_partial_canonical_append
json.decoder.JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
test_t1_all_guarded_verbs_refuse_without_leaving_a_torn_line
AssertionError: b'{{{{{{{{' != b''
test_t1_append_separates_a_torn_tail_from_the_new_line
AssertionError: b'{"outco{"outcome":"ok"}\n' != b'{"outco\n{"outcome":"ok"}\n'
test_t1_failed_append_truncates_only_the_partial_record
AssertionError: b'{"outcome":"ok"}\n{' != b'{"outcome":"ok"}\n'
test_t1_fsync_failure_rolls_back_the_record
AssertionError: b'{"outcome":"ok"}\n{"outcome":"started"}\n' != b'{"outcome":"ok"}\n'
test_t1_ingest_cursor_stays_before_an_unterminated_mirror_tail
AssertionError: 128 != 0
```

Sidecar exit 1 (1 test, 1 error). Runner exit 1 (7 tests, 5 failures and 2 errors). With T1 applied, full sidecar discovery passed 273 tests and full runner discovery passed 720.

## T2 — completion and recovery tests

New runner tests in `CompletionRecoveryTest`. Fail-first on the same `git archive` of `d6522b4`. Excerpts from unittest output:

```text
test_t2_failed_resume_completion_keeps_audit_and_later_pause_runs
OSError: [Errno 5] injected
test_t2_held_runner_lock_skips_recovery_ingest_and_pending
AssertionError: Lists differ: [{'uuid': '00000000-0000-4000-8000-0000000[100 chars]ok'}] != []
test_t2_one_failed_publish_retries_after_audit
AssertionError: False is not true
test_t2_recovery_removes_processing_when_done_already_exists
AssertionError: True is not false
test_t2_recovery_twice_is_a_noop_on_the_second_pass
AssertionError: True is not false
```

Runner exit 1 (6 tests, 4 failures and 1 error). The sixth test, `test_t2_ingest_only_leaves_orphans_and_runs_under_a_held_runner_lock`, passed on the archive and pins existing ingest-only behavior. With T2 applied, all six targeted tests passed and full runner discovery passed 726 tests.

## T3 — JSON decoder and size tests

New sidecar and runner tests in the two `StoredJsonTest` classes. Fail-first on the same `git archive` of `d6522b4`. Excerpts from unittest output:

```text
test_t3_command_status_refuses_a_deeply_nested_done_file
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_read_audit_skips_a_deeply_nested_mirror_line
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_replay_lookup_skips_a_deeply_nested_done_file
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_deeply_nested_approval_reads_as_unavailable
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_deeply_nested_cursor_resets_and_ingests_the_mirror
RecursionError: injected cursor decode limit
test_t3_deeply_nested_verb_cannot_block_a_valid_pause
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_ingest_skips_a_deeply_nested_mirror_line
RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string
test_t3_oversized_command_is_refused_and_pass_continues
AssertionError: None != 'invalid_command'
```

Sidecar exit 1 (3 tests, 3 errors). Runner exit 1 (5 tests, 1 failure and 4 errors). With T3 applied, all eight targeted tests passed. Full runner discovery passed 731 tests. Full sidecar discovery first failed the existing `test_known_real_mount_matches_statvfs`: the two free-space readings differed by 4 KiB during the parallel run. Running sidecar discovery on its own passed all 276 tests.

### Decoder inventory

`rg -n 'json\.loads\(|json\.load\(|read_text\(.*json|def (_handle|_recover_processing|_pending_order|_matching_uuid)' sidecar/workboard_command.py tools/workboard/runner.py` gave the following sites and callers.

| Site | Input | Handling |
|---|---|---|
| `sidecar/workboard_command.py:862` `read_audit` | Mirror line | `ValueError` or `RecursionError` skips the line. |
| `sidecar/workboard_command.py:946` `_iter_command_payloads` for `_matching_uuid` | Pending, processing or done during replay lookup | `ValueError` or `RecursionError` skips the entry and continues the ordered lookup. Read/encoding failures and vanished-file retry stay in the read step. |
| `sidecar/workboard_command.py:1108` `command_status` | Done result | `OSError`, `ValueError` or `RecursionError` returns `refused / invalid_result`. |
| `tools/workboard/runner.py:343` `_load_board` | Collector board | Existing `OSError`, `JSONDecodeError` or `UnicodeError` returns no board. |
| `tools/workboard/runner.py:465` `_read_manifest` | Queue manifest | Existing `OSError`, `JSONDecodeError` or `UnicodeError` refuses `manifest_unreadable`. |
| `tools/workboard/runner.py:531` `_do_ack` | Acknowledgments store | Existing `OSError`, `JSONDecodeError` or `UnicodeError` starts an empty ack map. |
| `tools/workboard/runner.py:564` `_events` | Needs-Sarge events | Existing `JSONDecodeError` skips the line. |
| `tools/workboard/runner.py:746` | Queue state | Existing `OSError`, `JSONDecodeError` or `UnicodeError` skips the file. |
| `tools/workboard/runner.py:941` | Gateway response | Existing `ValueError` returns `flight_probe_unknown`. |
| `tools/workboard/runner.py:1145` `_read_overage` | Approval file | `OSError`, `ValueError` or `RecursionError` yields no approval. |
| `tools/workboard/runner.py:1716` `_read_cursor` | Ingest cursor | `OSError`, `ValueError` or `RecursionError` yields a corrupt cursor. Ingest warns and starts at offset zero. |
| `tools/workboard/runner.py:1752` `_ingest_entry` | Mirror line | `ValueError` or `RecursionError` skips the complete line. |
| `tools/workboard/runner.py:1892` `_read_command` | Pending or processing file | Bounded UTF-8 read, capped at 65536 bytes. `_pending_order` sorts `OSError`, `ValueError` or `RecursionError` after readable timestamps. `_handle` records `invalid / invalid_command` and publishes a terminal result on those failures. `_recover_processing` records `unknown / runner_interrupted` without replay fields on those failures. |

## T4 — verification and progress

The fail-first runs above added only the new test files to an archive of `d6522b4`. Verification used Python unittest discovery. PHP files stayed outside the patch.

```text
$ cd sidecar && python3 -m unittest discover -p "test_*.py"
Ran 276 tests
OK
$ python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"
Ran 731 tests
OK
$ git merge-base --is-ancestor main HEAD
exit 0
$ git rev-parse main
4eda5e33aab0a74607485ae0070b06676b6b5d5e
$ /home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100
9:26PM INF 14 commits scanned.
9:26PM INF scanned ~360508 bytes (360.51 KB) in 275ms
9:26PM INF no leaks found
```

This scan covers the three implementation commits and the earlier WP-S1 branch history. The same command, rerun through the T4 verification commit, returned:

```text
9:27PM INF 15 commits scanned.
9:27PM INF scanned ~372586 bytes (372.59 KB) in 269ms
9:27PM INF no leaks found
```

`git diff --check d6522b4..HEAD` passed.

### Write paths changed in round 3

| Code | Destination | Trigger | Gate or failure handling | Verification |
|---|---|---|---|---|
| `sidecar/workboard_command.py:735` `append_record` and `:765` `append_audit` | Shared mirror (0660) and runner append logs (0600) | Automated audit or event write | `O_NOFOLLOW`, exclusive flock on the destination fd, newline repair, full write with fsync, best-effort truncate on error | Five-byte EIO, fsync failure, torn tail and concurrent three-byte write tests |
| `tools/workboard/runner.py:247` `_append_line`, `:1404` `_audit_started`, `:1415` `_audit` | Canonical audit, shared audit mirror, Needs-Sarge events and answers logs | Automated command pass and ingest | The four guarded verbs require a durable canonical `started` line. The terminal audit remains best effort. The mirror keeps masked fields. | Guarded-verb fault test, completion fault test and runner suite |
| `tools/workboard/runner.py:1808` `_ingest_locked`, `:1728` `_write_cursor` | Canonical audit and shared offset cursor | Automated timer or command pass | Existing ingest lock, shared lock for the mirror snapshot, cursor moves past complete lines only. A valid sidecar record must be appended before its offset advances. Corrupt cursors restart from zero. | Ingest EIO, unterminated mirror tail, nested mirror and nested cursor tests |
| `tools/workboard/runner.py:213` `_atomic_json`, `:1606` `_finish` | Temporary JSON and `done/<uuid>.json` (0660), then processing cleanup | Automated after handling a command | Terminal audit precedes atomic publish. Retry once on I/O error. Best-effort temp cleanup. After two failures, warn and keep processing. Wake follows audit. | Transient and repeated publish EIO tests, invalid command tests |
| `tools/workboard/runner.py:1898` `_recover_processing` | Unknown done record and audit, or processing unlink when done exists | Automated at start of command pass | Runner lock held, bounded processing read and validated replay fields. Recovery invokes completion directly. | Failed resume recovery, existing done and second-pass no-op tests |
| `tools/workboard/runner.py:1925` `process_pending`, `:307` `_flock`, `:1691` `_claim` | `<commands>/.runner.lock`, pending-to-processing rename | Automated command pass | Non-blocking exclusive runner flock covers recovery, ingest and dispatch. A held lock returns an empty pass. | Held runner lock and ingest-only tests |
| `tools/workboard/runner.py:1657` `_handle` | Terminal done record and audit of invalid input | Automated command pass | Decode and 65536-byte cap precede dispatch. Invalid files get a terminal refusal and release the processing entry after publish. | Nested verb and 65537-byte command alongside a valid pause |

### Known traps

1, 2 and 16 preserve refusal before mutation when the canonical `started` record is unavailable. 6 covers complete-record append, atomic done publication and orphan cleanup. 15 preserves the execution audit and reports stranded execution as unknown. 28 uses the existing hard-limit fixture. 29 and WT-14 are covered in the write-path table. 46 exercises runner, submit, status and ingest entry points. 51 keeps ingest-only independent of the runner lock. 68 uses the existing replay order and submit lock alongside the runner lock. 70 and 74 concern PHP and CSRF. WT-1 uses the existing collector schema.

Deploy changes are in the Round 3 entry of the round 2 progress file.

### Progress copies

```text
$ cmp docs/plans/wp-s1.progress.md ~/claude-jobs/wp-s1.progress.md
exit 0
$ cmp docs/plans/wp-s1-fix-r1.progress.md ~/claude-jobs/wp-s1-fix-r1.progress.md
exit 0
$ cmp docs/plans/wp-s1-fix-r2.progress.md ~/claude-jobs/wp-s1-fix-r2.progress.md
exit 0
$ cmp docs/plans/wp-s1-fix-r3.progress.md ~/claude-jobs/wp-s1-fix-r3.progress.md
exit 0
```
