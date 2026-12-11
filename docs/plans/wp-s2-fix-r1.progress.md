# WP-S2 (SAFETY) fix round 1 progress

Branch `feat/wp-s2`, worktree `/media/4TB/nc-tower-wt/wp-s2`, fix round 1 of at most 3. Push allowed: NO. Inputs: gate review `~/claude-jobs/reviews/rev-wp-s2.r1.md` (Codex, FIX NEEDED, F1–F7) and Alfred's line review `~/claude-jobs/reviews/linereview-wp-s2.md` (F1, F2, F5, F6, F7 confirmed; F3, F4 rejected). Plan: `docs/plans/work-page-redesign.md` section 6.2 and slice WP-S2.

Nothing was installed on the host. No file under `~/.local/bin`, no systemd unit and no file under the real `~/claude-jobs/approvals` was read by a test or written. `~/.local/bin/jobqueue` and `~/.local/bin/cursorjob` were read only, for the citations and the hash below. `tests/run.sh` hashes the live launchers before and after and passed.

Runtime: Claude Opus 5.5 (high). Every fix-round commit is authored by Sarge and ends with `Co-authored-by: cc (model: opus)`.

## Items

- [x] **R1 (gate F1). Cursor gate fails closed.** | `bf19e4a`, fixture follow-up `fc830c8`
  - `overage_approval.cursor_gate` (`tools/workboard/launcher/overage_approval.py:162`): with no valid cursor approval, a missing, stale (24 h or more), malformed, non-object, bool, non-finite or future-dated pool reading now refuses (rc 3, `cursor_overage=unknown`). A valid cursor approval still allows (`approved`), and a fresh reading under 100% still allows (`off`) (fix r2 Q3: a negative reading is now unknown and refuses; see `wp-s2-fix-r2.progress.md`). `cursorjob` was not changed: it already turns any non-zero gate rc into `exit 2` and prints a `BLOCKED:` line before its first write.
  - Tests: `CliTest.test_cursor_gate`. The `stale`, `missing`, `malformed` and `bool_pct` rows now expect a refusal. New rows: `nan_pct`, `inf_age`, `from_the_future` (negative age), `not_an_object`, `approved_with_unknown` (allowed, approved), `approved_with_stale`, `p2_file_unknown`. Also `CursorjobRefusalTest.test_unknown_pool_without_approval_refuses_before_any_write` (missing, stale and future readings each give exit 2, a BLOCKED line and no file written).
  - `fc830c8`: `tools/workboard/launcher/tests/test_cc_cursor_records.sh` now plants a fresh 10% reading in its temp HOME. Without it the foreground `cursorjob` fixture is refused by the fail-closed gate. This is the one edit outside the files the brief listed by name. It is in the launcher test directory, and R1 made it necessary.
  - **Operational consequence.** After install, every Cursor launch is refused until `cursorpool.py set` refreshes `~/claude-jobs/queue/cursor-pool.json` (last written by hand on 2026-11-28) or a Work page `cursor` approval exists. Cursor is under `CURSOR_RESERVE` today, so no launch is lost now.
