# WP-S2 (SAFETY) fix round 2 progress

Branch `feat/wp-s2`, worktree `/media/4TB/nc-tower-wt/wp-s2`. This is fix round 2 of at most 3 on the safety ladder. Push allowed: NO. Inputs: the gate review `~/claude-jobs/reviews/rev-wp-s2.r2.md` (Codex gpt-6.2-sol, FIX NEEDED, F1 blocker, F2 and F3 major) and Alfred's line review `~/claude-jobs/reviews/linereview-wp-s2.r2.md` (F1, F2 and F3 confirmed). Round 1 items R1–R5 and the rejected round 1 F3 and F4 were not reopened.

Nothing was installed on the host. No file under `~/.local/bin`, no systemd unit, the real `~/claude-jobs/approvals` and the real `~/.codex` were not read by a test and not written. Every test uses a temp HOME, a temp approvals dir and a temp `CODEX_HOME`. One test reads `~/claude-jobs/queue/cursorpool.py` and copies it into a temp dir. It runs the copy with a temp HOME, so the real `cursor-pool.json` is not touched.

Runtime: Claude Opus 5.5 (high). The work was split over two sessions. The first wrote the three item commits and then stopped when the 5 h usage guard tripped (`ccguard STOP … five_hour 98%`). The second session reviewed those commits against the brief, reran fail-first and all suites, and wrote this file. Every commit is authored by Sarge and ends with `Co-authored-by: cc (model: opus)`.

## Items

- [x] **Q1 (gate F1). One Codex home for the gate and the launched Codex.** | `d84d458`
  - `codexjob:458` resolves the home once: `codex_home=${CODEX_HOME:-$HOME/.codex}`. `codexjob:462` runs the gate as `CODEX_HOME="$codex_home" python3 "$oa_py" codex-gate`. In `codexjob:621` the `tmux new-window` environment list gets `CODEX_HOME=$(printf %q "$codex_home")`, so the window no longer falls back to the tmux server's environment. The foreground path already shares the invoker's environment and was left alone. The reader (`overage_approval.codex_sessions_dir`) treats an empty `CODEX_HOME` as unset, the same as the shell's `:-`.
  - Tests (`tools/workboard/tests/test_codex_gate_s2.py`, `CodexHomeHandoffTest`): they use the real copied `codexjob` and `STUB_TMUX_EXEC`, a tmux stub that runs the window command under `env -u CODEX_HOME bash -c …`. The Codex stub records the `CODEX_HOME` it sees.
    - `test_window_codex_sees_the_home_the_gate_read`: the default home is spent and the alternate home is not. The run launches with `overage=off`, and the Codex stub sees the alternate home. A second subtest repeats this with a path containing a space and a quote (`codex home 'q'`).
    - `test_spent_snapshot_in_the_alternate_home_refuses`: the alternate home is spent and the default is not. The result is exit 2, `BLOCKED … (rc=3)`, no stub call and no write.
    - `test_unset_codex_home_resolves_to_the_default_for_both`: with no `CODEX_HOME`, the window gets `$HOME/.codex`.
  - The earlier refusal-before-any-write tests stay green. To support the new tests, `CodexjobGateTest` was split into the `_CodexjobHarness` base and the test class. `_setup`, `assertRefused` and `assertLaunched` take an optional prepared `home` and a tmux stub.
