# nc-tower-tfs-4 progress: bench, order and catalog collector

Plan: tower-free-setup-r1.md (r2 branch), slice TFS-4. Mark: FREE-ELIGIBLE (read-only display).
Branch feat/nc-tower-tfs-4. TFS-1 (`free_health`) was already merged into main (8c69f98).

## What changed

- `tools/workboard/free_reports.py` (new, 127 lines). Pure builders, no file I/O:
  - `build_builder_order(lanes_json)`: `builder_order` filtered to lanes with `enabled is True`, bench order kept, duplicates removed. None when lanes.json has no list.
  - `build_bench(data, name)`: newest `reports/bench-YYYYMMDD.json` → `{file, date, stamp, lanes:[{lane, passes, runs, wall_s, cap}], retire_candidates?}`. `cap` comes from `brief_caps`, and is null when the bench set none. Result tails and per-task rows are not copied. Returns None when there is no file or it does not parse.
  - `build_catalog(data, name)`: newest `reports/new-free-model-candidates-YYYYMMDD.json` → `{file, date, generated_at, count, truncated, candidates:[{provider, model}] ≤ 30}`.
  - `newest_report`: picks only names that fully match the dated pattern (`bench-latest.json` and `.md` files are ignored).
- `tools/workboard/collect.py` (+32): `_attach_free_reports` runs after `_attach_free_health` builds the block and adds `builder_order`, `bench` and `catalog` to it. If quota-health.json is missing, the block stays off as TFS-1 set it, and these keys are not attached on their own. Errors go through `_omit_on_error`. Reads use `_load_ft_json`, which has the size cap and secret-path guard.
- `sidecar/workboard.py` (+34): allowlist additions in `_sanitize_free_health` only (`_sanitize_free_reports`). A null `bench` or `catalog` stays null. Unknown keys are dropped, and candidates are capped at 30 again. No verbs, routes or command handling; `workboard_command.py` is untouched.

## Tests

```
$ python3 -m unittest tools/workboard/tests/test_free_reports.py
Ran 7 tests in 0.014s
OK
$ python3 -m pytest -q tools/workboard/tests
851 passed in 19.50s
$ python3 -m pytest -q sidecar
315 passed in 9.97s
```

(Running `pytest tools/workboard/tests sidecar` in one command gives collection errors because test module names clash across the two dirs. Each dir passes when run on its own, and main behaves the same way.)

A dry read against the live files on 2026-12-13 (in-memory, no write) gave 24 enabled lanes in order, bench 2026-12-13 with 15 lanes, and a catalog of 26 candidates (26 shown).

## Done-when checks

- A missing bench file does not create a zeroed report. `test_no_bench_file_is_null_not_zeros`: `bench` is `None` before and after the sanitizer, and an unparsable bench file is also `None`.
- Retire candidates are copied as a list and not acted on. `test_retire_candidates_copied_not_acted_on`: the list is copied, the lane stays in `builder_order`, and no file under the fake home changes (mtime snapshot).
- The catalog text cannot enable a lane, and there is no write. `test_catalog_caps_at_30_and_cannot_enable_lane`: a catalog id equal to a disabled lane does not appear in `builder_order`. The list is capped at 30 with `count` 41 and `truncated` true, and no file changes. The module has no write calls.
- A candidate with an extra key is dropped by the sanitizer. In `test_sanitizer_drops_extra_keys` the extra key is dropped and the row keeps only provider and model.
