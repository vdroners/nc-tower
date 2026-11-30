# wb-nowdoing progress
STARTED 2026-11-30T09:24:00-08:00  CAP 80
- [x] WBND-1 — done — e72a373 — turns≈3
- [x] WBND-2 — done — f6f18fd — turns≈1
## Found, not fixed
STATUS: DONE

## Report

### WBND-1 — new module + tests (commit e72a373)
`tools/workboard/nowdoing.py` (new) — PURE module, Python 3 stdlib only, no file access:
- `from_claude_tool(tool_name, tool_input, worktree)`: Read/View → `Reading <rel>`,
  Edit/Write/Create/MultiEdit → `Editing <rel>`, Grep/Glob → `Searching code`,
  Bash/Shell → `Running <allowlisted first word>` else `Running a command`,
  any other tool → `Running <tool_name>`. Missing path → `Reading code`/`Editing code`;
  missing tool name → None.
- `<rel>` = path relative to worktree when inside it, else basename only (string/path
  math only, no filesystem access; empty rel, `..` escape and absolute results fall
  back to basename).
- `from_grok(title, path=None, command=None, worktree=None)`: `search_replace` →
  `Editing <path>`, `grep` → `Searching code`, `run_terminal_command`/`bash` →
  allowlisted first word else `Running a command`, other titles → `Running <title>`,
  None title → None.
- `from_grok_marker(line)`: `===== grokjob run 2 =====` → `Run 2 started`; a grokjob
  marker matching `max[\s_-]?turns` → `Max turns reached`; any other line → None.
- `from_openclaw(line)`: `RATE-LIMITED attempt N ... waited X of Y s` →
  `Waiting on rate limit (X/Y s)`; `provider_timeout` / `timed out waiting for model`
  → `Provider timeout`; a `requeue` mention → `Requeued`; a `unittest`/`vitest`/`pytest`
  mention → `Running tests`; else None.
- `now_doing(candidates, checklist_label=None)`: first candidate the scrubber accepts,
  else the checklist label, else `Working (no detail)`; always through
  `scrub.scrub_line` and capped at 140 chars.

`tools/workboard/tests/test_nowdoing.py` (new), 27 tests, header copied from
`test_donelog.py`: inside/outside-worktree paths, Read/Edit/Write/Grep/Glob, unknown
tool, allowlisted vs non-allowlisted shell (`git status`, `python3 -m unittest` vs
`rm -rf /tmp/x`, `curl https://x`), grok titles, both grok markers, every OpenClaw
marker and an unknown line, planted fake key masked by the scrubber, 140-char cap,
and the fallback order (candidate → checklist label → no detail).

### WBND-2 — progress file (this commit)
Progress file committed in the repo at `docs/plans/wb-nowdoing.progress.md`.

### Tests
```
python3 -m unittest tools/workboard/tests/test_nowdoing.py       27 tests, OK
python3 -m unittest tools/workboard/tests/test_scrub.py \
  tools/workboard/tests/test_donelog.py tools/workboard/tests/test_percent.py   60 tests, OK
```
All 87 tests pass, 0 failures. Baseline suites (scrub, donelog, percent) were green
before this job and stayed green; no new failing names.

### Deviations
- `from_claude_tool` treats some extra tool names as aliases (View→Reading,
  Create/MultiEdit→Editing, Shell/run_terminal_command→Bash rules) so near-miss
  stream-json names still land in the right template rather than `Running <tool>`.
- The worktree never contains a real secret; the test plants only a synthetic
  `sk-...` fixture that the scrubber must mask.

### Found, not fixed
(none)

STATUS: DONE