- [x] **Q2 (gate F2). Exact tail reading, widened window.** | `4e39436`
  - `_tail_lines(path, nbytes)` (`overage_approval.py:228`) reads one byte before the window start. It drops the first line only when that byte is not a newline (`:253`), so a whole snapshot that begins exactly at the window start is kept. It returns `(lines, reached_byte_0)`. If the file changes type between the scan and the open, it is unknown (a refusal) instead of an empty read. `_rollouts` already lists only regular, non-symlink files, and `O_NOFOLLOW` is kept.
  - `codex_reading` (`:320`): when a rollout has no snapshot in its window and the window did not reach byte 0, the window doubles (256 KiB, 512 KiB, … up to `CODEX_TAIL_CAP` = 8 MiB, `:196`) and the file is scanned again. A file read to byte 0 with no snapshot (a fresh session) falls through to the next older file, as before. A file whose cap is hit without reaching byte 0 and without a snapshot raises `_Unknown`, which fails closed. The 20-file limit is unchanged. Work is bounded: each file costs at most about 16 MiB of reads (the sum of the windows), and any file that falls through is at most 8 MiB long.
  - Choice beyond the brief: widening applies to every scanned file, not only the newest. An older file whose last 256 KiB has no snapshot would otherwise have the same flaw one step later. This is stricter (fails closed), and no allow path widened.
  - Tests (`test_codex_gate_s2.py`). `CodexTailWindowTest._both` runs each case through the CLI and through the real copied `codexjob` on a fresh temp HOME.
    - `test_complete_snapshot_starting_exactly_at_the_old_window_is_kept`: the gate's repro. A metadata line comes first. The spent snapshot starts exactly 262,144 bytes from EOF, and the byte before it is asserted to be `\n`. The older rollout shows included usage. Result: refuse (rc 3 / exit 2).
    - `test_spent_snapshot_past_256_kib_within_the_cap_refuses`: the snapshot is 256 KiB + 1, 256 KiB + 4 KiB, 1 MiB and 8 MiB − 4 KiB from EOF in the newest file, and the older file is unspent. Result: refuse.
    - `test_unspent_snapshot_past_256_kib_within_the_cap_allows`: the control case. The newest file is unspent at 1 MiB and the older file is spent. Result: allow (the newest reading wins).
    - `test_no_snapshot_within_the_cap_in_the_newest_file_is_unknown`: the only snapshot is 8 MiB + 64 KiB from EOF. Result: `unknown`, refuse.
    - `test_fresh_newest_rollout_falls_back_to_the_older_file`: the newest file is a fresh session with no snapshot, either small or 1 MiB. With an older spent file the result is refuse. With an older unspent file the result is allow.
    - `TailLinesTest.test_window_edges` covers the first-line keep and drop rules and the byte-0 flag. `TailLinesTest.test_reading_is_bounded` uses a 24 MiB file with no snapshot in reach, counts the bytes `os.read` returns and asserts at most 2 × 8 MiB.
- [x] **Q3 (gate F3). Negative or nonsense readings are unknown.** | `897f64a`
  - `cursor_gate` (`overage_approval.py:185`) adds `or not (0 <= pct)` to the unknown test, so a negative pool percentage returns `cursor_overage=unknown`, rc 3. A valid cursor approval still allows first. `-0.0` compares equal to 0 and is treated as 0.
  - Codex reader (`:304`): a `used_percent` below 0 or above `CODEX_PCT_MAX` = 1000 (`:197`) raises `_Unknown` ("bad number") and refuses. Exactly 1000 still counts as spent (`off`). A valid codex approval is checked before the reading, so it still allows.
  - Tests:
    - `test_overage_guards_s2.py` `CliTest.test_cursor_gate_negative_reading_is_unknown` covers −1, −0.001, −1e-9 and −1.0, each `unknown` rc 3. An approved −1 gives `approved`, and 0, 0.0 and 99.9 give `off` rc 0.
    - `CursorjobRefusalTest.test_negative_pool_reading_refuses_before_any_write` runs the real `cursorjob` with hand-written −1, −0.001 and −1e-9 pool files. Each gives exit 2, `BLOCKED: … (rc=3)` and an unchanged HOME tree.
    - `CursorjobRefusalTest.test_host_cursorpool_set_minus_one_refuses`: the gate's repro. A copy of the host's `cursorpool.py` runs `set -1 test` in a temp HOME, and the test asserts the pool file holds `-1.0`. The real `cursorjob` is then refused with no write. This ran on this host; it was not skipped.
    - `test_codex_gate_s2.py` `CodexBadPercentTest.test_cli` covers −1, −0.001, a negative primary window, 1e9, 1000.001 and 1e9 with a past reset, each `unknown` rc 3. Exactly 1000 gives `off` rc 3 (spent). 0 and 99.9 give `off` rc 0. An approved −1 and an approved 1e9 give `approved` rc 0.
    - `CodexBadPercentTest.test_codexjob` runs the real `codexjob` with −1, −0.001 and 1e9: each is refused before any call or write. 0 launches with `off`, and an approved −1 launches with `approved`.

## Fail-first (against `git archive` of `39d3bcb`, the pre-round-2 tip, with the new test files copied in)

