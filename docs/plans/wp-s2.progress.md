# WP-S2 (SAFETY) progress: host guard integration

Plan: `docs/plans/work-page-redesign.md` (r3) section 6.2 and the WP-S2 slice. Branch `feat/wp-s2`, worktree `/media/4TB/nc-tower-wt/wp-s2`. Push allowed: NO. Nothing was installed on the host; every live file under `~/.local/bin` is unchanged (`tests/run.sh` hashes them before and after).

**Fix round 1 (2026-12-05):** see `docs/plans/wp-s2-fix-r1.progress.md`. It makes the Cursor gate fail closed, makes a Codex approval change the launch decision, puts the board on the guards' reader and fixes the active `cursorjob` install row. Items 6 and 7 and notes B–D below are updated to match.

**Fix round 2 (2026-12-05):** see `docs/plans/wp-s2-fix-r2.progress.md`. The Codex gate and the launched Codex share one `CODEX_HOME`, the rollout tail is read exactly and widens up to 8 MiB, and negative or nonsense usage readings refuse.

**Base.** The brief named `main 46217ae`. WP-S2 depends on WP-S1 (the approval writer), which was merged to local main afterwards (`950f063 Merge feat/wp-s1`). The branch had no commits, so it was fast-forwarded to `950f063` (`git merge --ff-only main`) so that the reader could be tested against the real runner payload and collector. Nothing else was rebased or rewritten.

**Builder model.** The brief's trailer `Co-authored-by: cc (model: sonnet)` is used on every commit as instructed. The session actually ran on Claude Opus 5.5, not Sonnet. Alfred can correct the trailer before merge if the record should say so.

## Items

- [x] 1. Record the files WP-S2 changes. See "Files" below. | `0ec7cd9`
- [x] 2. Re-sync the stale repo copies of `ccprofile.py`, `ccguard.py`, `codexjob` and `cursorjob` from live, verbatim, so the review diff is against what runs. sha256 values are in `SOURCES.md`. | `98d66d1`
- [x] 3. One shared reader, `tools/workboard/launcher/overage_approval.py`, in place of `P2_OVERAGE_OK_UNTIL` / `OVERAGE_OK_UNTIL`. It approves only when the file is valid, `until` is in the future and at most 12 h from both `at` and now, the file is the runner's exact payload, and the account matches. p1 never opens a file. | `0ec7cd9`
- [x] 4. `ccprofile.py` launch gate reads `overage-p2.json`. The 5 h 98% and weekly 98% blocks always apply. p1 ignores any file. | `0ec7cd9`
- [x] 5. `ccguard.py` in-job stop reads `overage-p2.json` on every check, so an expiry or revoke stops the job on its next overage reading. The 5 h 98% and weekly 98% stops always apply. The `CC_GUARD_SKIP_WEEKLY` override is removed (it let a p2 window skip the weekly stop, which plan 6.2 forbids). | `0ec7cd9`
- [x] 6. Cursor. The existing equivalent was found: `jobqueue cursor_pool_block`, a 75% builder cap that fails open on a stale reading, plus `CURSOR_RESERVE`. `cursorjob` refuses before its first write (exit 2, `BLOCKED:`) unless Cursor overage is approved or a fresh pool reading (under 24 h) is below 100%. A spent pool, a missing, stale or malformed reading, or a gate that cannot run all refuse. Since fix r1 an unknown reading fails closed. Since fix r2 a negative reading is unknown too (`wp-s2-fix-r2.progress.md`). | `0ec7cd9`, `bf19e4a`, `897f64a`
- [x] 7. Codex. `codexjob` runs `overage_approval.py codex-gate` before its priority hook, lock, log, tmux and any write. It refuses (exit 2, `BLOCKED:`) when the newest Codex rate-limit snapshot shows a spent window with credits that may be spent and no valid `codex` approval exists, and when no snapshot can be read. The usage-cap `paid_wait` stop is unchanged. A window that fills mid-job is not stopped by a launch gate. | `0ec7cd9`, `f077370`
- [x] 8. pushdeploy run-now: no second door. Tests pin three things: `run()` does nothing without ENABLED or `--live`; the runner's `run_now_argv` is the only `--live` in `runner.py`; `--live` and ENABLED each proceed. | `0ec7cd9`
- [x] 9. Install path: `install.sh` installs the reader beside `cursorjob` (`new_rows`). The re-sync table in `SOURCES.md` is written so that `install.sh` does not start installing `ccprofile.py`, `ccguard.py` or `codexjob`. | `0ec7cd9`
- [x] 10. Progress file, the same file under `~/claude-jobs/`, and the `cmp` check. | this commit

## Ruling items in the brief (trap 27)