- [x] **R2 (gate F2). A Codex approval now changes the launch decision.** | `f077370`
  - New `codex_gate()` and the `overage_approval.py codex-gate` CLI (`overage_approval.py:319`). Exit 0 allows, exit 3 refuses. Output is only `codex_overage=approved|off|unknown` and `codex_overage_reason=<short text>`, never file contents or the credit balance.
  - Signal: the newest rollout files under `${CODEX_HOME:-~/.codex}/sessions`, sorted by mtime (`rollout-*.jsonl`, at most 20, symlinks not followed). From the last 256 KiB of each, the gate takes the last line carrying `payload.rate_limits` whose `limit_id` is absent or `codex`. Lines that only mention `"rate_limits"` without being a snapshot are skipped. A snapshot line that does not parse is treated as unknown. A window is SPENT when `used_percent >= 100` and `resets_at` is still in the future. A `resets_at` in the past means the window has reset, so an old reading stays correct. (Fix r2 changed this; see `wp-s2-fix-r2.progress.md`. Q1: the tmux window gets the same `CODEX_HOME` the gate read. Q2: the 256 KiB window keeps a whole first line and widens up to 8 MiB before it gives up (unknown). Q3: a `used_percent` below 0 or above 1000 is unknown.)
  - Decision, in order: valid `codex` approval (the existing reader) allows, state `approved`. A snapshot with no spent window allows, state `off`. A spent window with `has_credits: false` allows, state `off`: nothing can be billed, and the job ends `paid_wait` through the existing usage-limit path. A spent window with credits available, or possibly available (a missing credits object counts as possibly available), refuses, state `off`. No readable snapshot, a malformed line, wrong types, non-finite numbers or deep nesting refuse, state `unknown` (fail closed).
  - `codexjob` (lines 447–465) runs the gate right after the argument check. That is BEFORE the Unified Codex priority hook (`jobadvance.py yield-check`, line 473), the pregate hook, the worktree, the lock, the log, the tmux window and any file write. A refusal prints `BLOCKED: Codex overage gate refused (rc=N): <reason>` and exits 2. So does a missing `overage_approval.py`, or output without `approved|off`. The start line keeps `overage=approved|off` from the same decision. jobqueue treats this as a normal tick, read-only check: `~/.local/bin/jobqueue:53` `LAUNCH_BLOCKED_RC = 2`, `:850–862` `launch_is_blocked` (rc 2 or a `BLOCKED:` line counts as blocked), and `:972–990` `finish_tick_launch` (a blocked launch counts as a successful tick and the job stays queued).
  - Tests: `tools/workboard/tests/test_codex_gate_s2.py`.
    - `CodexjobGateTest` runs the real `codexjob` from a temp copy, with a temp HOME and stub `codex`, `tmux`, `jobadvance.py` and `joblock.sh` that record every call. A refusal must give exit 2, a BLOCKED line, no recorded call and an unchanged HOME tree.
    - Refusal cases: `test_spent_window_refuses_before_any_invocation_or_write` covers no approval, malformed, empty, expired, names_p2, names_cursor, only_p2_file, only_cursor_file, overlong (13 h) and oversize. `test_unknown_reading_refuses_before_any_invocation_or_write` covers no rollout and a malformed rollout. `test_missing_reader_refuses` covers a missing reader.
    - Allowed launches (`test_allowed_launches`): a valid approval with a spent window, no spent window, a spent window with no credits, and reset windows.
    - `CodexGateCliTest` runs the same approval cases through the CLI. It adds the unknown shapes (`test_unknown_reading_refuses`: 14 cases), a spent primary window, the last snapshot line winning, the newest file by mtime winning, falling back past a file with no snapshot, a snapshot after 600 KB of filler, `CODEX_HOME`, a symlinked rollout and usage. Every CLI case asserts that the fake balance is never printed. `test_codexjob_reads_the_same_reader` (a source-string test) was removed in `bf19e4a`.
  - **A launch gate cannot stop a window that fills mid-job.** A job that starts below 100% and fills a window while running still meets the provider's usage limit. When credits are available, Codex may spend them until the job ends. Only an in-job guard (a Codex equivalent of `ccguard`) could stop that, and none exists. This gate only stops a launch that starts with a spent window.
  - **Operational consequence.** At the line review, the weekly (secondary) window was at 100% with credits available, and it still was when checked for this round (structure and the two percentages only, no balance). Once installed, every Codex launch, including Codex gate reviews, will need a Work page `codex` approval until the weekly window resets. This follows Sarge's 2026-12-02 rule: overage needs his explicit approval each time. The gate was not weakened to avoid this. Announce the install to Sarge first.