`python3 -m unittest test_codex_gate_s2 test_overage_guards_s2` in `/tmp/wp-s2r2-ff.f5rbKh` (left in place):
```text
ERROR: test_window_edges (test_codex_gate_s2.TailLinesTest.test_window_edges)
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [minus_one]
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [minus_small]
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [primary_negative]
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [huge]
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [just_over_1000]
FAIL: test_cli (test_codex_gate_s2.CodexBadPercentTest.test_cli) [huge_but_reset]
FAIL: test_codexjob (test_codex_gate_s2.CodexBadPercentTest.test_codexjob) [minus_one]
FAIL: test_codexjob (test_codex_gate_s2.CodexBadPercentTest.test_codexjob) [minus_small]
FAIL: test_unset_codex_home_resolves_to_the_default_for_both (test_codex_gate_s2.CodexHomeHandoffTest.test_unset_codex_home_resolves_to_the_default_for_both)
FAIL: test_window_codex_sees_the_home_the_gate_read (test_codex_gate_s2.CodexHomeHandoffTest.test_window_codex_sees_the_home_the_gate_read) (alt_name=None)
FAIL: test_window_codex_sees_the_home_the_gate_read (test_codex_gate_s2.CodexHomeHandoffTest.test_window_codex_sees_the_home_the_gate_read) (alt_name="codex home 'q'")
FAIL: test_complete_snapshot_starting_exactly_at_the_old_window_is_kept (test_codex_gate_s2.CodexTailWindowTest.test_complete_snapshot_starting_exactly_at_the_old_window_is_kept)
FAIL: test_no_snapshot_within_the_cap_in_the_newest_file_is_unknown (test_codex_gate_s2.CodexTailWindowTest.test_no_snapshot_within_the_cap_in_the_newest_file_is_unknown)
FAIL: test_spent_snapshot_past_256_kib_within_the_cap_refuses (…) (from_eof=262145)
FAIL: test_spent_snapshot_past_256_kib_within_the_cap_refuses (…) (from_eof=266240)
FAIL: test_spent_snapshot_past_256_kib_within_the_cap_refuses (…) (from_eof=1048576)
FAIL: test_spent_snapshot_past_256_kib_within_the_cap_refuses (…) (from_eof=8384512)
FAIL: test_unspent_snapshot_past_256_kib_within_the_cap_allows (test_codex_gate_s2.CodexTailWindowTest.test_unspent_snapshot_past_256_kib_within_the_cap_allows)
FAIL: test_cursor_gate_negative_reading_is_unknown (test_overage_guards_s2.CliTest.test_cursor_gate_negative_reading_is_unknown) [minus_one]
FAIL: test_cursor_gate_negative_reading_is_unknown (…) [minus_small]
FAIL: test_cursor_gate_negative_reading_is_unknown (…) [minus_tiny]
FAIL: test_cursor_gate_negative_reading_is_unknown (…) [minus_one_float]
FAIL: test_host_cursorpool_set_minus_one_refuses (test_overage_guards_s2.CursorjobRefusalTest.test_host_cursorpool_set_minus_one_refuses)
FAIL: test_negative_pool_reading_refuses_before_any_write (…) [minus_one]
FAIL: test_negative_pool_reading_refuses_before_any_write (…) [minus_small]
FAIL: test_negative_pool_reading_refuses_before_any_write (…) [minus_tiny]
Ran 76 tests in 5.017s
FAILED (failures=26, errors=1)
```
Some new tests passed on the old code. These are controls, not fixes:
- `test_spent_snapshot_in_the_alternate_home_refuses`: the old gate already read the invoker's `CODEX_HOME`. Only the window was wrong.
- `test_fresh_newest_rollout_falls_back_to_the_older_file`: the fall-through behavior is unchanged.
- `test_reading_is_bounded`: the old code read only 256 KiB.
- The `huge` subtest of `CodexBadPercentTest.test_codexjob`: the old code read 1e9 as spent with credits, so it refused anyway.
- `thousand_is_spent`, `zero`, `under` and the approved rows.

The `test_window_edges` error is `TypeError: _tail_lines() takes 1 positional argument but 2 were given`. The old reader had a fixed window and returned only a list.

## Tests (after `897f64a`, rerun at the docs commit)

| Suite | Result |
|---|---|
| `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` | `Ran 810 tests` `OK` (was 795, +15 new) |
| `python3 -m unittest discover -s sidecar -p 'test_*.py'` | `Ran 276 tests` `OK` |
| `bash tools/workboard/launcher/tests/run.sh` | rc 0, `ALL REV-DONE TESTS PASSED`, `ALL FIXTURES PASSED` |
| `bash tools/workboard/launcher/tests/test_cc_cursor_records.sh` | rc 0, `cc+cursor fixtures passed` |
| `python3 tools/workboard/launcher/ccprofile.py --self-test` | rc 0 |
| `python3 tools/workboard/launcher/ccguard.py --self-test` | rc 0 |
| `git merge-base --is-ancestor main HEAD` | exit 0 |
| `git diff --check 39d3bcb..HEAD` | clean |
| `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` | `12 commits scanned` … `no leaks found` before this docs commit (rerun after it, see Proof) |