| Ruling | Status in WP-S2 |
|---|---|
| Guards read the approval file instead of a hard-coded date | Done (items 3–5) |
| p1 overage never, refused at every layer | Done. The reader never opens a p1 file; `ccprofile` and `ccguard` only ask for p2 when the profile is 2. Tests cover p1 with its own file and with a p2 file present. |
| Max 12 h | Done. The reader refuses `until - at > 12 h` and `until - now > 12 h`. |
| Expiry turns overage off automatically, fail closed | Done. `until <= now` refuses, `ccguard` re-reads on every check, and every malformed or missing case refuses (shared table). |
| 5 h 98% and weekly 98% stops remain | Done as written. **Consequence, needs a ruling:** see A. |
| Default 2 h, 15-minute steps (UI) | Not this slice: WP-S1 sidecar and WP-S3 UI. The guards accept any valid `until` up to 12 h. |
| Typed confirm and preview hash | Not this slice: WP-S1 (server) and WP-S3 (dialog). WP-S2 adds no verb or endpoint. |
| Codex and Cursor get the same reader | Done and enforced at launch since fix r1 (items 6 and 7) |
| Changes to host scripts on the backups convention; Alfred line-by-line | Nothing installed. Install steps below use `.bak-<ts>-wp-s2`. |

## Files

| File | Change |
|---|---|
| `tools/workboard/launcher/overage_approval.py` | new: the reader, plus the `check <account>` and `cursor-gate` CLIs |
| `tools/workboard/launcher/ccprofile.py` | `p2_overage_approved()` replaces the date window; 5 h block unconditional; self-test rewritten |
| `tools/workboard/launcher/ccguard.py` | `p2_overage_approved_file()` replaces the window; 5 h and weekly stops unconditional; `CC_GUARD_SKIP_WEEKLY` gone; self-test rewritten |
| `tools/workboard/launcher/cursorjob` | overage gate before the first write; `overage=` on the start line |
| `tools/workboard/launcher/codexjob` | records `overage=on/off` from the reader |
| `tools/workboard/launcher/install.sh` | `new_rows`: install `overage_approval.py` beside `cursorjob` |
| `tools/workboard/launcher/SOURCES.md` | WP-S2 re-sync table (sha256 of the live files) and an install note |
| `tools/workboard/launcher/tests/test_cc_cursor_records.sh` | copies the reader; the fake `claude` also answers the fresh probe that the synced live `ccprofile.py` runs for `CC_PROFILE=1` |
| `tools/workboard/tests/test_overage_guards_s2.py` | new, 40 tests |
| `tools/workboard/tests/fixtures/overage_approval_cases.json` | new shared table, 30 rows |

Size: 505 changed lines outside tests and fixtures (`git diff --stat`), counting the two rewritten `--self-test` blocks (about 120 lines). That is about the Sonnet slice limit in section 7.

## Approval read/write-path audit (trap 29, WT-14)

Re-grepped `~/.local/bin`, `~/claude-jobs/*.sh`, `~/claude-jobs/reviews/*.sh` and this repo for `OVERAGE_OK`, `P2_OVERAGE`, `ALLOW_OVERAGE`, `SKIP_WEEKLY`, `CC_GUARD_MDU` and `overage-`.

| file:symbol | Kind | Human or automatic | Gate | After WP-S2 | Test |
|---|---|---|---|---|---|
| `tools/workboard/runner.py:_do_approve_overage` / `_do_shorten_overage` / revoke (S1) | write | human (Work page verb) | PHP admin + sidecar allowlist + runner re-check (S1) | unchanged; the reader accepts exactly `_overage_payload` | `test_runner_payload_shape_is_accepted` |
| `tools/workboard/accounts.py:overage_state` (S1/D3) | read (board) | automatic | none (display) | unchanged; stricter guard is a subset | shared table `collector` column |
| `launcher/ccprofile.py:gate_reasons` | read (launch) | automatic | reader | file replaces the date | `CcprofileGateTest`, table |
| `launcher/ccguard.py:trip` | read (in job) | automatic | reader, every check | file replaces the date; skip-weekly gone | `CcguardTripTest`, table |
| `launcher/cursorjob` | read (launch) | automatic | `overage_approval.py cursor-gate` | new refusal | `CursorjobRefusalTest`, `CliTest.test_cursor_gate` |
| `launcher/codexjob` | read (launch) | automatic | `overage_approval.py codex-gate` (fix r1) | refusal before any call or write | `CodexjobGateTest`, `CodexGateCliTest` (fix r1) |
| `~/.local/bin/jobqueue:cursor_pool_block` | read pool (not approval) | automatic | 75% cap, fails open | unchanged | none (host file, out of repo) |
| `~/claude-jobs/mdu1/ccjob-p1-overage` (lines 40–75) | env bypass of the p2 launch gate + exports `CC_GUARD_SKIP_WEEKLY` / `CC_GUARD_ALLOW_OVERAGE` | automatic | dated `2026-12-02` only | dead by date; `ccguard` no longer honours `CC_GUARD_SKIP_WEEKLY` and never read the other two outside its self-test | `test_weekly_98_stops_when_approved_even_with_skip_env` |
| `~/claude-jobs/watch-ncsim-app-selector-fix.sh:54` | sets those env flags, calls the above | automatic | none | not running (checked with `ps`); flags inert | as above |
| `runner.py:run_now_argv` → `pushdeploy.py run --live` | live deploy door | human (verb) | S1 preview, armed probe, every pushdeploy check | unchanged; the only `--live` | `PushdeployRunNowTest` |

