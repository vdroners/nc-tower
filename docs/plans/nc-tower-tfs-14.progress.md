# nc-tower-tfs-14 progress: Needs-you, landed and alerts collector

Plan: tower-free-setup-r1.md (r2), section 7 slice TFS-14. Branch feat/nc-tower-tfs-14. Mark: FREE-ELIGIBLE (read-only).
Dependency TFS-13 (`dispatch_snapshot.py`, `_attach_dispatch`) is on main (merge 9e434a9), so the work went ahead.

## What changed

- `tools/workboard/dispatch_history.py` (new, 201 lines). It builds three separate list objects from data the TFS-13 snapshot already reads (queue.json rows, tick-state.json and held.json):
  - `needs_sarge`: `grant` (tick-state `land_seen` = `awaiting_sarge_grant`), `parked` (obs parked, plus parked_reason/park_note), `ladder_stop` (obs ladder_failed), `hold` (a live hold whose text names Sarge). Sources are queue, tick-state and held.json. Capped at 100.
  - `landed`: one entry per slice from the row's landed / landed_commit / status merged / merged_external fields. Fields are outcome, branch, repo, short commit (only when it looks like a hex SHA), ts and a note capped at 120. Newest first, capped at 50 (`LANDED_CAP`). Source is queue only.
  - `alerts`: `failed` (newest row failed, no successor; reason capped at 160) and `ladder_stop`. Sources are queue and tick-state.
  - Each list has the shape `{"read": true, "items": [...], "count": n, "truncated": bool}`. If any source file for that list is missing or unreadable, the list is `{"read": false, "items": null}`, which means "no reading". It has no count and no zero. An empty list with `read: true` means "none".
  - All text goes through `scrub.scrub_line` with a cap. Fields are picked by name, so `prompt` and other row keys are never copied.
- `tools/workboard/collect.py` (+6/-1): `_attach_dispatch` merges the three lists into `board.dispatch` when the TFS-13 block exists. If the history build throws, all three lists become "no reading". When queue.json is unreadable the block is still absent (TFS-13 rule unchanged).
- `tools/workboard/tests/test_dispatch_history.py` (new, 12 tests).

The allowlist that lets these keys reach the browser is TFS-15 (paid-only). It is not part of this slice.

## Tests

```
$ python3 -m pytest -q tools/workboard/tests/test_dispatch_history.py tools/workboard/tests/test_dispatch_snapshot.py
28 passed
$ python3 -m pytest -q tools/workboard/tests        # from the repo root
856 passed in 20.15s
```
(`test_progress.py::test_progress_file_branch` uses a path relative to the repo root, so it fails only when pytest runs from `tools/workboard`. This is not related to this slice.)

Read-only sanity run against the live `~/claude-jobs` (counts only, nothing written): needs_sarge read=true 15 (hold, ladder_stop, parked), landed read=true 72 (truncated to 50), alerts read=true 7 (failed, ladder_stop).

## Done-when checks

- Needs-you, landed and alerts are separate lists: yes, three keys, each with its own `read` (`test_lists_are_separate`).
- "none" and "no reading" are different flags: `read: true, items: []` versus `read: false, items: null` (`test_none_is_read_true_with_empty_list`, `test_missing_history_file_sets_read_false_and_no_zeros`, `test_missing_tick_state_...`, `test_missing_held_file_...`).
- A row in awaiting_sarge_grant appears in needs_sarge: `test_awaiting_sarge_grant_appears_in_needs_sarge`.
- Alert text is capped and contains no prompt: `test_alert_text_is_capped_and_has_no_prompt`.
- No notification is sent and info.xml is not edited: the module has no notify, subprocess or write calls and does not reference info.xml. `test_read_only_no_writes` checks that every source file is byte-identical after the build.
- Size: 1 new module (201 lines) plus 6 lines in collect.py, under the cap.
