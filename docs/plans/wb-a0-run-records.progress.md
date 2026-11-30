# wb-a0-run-records progress
Branch: feat/wb-a0-run-records · Base: main 94f6746
- [x] A0-1 Baseline copies efaa7c1
- [x] A0-2 runrecord.py 65c5e72
- [ ] A0-3 grokjob/ccjob/cursorjob
- [ ] A0-4 clawjob (reasons, bad_tool_call, --fail-fast, token totals)
- [ ] A0-5 launch-fu.sh FU_FAIL_FAST
- [ ] A0-6 chain-w3.sh gate records
- [ ] A0-7 Tests (fail-first counts pasted)
- [ ] A0-8 install.sh (dry-run default, tested on temp HOME only)
## Report
A0-1: verbatim copies in tools/workboard/launcher/ plus SOURCES.md (sha256 at 2026-11-29 19:42:31 PT). cmp matched the live files. gitleaks: no leaks. Commit efaa7c1.
A0-2: tools/workboard/launcher/runrecord.py (547 lines; the ~350 sketch is over because the scrubber, reason enum, and both progress parsers live in one file). Tests: `python3 -m unittest discover -s tools/workboard/launcher/tests` → 14 tests OK. gitleaks: no leaks. Commit 65c5e72.