- [x] **R3 (gate F5). One approval decision for the board.** | `1fe35fa`
  - `accounts.overage_state` (`tools/workboard/accounts.py:122`) now loads `tools/workboard/launcher/overage_approval.py` by path next to `accounts.py` (`_approval_reader`, line 100, the same style as `runner._load_py`; a failed load is not cached) and calls `check()`. Approved maps to `on`, or to `expiring` within `EXPIRING_S` (15 min), with the reader's `until`. Any refusal, and any load or reader error, maps to `off`. p1 and non-capable accounts stay `never`, and their files are never read. The output shape is unchanged. The old `_read_approval` and `_READ_CAP` are gone.
  - **How the collector starts (no PYTHONPATH assumption).** `tools/workboard/systemd/nc-tower-workboard.service` is a user unit with `ExecStart=%h/.local/bin/workboard-collect`, which `install-collect.sh` installs as a copy of `collect.py`. It reads `EnvironmentFile=-%h/.config/workboard/collect.env`, which sets `PYTHONPATH=/media/4TB/nc-tower/tools/workboard:/media/4TB/nc-tower` (`install-collect.sh:90`). `collect.py` does `import accounts`, so `accounts.py` is the checkout copy, and `Path(__file__).resolve().parent / "launcher"` is the checkout's launcher directory. The reader is never looked up through PYTHONPATH. After this branch merges, the board shows what the guards in this checkout decide. The live host launchers are not installed yet, so they still run their own old logic until Alfred installs them.
  - Fixture: in `tools/workboard/tests/fixtures/overage_approval_cases.json`, 12 rows flip from `collector: "on"` to `"off"`: unknown_account, past_12h_from_at, at_in_the_future, duration_disagrees, duration_is_bool, extra_key, missing_user, bad_user, until_not_utc_z, until_epoch_number, group_writable_file and world_writable_dir. `SharedTableTest.test_table_collector_agrees_with_guard` fails if any row has collector in (on, expiring) without guard true, or the reverse. `test_every_row_through_every_reader` checks the live answers against the table.
  - New: `test_board_reader_error_is_off`, `test_board_never_reads_p1_or_non_capable`, `test_board_loads_the_launcher_reader_by_path` and `test_board_shape_and_expiring`. `test_runner_payload_shape_is_accepted` now also asserts that a runner-written file reads `on` on the board, with the reader's until, and `off` at expiry.
  - Runner suite: `runner._live_overage_until` uses the same function (WP-S1 R4). The stricter rule changed exactly the tests that planted a bare `{account, until[, user]}` file, a shape the guards already refuse: `test_runner_s1_fix.plant_approval` (which broke four R4–R7 tests with `stale_overage`), `test_accounts.test_p2_overage_states` and `test_collect.test_accounts_block_wired_with_overage_and_null_sources`. They now plant the exact runner payload (`runner._overage_payload` + `runner.write_approval`, or the same six keys). `test_p2_overage_states` also pins that a bare file now reads `off`. No runner code changed.
- [x] **R4 (gate F6, narrow). The active cursorjob install row.** | `7c389a4`
  - In `tools/workboard/launcher/SOURCES.md`, the ACTIVE `cursorjob` row changed from `31a530d5…` to `8dacd2ff34a762314ce9e366bd1216e1ba105eb52a501eec36569c83347bb0f5`, the "WP-S2 re-sync" value. A read-only `sha256sum ~/.local/bin/cursorjob` gives the same hash. The install note in the same file now says `codexjob` also refuses without the reader.
  - Tests in `tools/workboard/tests/test_sources_install_s2.py`:
    - `test_active_cursorjob_row_is_the_resync_row` checks the active row against the re-sync row.
    - `test_install_dry_run_lists_cursorjob_and_the_reader` plants a temp install home with the committed blob that carries each active row's hash (cursorjob from `98d66d1`, joblock.sh from `a687a85`, the rest from HEAD). `install.sh --dry-run` must then exit 0, list `cursorjob` and `overage_approval.py`, and change nothing.
    - `test_resync_rows_are_not_install_rows` keeps ccprofile.py, ccguard.py and codexjob out of the install map.
  - **Not done, on purpose:** the other six active rows (grokjob, ccjob, joblock.sh, clawjob, launch-fu.sh, chain-w3.sh) were not re-synced. They drift on main for reasons that have nothing to do with WP-S2: the live grokjob matches, but the live ccjob, joblock.sh and clawjob do not match their rows, and `test_install.sh` plants `efaa7c1` copies. `tests/test_install.sh` fails identically on main and on this branch (below). A full install and rollback proof is outside this slice.