No JS was touched, so vitest was not run.

## Approval read/write-path audit (current after fix r2; traps 29, WT-14)

No new reader or writer was added in round 2. Only the rows the round changed are marked. The host-side rows were not re-grepped this round: no host file was changed or installed, and the round 1 grep still applies (`wp-s2-fix-r1.progress.md`).

| file:symbol | Kind | Human or automatic | Gate | After fix r2 | Test |
|---|---|---|---|---|---|
| `runner.py:_do_approve_overage` / shorten / revoke (S1) | write | human (Work page verb) | PHP admin + sidecar allowlist + runner re-check | unchanged | `test_runner_payload_shape_is_accepted` |
| `runner.py:_live_overage_until` → `accounts.overage_state` | read (stale check before a write) | automatic | shared reader (via accounts) | unchanged | `test_runner_s1_fix` R4–R7 |
| `accounts.py:overage_state` (board) | read (display) | automatic | shared reader, loaded by path | unchanged | `test_table_collector_agrees_with_guard`, `test_board_*` |
| `launcher/ccprofile.py:gate_reasons` | read (launch) | automatic | reader (import) | unchanged | `CcprofileGateTest`, table |
| `launcher/ccguard.py:trip` | read (in job) | automatic | reader (import) | unchanged | `CcguardTripTest`, table |
| `launcher/cursorjob` → `cursor-gate` | read (launch) | automatic | reader CLI + pool reading | **changed**: a negative reading is unknown and refuses | `CliTest.test_cursor_gate*`, `CursorjobRefusalTest` |
| `launcher/codexjob` → `codex-gate` | read (launch) | automatic | reader CLI + Codex rate-limit snapshot | **changed**: one `CODEX_HOME` for the gate and the tmux window; exact tail read, widening to 8 MiB, unknown past the cap; a bad `used_percent` is unknown | `CodexjobGateTest`, `CodexGateCliTest`, `CodexHomeHandoffTest`, `CodexTailWindowTest`, `TailLinesTest`, `CodexBadPercentTest` |
| `~/.local/bin/jobqueue:cursor_pool_block` | read pool (not approval) | automatic | 75% cap, fails open | unchanged (host file); the cursor gate fails closed after it, now on negatives too | none (out of repo) |
| `~/.local/bin/jobqueue:launch_is_blocked` | reads the launcher result | automatic | rc 2 / `BLOCKED:` is a normal tick | unchanged | read-only citation |
| `~/claude-jobs/mdu1/ccjob-p1-overage`, `~/claude-jobs/watch-ncsim-app-selector-fix.sh` | old env-flag bypasses | automatic | dated 2026-12-02 | unchanged, inert | `test_weekly_98_stops_when_approved_even_with_skip_env` |

## Known traps

2, 16, 51, WT-14:
- **2.** The only files changed are the ones the brief allows: `overage_approval.py`, `codexjob`, `test_codex_gate_s2.py`, `test_overage_guards_s2.py` and the `wp-s2*.progress.md` files. Files were staged with explicit `git add <path>`. There was no push, merge, install, restart or version bump, and nothing outside the repo except the `~/claude-jobs` progress copies.
- **16 / fail closed.** A negative or nonsense reading, a rollout with no snapshot within 8 MiB, and a rollout that changes type during the read are all unknown and refuse. No allow path was widened. The only new allow is an unspent newest snapshot found by widening the window, and that newest reading was the correct one all along.
- **51.** Nothing is PARTIAL. Two limits are stated, not fixed. First, a launch gate still cannot stop a window that fills mid-job (fix r1 R2). Second, a Codex session whose newest snapshot is more than 8 MiB back is refused until it writes a new snapshot or Sarge approves. That is intended, but it can block a long tool-output tail.
- **WT-14.** The audit table above is current. The gate and the launched Codex now read the same home. No new host reader or writer.

## Proof

After this file was committed: `cmp docs/plans/wp-s2-fix-r2.progress.md ~/claude-jobs/wp-s2-fix-r2.progress.md`, `cmp docs/plans/wp-s2-fix-r1.progress.md ~/claude-jobs/wp-s2-fix-r1.progress.md` and `cmp docs/plans/wp-s2.progress.md ~/claude-jobs/wp-s2.progress.md` all print nothing. The gitleaks rerun is recorded in the commit report.
