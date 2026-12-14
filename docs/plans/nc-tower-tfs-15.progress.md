# nc-tower-tfs-15 progress: dispatch allowlist (paid-only)

Branch `feat/nc-tower-tfs-15-free`. Worktree `/media/4TB/nc-tower-wt/nc-tower-tfs-15-free`. Not pushed.

The first commit on this branch (`81c52f2`) only added this file and marked the slice done at `8dcd512`. That SHA is the main merge, and neither `sidecar/workboard.py` nor `TowerController.php` changed in it. This note replaces that claim.

Main at build time is `8dcd512` (the brief's base `a65224c` has moved). TFS-13 and TFS-14 are already on that main: `tools/workboard/collect.py` attaches `board.dispatch`. This slice is the allowlist that lets the block through.

## What changed

- `2d3ccd558d6eac43a78eae91e306f4eccf44a915` — `sidecar/workboard.py`, `sidecar/test_workboard.py`.
  `_sanitize_dispatch` is called from `sanitize_workboard`. It keeps `read_at`, `read`, `schema`, `queue_mtime`, `count`, `truncated`, `inputs`, `slices` (cap 300), `needs_sarge`, `landed` (cap 50) and `alerts`. Slice fields kept: id, column (the seven names), step (name, round, label), round, waiting kind/text, priority, repo, branch, chain, land state, queue position, `free_rescue` (id, `at` or `time`, why), self-review. String fields go through `_sanitize_str` / `mask_secrets`, then a length cap (a landed note is 120). A null list stays null. An empty list stays empty. `sidecar/workboard_command.py` was not edited.
- `9b0b3ac2346e5e923d51a2e7ff8f0dd853db10ab` — `lib/Controller/TowerController.php`, `tests/unit/WorkboardQueryWhitelistTest.php`.
  `TowerController::whitelistDispatch` names the same fields and applies the same four rules. `workboard()` does not call it: the unsliced GET forwards the sidecar body, and rewriting that response would re-encode it under an ETag the sidecar already set. No new route. PHP does not read `queue.json`.

Product diff is 460 lines in two files, plus tests. No version bump, no Dockerfile, no `.env`, no `info.xml`, no S3/S4 UI.

## Tests

`python3 -m pytest -q sidecar/test_workboard.py`

```
138 passed in 3.07s
```

That includes `TestDispatchAllowlist` (11 tests). Before this branch the same file was 127 passed. An unknown key is dropped, including nested `prompt`. A 5000-character landed note comes back as its first 120 characters and the tail marker is gone. `see sk-FAKEFAKEFAKE1234 now` becomes `see [MASKED] now`. The known slice fields survive, including `self_review` false and `free_rescue.at`. Null `slices` / `landed` / `items` stay null. An empty landed list stays empty with count 0. Sixty landed rows come back as 50 with `truncated` true. `load_workboard` (the unsliced GET) returns the block and does not return the unknown key or the raw key-shaped value. A missing `dispatch` key is not invented.

`docker run --rm --network none -v <worktree>:/src:ro -w /src php:8.2-cli php tests/unit/WorkboardQueryWhitelistTest.php`

```
42 passed, 0 failed
```

Was 33. The new checks cover the same four rules, the landed cap, null lists, an unknown `dispatch` query key refused, no `queue.json` read in the controller, and no `dispatch` route in `appinfo/routes.php`.

`php -l lib/Controller/TowerController.php`: `No syntax errors detected`.

## Done when

- The browser cannot receive a key the allowlist does not name. The unsliced GET is `load_workboard_view` with no view (`sidecar/app.py` `/ops/workboard`), which returns `sanitize_workboard`. The allowlist test walks every remaining key.
- PHP does not read the queue file. `whitelistDispatch` only sees the array it is given. The controller source has no `queue.json`.
- No new route. `appinfo/routes.php` has no `dispatch` string. `GET /tower/workboard` with no query still forwards `/ops/workboard`, and that document now includes the block.
- The slice grants nothing and lands nothing. Land state is copied through the allowlist as text and a boolean.