- [x] **R5 (gate F7, docs). Builder model record.** | this commit
  - The three earlier branch commits (`98d66d1`, `0ec7cd9`, `cf50a33`) carry `Co-authored-by: cc (model: sonnet)` because the build brief required that trailer. The build actually ran on Claude Opus 5.5. History was not rewritten. Every fix-round commit (`bf19e4a`, `fc830c8`, `f077370`, `1fe35fa`, `7c389a4` and this docs commit) carries `Co-authored-by: cc (model: opus)`.

## Rejected by the line review, not changed

- **Gate F3 (runner provenance).** The reader and the runner run as the same UID. A provenance token, HMAC key or log cross-check would be readable and forgeable by that same user, so it adds no boundary, only complexity. The threat model (WP-S1 gate note 7) excludes same-UID forgery. The real controls stay: strict owner, mode, symlink and shape checks, the 12 h cap, p1 never, and S1's typed confirm and preview hash on the page path.
- **Gate F4 (Haiku usage probe before the gate).** The probe is how the launch gate gets its reading; `rate_limit_info` arrives only with a request. It is a one-word reply on the cheapest model and was carried verbatim from the live baseline. `ccprofile.probe` and `resolve` are unchanged. Reusing a fresh usage stamp instead of probing is logged as an optional later tooling item.
- **Builder item A (the 5 h 98% stop leaves a p2 approval little to do).** Stays as built. Changing the threshold needs a Sarge ruling.

## Approval read/write-path audit, refreshed (traps 29, WT-14)

Re-grepped this repo (`tools/`, `sidecar/`) and, read-only, `~/.local/bin`, `~/claude-jobs/*.sh` and `~/claude-jobs/reviews/*.sh` for `overage-`, `overage_approval`, `codex-gate`, `cursor-gate` and `approvals/`. The host has no reader beyond the rows below. The only host matches were the Claude CLI binary (a string match) and `~/.local/bin/test_finish_triage.py:704`, which names a job "overage-sample". The live launchers are still the pre-WP-S2 copies.

| file:symbol | Kind | Human or automatic | Gate | After fix r1 | Test |
|---|---|---|---|---|---|
| `runner.py:_do_approve_overage` / shorten / revoke (S1) | write | human (Work page verb) | PHP admin + sidecar allowlist + runner re-check | unchanged; its payload is the only shape the reader accepts | `test_runner_payload_shape_is_accepted` |
| `runner.py:_live_overage_until` → `accounts.overage_state` | read (stale check before a write) | automatic | shared reader (via accounts) | **changed**: now the guards' decision | `test_runner_s1_fix` R4–R7, full runner suite |
| `accounts.py:overage_state` (board) | read (display) | automatic | shared reader, loaded by path | **changed**: on/expiring iff the guards approve; any error is off | `test_table_collector_agrees_with_guard`, `test_every_row_through_every_reader`, `test_board_*` |
| `launcher/ccprofile.py:gate_reasons` | read (launch) | automatic | reader (import) | unchanged in fix r1 | `CcprofileGateTest`, table |
| `launcher/ccguard.py:trip` | read (in job, each check) | automatic | reader (import) | unchanged in fix r1 | `CcguardTripTest`, table |
| `launcher/cursorjob` → `cursor-gate` | read (launch) | automatic | reader CLI + pool reading | **changed**: an unknown reading with no approval refuses | `CliTest.test_cursor_gate`, `CursorjobRefusalTest` |
| `launcher/codexjob` → `codex-gate` | read (launch) | automatic | reader CLI + Codex rate-limit snapshot | **changed**: refuses before any call or write when a window is spent and credits may be spent without approval, or the reading is unknown | `CodexjobGateTest`, `CodexGateCliTest` |
| `~/.local/bin/jobqueue:cursor_pool_block` | read pool (not approval) | automatic | 75% cap, fails open | unchanged (host file); the new cursor gate fails closed after it | none (out of repo) |
| `~/.local/bin/jobqueue:launch_is_blocked` | reads the launcher result | automatic | rc 2 / `BLOCKED:` is a normal tick | unchanged; cited for the codexjob refusal | read-only citation |
| `~/claude-jobs/mdu1/ccjob-p1-overage`, `~/claude-jobs/watch-ncsim-app-selector-fix.sh` | old env-flag bypasses | automatic | dated 2026-12-02 | unchanged, inert (see wp-s2.progress.md G) | `test_weekly_98_stops_when_approved_even_with_skip_env` |