## Tests

New: `python3 -m unittest tools/workboard/tests/test_overage_guards_s2.py` → `Ran 40 tests ... OK`. All the brief's cases are covered:
- expired file ignored (`expired`, `until_equals_now`, `test_expiry_mid_job_stops_on_next_reading`)
- missing or malformed JSON fails closed (`missing_file`, `malformed_json`, `empty_file`, `json_array`, `test_deeply_nested_json_is_a_refusal`, `test_oversized_file_is_a_refusal`, `test_missing_reader_module_fails_closed` ×2, `test_missing_gate_refuses`)
- p1 with a file still blocked (`p1_with_its_own_file`, `test_p1_with_files_still_blocked`, `test_p1_with_files_stops`, `test_p1_file_is_never_opened`)
- a file for another account ignored (`p2_file_names_codex`, `p2_file_names_p1`, `test_foreign_file_ignored`, `p2_file_not_cursor`)
- a file past 12 h from `at` ignored (`past_12h_from_at`, `until_over_12h_from_now`)
- run-now refuses without ENABLED unless the runner passes `--live` (`PushdeployRunNowTest`)

Fail-first: the same test file plus the fixture and the reader, run on a `git archive` of `98d66d1` (the verbatim live guards), gave `Ran 40 tests` / `FAILED (failures=3, errors=48)` (subtests counted). Excerpts:
```text
AttributeError: <module '_s2_ccguard' ...> does not have the attribute 'APPROVALS_DIR'
AttributeError: <module '_s2_ccprofile' ...> does not have the attribute 'APPROVALS_DIR'
FAIL: test_spent_pool_without_approval_refuses_before_any_write
FAIL: test_missing_gate_refuses
FAIL: test_codexjob_reads_the_same_reader
```
On that archive, only the reader, CLI and pushdeploy tests pass. They pin behaviour that the guard changes do not touch.

Full runs (after `0ec7cd9`). `fasttest` refuses this repo ("not an nc-gcs checkout"), so the plan's section 7 commands were used:

| Suite | Result |
|---|---|
| `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` | `Ran 771 tests` `OK` |
| `python3 -m unittest discover -s sidecar -p 'test_*.py'` | `Ran 276 tests` `OK` |
| `bash tools/workboard/launcher/tests/run.sh` | rc 0, `ALL FIXTURES PASSED` (live launcher hashes unchanged) |
| `bash tools/workboard/launcher/tests/test_cc_cursor_records.sh` | `cc+cursor fixtures passed` |
| `npx vitest run` (live `node_modules` symlinked, no install) | `Tests 1 failed / 305 passed (306)`: pre-existing, see F |
| `bash tools/workboard/launcher/tests/test_install.sh` | rc 1: pre-existing, see F |
| `ccprofile.py --self-test`, `ccguard.py --self-test` | OK |
| gitleaks 8.30.1 `dir` over every changed file | `no leaks found` |

## Found, not fixed — needs Alfred

