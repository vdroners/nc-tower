# nc-tower-tfs-1 progress: free health block (TFS-1)

Branch feat/nc-tower-tfs-1, base main a65224c. Read-only display. Not pushed.

## What changed
- `tools/workboard/free_health.py` (new): `build_free_health(data)` copies quota-health.json
  (generated, generated_epoch, day, the two switch booleans, auto_split, retire_candidates,
  claude_stamps, lane rows). Returns None for a non-object. Switches are copied only when real
  booleans. Strings capped at 140. No prompt text is copied.
- `tools/workboard/collect.py`: `_attach_free_health` (one attach, after the TU hooks). Reads
  `~/claw/freetier/reports/quota-health.json` through `_load_ft_json` (secret-path guard, size cap).
  Missing, unreadable or non-object file leaves the key off.
- `sidecar/workboard.py`: field allowlist only (`_sanitize_free_health`, one call in the sanitizer).
  No verbs, routes or command handling; `workboard_command.py` untouched.
- `tools/workboard/tests/test_free_health.py` (new, 5 tests, fake lane name).

## Tests
- `python3 -m unittest tools/workboard/tests/test_free_health.py`: 5 tests OK.
- sidecar workboard tests (test_workboard, s1, s1_fix, views_http): 172 OK.
- Full `tools/workboard/tests` discover: 828 run, 1 error:
  `test_collect.TuHookTest.test_hooks_read_routes_grades_holds_reasons_and_cost`
  (`KeyError: 'claude'` on cli_cost). It fails the same way on base a65224c without my changes,
  so it is pre-existing and not caused by this slice.
- Real file check: switches equal the report, 87 lane rows, generated_epoch copied through.

## Done-when
- Key present only after a real object parse: yes (missing, non-object, bad JSON tested).
- Switch booleans match the report, not invented: yes (non-bool values drop out).
- Generated time and epoch copied through: yes.
- No prompt text or secret copied: yes (unknown lane keys such as `prompt` dropped, tested).
