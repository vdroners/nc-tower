# nc-tower-tfs-13 progress: pipeline snapshot (TFS-13)

## What changed
- `tools/workboard/dispatch_snapshot.py` (new): `build_dispatch(jobs_dir, clock)` returns `board.dispatch` (`read_at`, `queue_mtime`, `inputs`, `count`, `slices`), or `None` when queue.json is unreadable. It reads queue.json, chains.json, tick-state.json and held.json and writes nothing.
- `tools/workboard/collect.py`: `_attach_dispatch` runs after `sanitize_workboard`, so the block is attached to the board and dropped when `None`. The sidecar allowlist is TFS-15, so it does not reach the browser yet.
- `tools/workboard/tests/test_dispatch_snapshot.py` (new): 13 tests.

## Column rule (written in the module docstring and named in the test)
First match wins: landed, held, merging, fix, review, building, queued. Slices whose rows are all finished, cancelled or superseded are left out unless the column is landed, held or merging (fix round 1).

## Done-when checks
- Seven columns by the written rule: `test_column_rule_first_match_wins_over_seven_columns`, `test_landed_beats_held_and_merging`.
- Land state is copied, not decided: `test_land_state_copied_not_decided`. The output has `state`, `allow_sensitive_land`, `allow_sensitive_land_by`, `requires` and `push_policy` only. The collector grants nothing.
- Prompts and extra keys are absent: `test_extra_keys_and_prompt_not_in_output`. Output is built from a fixed field list.
- `read_at` comes from the clock at the read (`test_no_eta_and_read_at_from_the_read`). There is no ETA key.
- Missing queue file leaves the block off: `test_missing_queue_file_leaves_block_off`. `inputs` says which of chains, tick-state and held were readable.
- Read-only: `test_read_only_files_unchanged`.

## Tests
`python3 -m unittest tools/workboard/tests/test_dispatch_snapshot.py`: Ran 13 tests, OK.
`test_collect.py`: 49 tests, 1 error (`TuHookTest.test_hooks_read_routes_grades_holds_reasons_and_cost`, KeyError 'claude'). It fails the same way on a clean archive of base a65224c, so it is not from this slice.
Read-only run against the live ~/claude-jobs: 222 slices (review 70, held 61, landed 56, queued 28, fix 6, merging 1).

## Notes and limits
- No `max_round` and no policy read: the ladder limit is policy.yaml, which is not in this slice's inputs.
- `waiting` kinds produced: dep, not_before, hold_manual, hold_text, hold_tag, grant, requirements, usage_gate, ladder_stop, failed, none. The `lane_hold`, `slot` and `conflict` kinds are not produced yet.
- held.json entries are keyed on `job` (as written by `dsp/engine.py` `held_summary`); `slice`/`name`/`id` are still accepted. Reason comes from `reason`/`text`.
- Size: 3 source files, about 270 lines excluding tests.