- **A. The 5 h 98% rule leaves a p2 approval almost nothing to do (needs a Sarge ruling).** Plan 6.2 and the brief say the 5 h 98% stop "still applies and cannot be overridden by an approval". Built exactly that way. But Claude overage starts only after the included 5 h window is full, at or above 100%, so `ccprofile` blocks and `ccguard` stops a p2 job at 98% before any overage can be billed. A p2 approval now only tolerates an "overage in use" flag or a "rejected" status below 98%. The old overnight window skipped the 5 h stop for that reason. If Sarge wants an approval to let p2 run into overage, the change is two lines (`ccprofile.gate_reasons` launch-limit branch, `ccguard.trip` five_hour branch) plus a flip of two tests. Weekly 98% would still stop. Not changed without a ruling (trap 31).
- **B. Superseded by fix r1 R1: unknown readings now refuse.** Original note: Cursor unknown readings are not refused. `~/claude-jobs/queue/cursor-pool.json` was last written 2026-11-28 by hand (`cursorpool.py set`). A strict fail-closed gate would refuse every Cursor launch today, including the Composer gate reviews. `cursor-gate` refuses only on a fresh reading of 100% or more. A stale or missing reading is recorded as `overage=unknown` and allowed, matching `jobqueue`'s fail-open convention. Needs a ruling: either an automated pool reading or "refuse when unknown".
- **C. Superseded by fix r1 R2: the Codex rate-limit snapshot is the pre-launch signal.** Original note: Codex approval is recorded, not enforced. Codex CLI credit spend is an account setting, not a launcher switch. A cap still ends the job as `paid_wait`, approved or not. A real gate would need either a pre-launch "capped" signal (for example jobadvance's `paid_wait` queue row with `retry_at` still ahead) that refuses unless approved, or the account setting. Needs a ruling on what a Codex approval should permit.
- **D. Superseded by fix r1 R3: the board asks the same reader.** Original note: the board can say "on" while the guards refuse. `accounts.overage_state` (S1/D3) does not check the `at` stamp, `duration_s`, extra keys, `user`, the stamp format or file and dir permissions. The shared table pins every such row (`collector: "on"`, `guard: false`). The reverse never happens: a test asserts that whenever a guard approves, the board shows on or expiring. Suggest that the collector call `overage_approval.check` in a later slice, so the page shows exactly what the guards honour (WT-14).
- **E. Install is Alfred's step.** Nothing on the host was changed. Suggested order, each with a backup on the existing convention:
  ```bash
  ts=$(date +%Y%m%d-%H%M%S); R=/media/4TB/nc-tower/tools/workboard/launcher; B=~/.local/bin
  for f in ccprofile.py ccguard.py codexjob cursorjob; do cp -p "$B/$f" "$B/$f.bak-$ts-wp-s2"; done
  # live hashes must still match SOURCES.md "WP-S2 re-sync" before copying (else re-diff first)
  install -m 755 "$R/overage_approval.py" "$B/overage_approval.py"   # FIRST: cursorjob refuses without it
  for f in ccprofile.py ccguard.py codexjob cursorjob; do install -m 755 "$R/$f" "$B/$f"; done
  python3 "$B/ccprofile.py" --self-test && python3 "$B/ccguard.py" --self-test
  ```
  `~/claude-jobs/approvals` must be mode 0700 and owned by vdroners (the S1 runner creates it that way). A group- or world-writable dir or file is a refusal.
- **F. Pre-existing failures (not WP-S2).** (1) `tests/test_install.sh` plants `efaa7c1` launcher files, but `SOURCES.md` on main already lists the 2026-12-02 re-sync hashes (for example grokjob `efaa7c1` = `8e8b6a3d…`, SOURCES = `c95cefd8…`), so every row reads as drifted and the dry run refuses. The same happens on main. (2) vitest `workboardCommands > uses the same verb list as the runner allowlist`: the UI verb list does not yet match the S1 sidecar `VERBS`. WP-S2 changes no JS and no sidecar file. This belongs to S3/S4.
- **G. Dormant overage one-offs.** `~/claude-jobs/mdu1/ccjob-p1-overage` (p2 gate bypass dated 2026-12-02) and `~/claude-jobs/watch-ncsim-app-selector-fix.sh` still carry the old env flags. Both are inert now, but they are confusing next to an approval file. Suggest renaming them to `.retired-<ts>`.

## Known traps

2, 16, 25, 68, WT-14 (brief) and 27–40, 47, 51, 66 (inlined), handled as follows:
- **16 / fail closed.** Every unreadable, missing or odd input refuses: a missing reader module, a raised exception, a bad stamp, wrong keys, a symlink, bad permissions, a size over 64 KiB, deep nesting, a missing gate script in `cursorjob`.
- **25.** No `npm install`. vitest used a symlink to the live `node_modules` (git-ignored).
- **68.** No new idempotency or lock path. The S1 runner keeps its approval lock; the reader is read-only.
- **WT-14 / 29.** Audit table above. Every reader and writer is listed and was re-grepped across the host scripts.
- **27.** Ruling table above. Nothing is left "open": A–C are listed here with reasons.
- **28.** One shared table (`fixtures/overage_approval_cases.json`) feeds the reader, `ccprofile`, `ccguard` and the S1 collector. Collector differences are pinned per row, and only in the safe direction.
- **31.** The 5 h conflict was not resolved by assumption (A).
- **33.** Temp dirs come from `mktemp -d` / `tempfile.mkdtemp` and are left in place. No `rm -rf`.
- **37.** `cursorjob` refuses before the slot lock, log, notify or wrap file. The test snapshots the temp HOME before and after.
- **51.** Cursor unknown and Codex were PARTIAL at `cf50a33`; fix r1 enforces both (see the fix-round file).
- **66.** No compose or service changes. 30, 32–36, 38–40 and 47 are about records and locks that this slice does not touch.

## Proof

`cmp docs/plans/wp-s2.progress.md ~/claude-jobs/wp-s2.progress.md` prints nothing (run after this file was committed).