## Fail-first (against `git archive` of HEAD `cf50a33`, the new tests copied in)

`python3 -m unittest test_overage_guards_s2.py test_codex_gate_s2.py test_sources_install_s2.py` in `/tmp/wp-s2r1-ff.XchXWP` (left in place):
```text
Ran 64 tests in 3.891s
FAILED (failures=65, errors=5)
     16 AssertionError: 2 != 3 : usage: overage_approval.py check <account> | cursor-gate      (no codex-gate verb)
     12 AssertionError: 'on' != 'off'                                                         (board said on, guards refuse)
     10 AssertionError: 2 != 0 : usage: overage_approval.py check <account> | cursor-gate
      9 AssertionError: 0 != 3 : cursor_overage=unknown                                       (Cursor failed open)
AssertionError: 0 != 2 : started slot1 tmux cc:codex-s2r1test ... overage=off push=NO ...   (codexjob launched with a spent window, no approval)
AssertionError: 1 != 2 : .../cursorjob: line 33: .../.local/bin/joblock.sh: No such file or directory   (cursorjob ran past the gate with no pool reading)
AttributeError: module 'accounts' has no attribute '_approval_reader'
AssertionError: Tuples differ: ('~/.[18 chars]b', '31a530d5…') != ('~/.[18 chars]b', '8dacd2ff…')
```
The archive is not a git checkout, so `test_install_dry_run_lists_cursorjob_and_the_reader` errored there on `git log` rather than on the row itself. The row failure is the `Tuples differ` line above. Later small additions (the infinite-`resets_at` test helper fix, the runner-file-reads-on board assertion) were made after this run.

## Tests (after `7c389a4`)

| Suite | Result |
|---|---|
| `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` | `Ran 795 tests` `OK` (was 771) |
| `python3 -m unittest discover -s sidecar -p 'test_*.py'` | `Ran 276 tests` `OK` |
| `bash tools/workboard/launcher/tests/run.sh` | rc 0, `ALL FIXTURES PASSED` (live launcher hashes unchanged) |
| `bash tools/workboard/launcher/tests/test_cc_cursor_records.sh` | `cc+cursor fixtures passed` |
| `python3 tools/workboard/launcher/ccprofile.py --self-test` | rc 0 |
| `python3 tools/workboard/launcher/ccguard.py --self-test` | rc 0 |
| `bash tools/workboard/launcher/tests/test_install.sh` | rc 1 on this branch and rc 1 on `main` (a temp detached worktree, since removed). Both print the same seven `live file drifted since baseline` lines and then `dry-run refused; no files changed`. Pre-existing, see R4. |
| `git merge-base --is-ancestor main HEAD` | exit 0 |
| `git diff --check main..HEAD` | clean |
| `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` | `8 commits scanned` … `no leaks found` (re-run after this commit, see Proof) |

No JS was touched, so vitest was not run.

## Known traps

2, 16, 25, 28, 29, 51, 68 and WT-14:
- **2.** Only the brief's files were changed, plus `launcher/tests/test_cc_cursor_records.sh` (R1). Explicit `git add <path>`. No push, merge, install, restart or version bump.
- **16 / fail closed.** Unknown Cursor and Codex readings refuse. A missing reader refuses in both launchers. A board reader error shows `off`.
- **25.** No `npm install` and no vitest (no JS).
- **28.** One shared table feeds the reader, both Claude guards and the board, and the board now agrees row for row.
- **29 / WT-14.** The audit table is refreshed above. The board, the runner stale check and the launch guards share one reader.
- **51.** Nothing is left PARTIAL. The two operational consequences (Cursor refused until the pool is refreshed, Codex needing approval while the weekly window is spent) and the mid-job limit are stated above.
- **68.** No new idempotency or lock path. Both gates are read-only.

## Proof

`cmp docs/plans/wp-s2-fix-r1.progress.md ~/claude-jobs/wp-s2-fix-r1.progress.md` and `cmp docs/plans/wp-s2.progress.md ~/claude-jobs/wp-s2.progress.md` both print nothing (run after this file was committed).
