# wb-b-read-endpoints progress
Branch: feat/wb-b-read-endpoints · Base: main 94f6746
- [x] B-1 sidecar/workboard.py 82a942e
- [x] B-2 GET /ops/workboard e0f86a7
- [x] B-3 PHP route + G40 gate 0c34186
- [x] B-4 tests d6f10ed

## Report
- Changed files:
  - `sidecar/workboard.py`: Implemented `load_workboard` and `sanitize_workboard` with allowlists, type filtering, secret masking (while preserving commit hashes like `2e28ceb6a`), string length capping, and stale age calculation.
  - `sidecar/app.py`: Added `GET /ops/workboard` route handler using `load_workboard`.
  - `lib/Controller/TowerController.php`: Added `workboard()` method (`#[NoCSRFRequired]`).
  - `appinfo/routes.php`: Added `tower#workboard` GET route.
  - `tools/tower-api-gates.php`: Added `G40` gate for `tower#workboard`.
  - `sidecar/test_workboard.py`: Added comprehensive unit tests covering missing files, invalid JSON, schema mismatches, oversized files, sanitization/allowlists/masking, and staleness detection.
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 34 tests, OK (0 failures, 0 errors).
  - PHP linter (`php`): Not installed in sandbox container environment (skipped).

## Fix round 1
- [x] BF1-1 2010baf — typed sanitizer with explicit allowlists (str/int/num/num01/bool/nullable/str_list/str_map), path jail (`is_relative_to`), time parsing (Z/z → +00:00, naive→UTC, future>300s→stale/age_s=0, small negatives→0)
- [x] BF1-2 2010baf — secret masks: sk-, xai-, gh[po]_, AIza, nvapi-, Bearer, URL userinfo (preserves scheme), opaque runs (base64 40+ with +/ or digit+upper, base64url 32+ with upper+digit, base64-ish 32+ alnum+=)
- [x] BF1-3 2010baf — behavioural tests: symlink outside→invalid, symlink inside→ok, schema true/1.0/"1"→invalid, wrong-type drops (checklist/attempt unknown keys, dict/list on title/usage/id/today_usd/runs/age_s/options, slots.used:bool, five_hour:int/str, claude.resets int/object/secret-key), all mask patterns, all must-survive strings, 400→300 char cap, naive UTC 10m→stale, lowercase z 10m→stale, future 10m→stale/age_s=0
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 56 tests, OK (0 failures, 0 errors). (Added 22 new tests in `TestWorkboardBF1Fixes`.)

## Fix round 2
- [x] BF2-1 d036dda — sidecar compose and Dockerfile ship workboard.py
- [x] BF2-2 c08ec1e — G40 gates for workboard.py presence and compose/Dockerfile
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 56 tests, OK (0 failures, 0 errors).
  - Import check: `cd sidecar && python3 -c 'import workboard; print(workboard.load_workboard)'` — OK

## Fix round 3
- [x] BF3-1 bd5c2f2 — opaque-run masks decided on the matched run only
- [x] BF3-2 bd5c2f2 — nullable fields keep JSON null; reads use the resolved path
- [x] BF3-3 bd5c2f2 — tests + progress cleanup
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 71 tests, OK (0 failures, 0 errors). (Added 15 new tests in `TestWorkboardBF3Fixes`.)

## Fix round 4
- [x] BF4-1 ca3a43e — opaque-run tails: single span pass with merge+grow; Data =A*32/B*20 -> [MASKED]; Ab1C*27-D*20/E*20 -> [MASKED]; revc1-.../abcdefghij... -> no tail left
- [x] BF4-2 ca3a43e — path over-mask: pattern (b) skips runs with 2+ '/' and no '+' and no '='; Editing src/components/PreflightChecklistPanel/Item2.vue unchanged; apps/nc_gcs/src/components/PreflightChecklist.vue unchanged; 40+ one '/' upper+digit still masked
- [x] BF4-3 ca3a43e — progress file updated with this section
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 83 tests, OK (0 failures, 0 errors). (Added 12 new tests in `TestWorkboardBF4Fixes`.)

## Fix round 5
- [x] BF5-1 6393cd9 — key-prefix tails in mask_secrets: collect simple patterns as spans, merge with opaque spans allowing gaps of [+/=_-], grow over adjacent alnum chars
- [x] BF5-2 32b305c — regression tests for fix-round-4 (11 tests: BF4-1 tails, BF4-2 over-mask, BF4-3 slug/path/commit)
- [x] BF5-3 — progress file updated with this section
- Test command & results:
  - Command: `python3 -m unittest sidecar/test_workboard.py sidecar/test_parity.py sidecar/test_inventory.py`
  - Result: Ran 100 tests, OK (0 failures, 0 errors). (Added 6 BF5-1 tests + 11 BF4 regression tests.)

## Found, not fixed
- None