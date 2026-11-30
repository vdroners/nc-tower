# wb-a0-run-records progress
Branch: feat/wb-a0-run-records · Base: main 94f6746
- [x] A0-1 Baseline copies efaa7c1
- [x] A0-2 runrecord.py 65c5e72
- [x] A0-3 grokjob/ccjob/cursorjob e86c867
- [x] A0-4 clawjob (reasons, bad_tool_call, --fail-fast, token totals) 8258d79
- [x] A0-5 launch-fu.sh FU_FAIL_FAST db749cb
- [x] A0-6 chain-w3.sh gate records cf98080
- [x] A0-7 Tests (fail-first counts pasted) f052912
- [x] A0-8 install.sh (dry-run default, tested on temp HOME only) 3b4f5ad
## Report
A0-1: verbatim copies in tools/workboard/launcher/ plus SOURCES.md (sha256 at 2026-11-29 19:42:31 PT). cmp matched the live files. gitleaks: no leaks. Commit efaa7c1.
A0-2: tools/workboard/launcher/runrecord.py (547 lines; the ~350 sketch is over because the scrubber, reason enum, and both progress parsers live in one file). Tests: `python3 -m unittest discover -s tools/workboard/launcher/tests` → 14 tests OK. gitleaks: no leaks. Commit 65c5e72.
A0-3: grokjob, ccjob, cursorjob call tools/workboard/launcher/runrecord_hook.sh. `bash tools/workboard/launcher/tests/test_launcher_records.sh` → pass=23 fail=0. unittest still 14 OK. gitleaks: no leaks. Commit e86c867.
A0-4: repo clawjob run records, reason labels, bad_tool_call, --fail-fast. `python3 -m unittest discover -s tools/workboard/launcher/tests` → 29 tests OK (14 runrecord + 15 clawjob). gitleaks: no leaks. Commit 8258d79.
A0-5: FU_FAIL_FAST=1 passes --fail-fast, drops --requeue-ok, and the loop runs once. `bash tools/workboard/launcher/tests/test-launch-fu-rc.sh` → ALL TESTS PASSED (4 default, 3 fail-fast, queue-continues). gitleaks: no leaks. Commit db749cb.
A0-6: chain-w3.sh writes a kind=gate record per review and a kind=merge_test record. Missing VERDICT ends status=failed reason harness/launcher note "gate ran, no record". `bash tools/workboard/launcher/tests/test_chain_w3_records.sh` → ALL TESTS PASSED (pass case 2 records, none case exit 3 and 2 failed gates). `python3 -m unittest discover -s tools/workboard/launcher/tests` → 30 tests OK. gitleaks: no leaks. Commit cf98080.
A0-7 fail-first against efaa7c1 (`bash tools/workboard/launcher/tests/failfirst_baseline.sh`): baseline done.log stayed `status=ok` for a claimed-done line with no hash; no run record. Baseline clawjob `--fail-fast` exited 2 for rate limit, timeout, and bad tool call. RED done.log incomplete_unverified; RED run record incomplete_unverified; RED fail-fast rate_limit; RED fail-fast timeout; RED fail-fast bad_tool_call. RED=5 PASS=0.
A0-7 green: `bash tools/workboard/launcher/tests/run.sh` → ALL FIXTURES PASSED. Inside it: unittest discover 30 OK; grokjob `pass=23 fail=0`; ccjob and cursorjob fixtures passed; launch-fu ALL TESTS PASSED (including FU_FAIL_FAST); chain-w3 ALL TESTS PASSED (with and without VERDICT). Live launcher hashes unchanged. Commit f052912.
A0-8: `tools/workboard/launcher/install.sh` defaults to --dry-run. --apply refuses on a live slot pid, a held `claw-jobs/.lock`, a running fu-queue/launch-fu, or a live sha256 that differs from SOURCES.md, and the message is `live file drifted since baseline: <file>`. A refusal changes nothing. Apply backs up to `*.bak-<YYYYMMDD>-a0`, copies the repo launchers, installs runrecord.py and runrecord_hook.sh, and creates `~/claude-jobs/runs`. --rollback restores the backups. `bash tools/workboard/launcher/tests/test_install.sh` → install.sh temp-home tests passed. The real home was not a target. `make -n workboard-launcher-dry-run` prints the recipe and was not executed. Commit 3b4f5ad.
Final re-run on this tree: `python3 -m unittest discover -s tools/workboard/launcher/tests` → 30 OK. `bash tools/workboard/launcher/tests/run.sh` → ALL FIXTURES PASSED (fail-first RED=5 PASS=0, grokjob pass=23 fail=0, cc+cursor, launch-fu, chain-w3).
Gate fix (Alfred, after Composer c1 FIX NEEDED): a pinned OpenRouter :free floor abort now begin_run/end_run with status=throttled reason provider/quota, writes the claw-jobs json + notify + done.log, and does not start the agent. CLAW_QUOTA_JSON is a test-only override. Fail-first: test_quota_abort_writes_run_record was RED (0 run files). After the fix: that test ok. Re-run at this tree: unittest discover 31 OK in 54.050s; `bash tools/workboard/launcher/tests/run.sh` ALL FIXTURES PASSED (fail-first RED=5 PASS=0, unittest 31 OK in 54.011s, grokjob pass=23 fail=0, cc+cursor, launch-fu, chain-w3); `bash tools/workboard/launcher/tests/test_install.sh` passed on a temp home. Live launchers not installed.
## Found, not fixed
runrecord.py is 551 lines; the ~350 sketch is over because the scrubber, both progress parsers, and the reason note live in one file.
chain-w3.sh:192 launch_cursor still shells out to ~/claude-jobs/queue/cursorpool.py (baseline; the cs fixture does not reach it).
