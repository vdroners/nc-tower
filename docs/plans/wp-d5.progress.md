# wp-d5 progress: Sidecar slices and PHP whitelist

Branch `feat/wp-d5` from main `46217ae`. Builder cc (sonnet). Not pushed.
Commit: `3e0f2e3` (slice); this progress update in a follow-up commit.

## Checklist
- [x] Sanitizers for every D1-D4 block, incl. r3 `freetier.testing[]` (with `distance`), `freetier.summary`, `freetier.ladder` (rungs, jobs, handoffs). Also `freetier.tiers/cascade/timeouts/resets/queue`, top-level `accounts[]`, `pipeline`, `triage`, `pushdeploy`, item `superseded/ended_at/builder_family/reviewer_family/ladder_step`. `sidecar/workboard.py` (spec-driven allowlist; unknown keys dropped, bad enum dropped).
- [x] Bad `state` (testing, account, overage) and bad handoff `action` are dropped, not passed through.
- [x] `?view=` slicing: summary, pipeline (stage/limit/cursor), freeroute, queue, ship, digest, accounts. Unknown view or bad param = 400.
- [x] `view=summary` carries `freetier.summary` only (no `lanes`, no `ladder`, no full items). `view=freeroute` carries tiers, testing, ladder, cascade, timeouts, resets, catalog, OR quota.
- [x] ETag (weak, from generated_at + view + params + stale flag) and `If-None-Match` -> 304 in `sidecar/app.py`.
- [x] PHP whitelist `TowerController::workboardQuery`, `If-None-Match` pass-through, `ETag` returned, 304 handled. `appinfo/routes.php` unchanged (same route).
- [x] Unsliced `GET /tower/workboard` still the schema-1 document.
- [x] Payload test: summary < 60 KB on a 346-item fixture (also asserted < 40 KB).

## Tests
- `sidecar/test_workboard.py` (+16 D5 tests), new `sidecar/test_workboard_views_http.py` (4, real handler: 400, 200+ETag, 304, 401).
- `cd sidecar && python3 -m unittest discover -p "test_*.py"`: **Ran 183 tests, OK**.
- `tests/unit/WorkboardQueryWhitelistTest.php` written (whitelist rows, source checks for If-None-Match/ETag/304, trap 70). **Not run: no `php` on this host.** Gate must run `php tests/unit/WorkboardQueryWhitelistTest.php`.
- `fasttest` refused the worktree ("not an nc-gcs checkout"); `fasttest --full` therefore not run. No vitest: worktree has no node_modules and no JS changed.

## Known traps
WT-1 field+sanitizer+test together (spec tables in workboard.py, tests per block). WT-10 realistic ids tested through mask_secrets. WT-11 summary size test. WT-12 one fixture `_d5_board()` shared by the unit and HTTP tests (mount-test fixture is WP-U0's). 70 no optional ctor param; whitelist is a static helper. 74 no state-changing route touched; command POST gate and CSRF untouched. 28 whitelist is one list in PHP and one in Python, both tested with the same view names (no shared JSON fixture; noted below). 15/16 absent blocks are omitted, never zero.

## Found, not fixed / needs Alfred
- D1-D4 collector slices are not on this branch, so block field names follow the plan table (section 4.1) literally. Where the plan was loose I guessed: `tiers[].jobs` (int or short flag list), `resets[]` accepts `provider`/`model`/`key`/`provider_model`, `pipeline` shape (`counts.by_status/by_builder`, `chains`, `verdicts`), `triage.flags/digest`, `pushdeploy.repos/flags/log_tail/last_backup`, summary stage sets (running/waiting/problem stage names). Reconcile once D1-D4 merge (stacked merge test, trap 32); an unlisted field is silently dropped (WT-1).
- Trap 28: the view whitelist exists in PHP and Python without a shared JSON fixture; the lists are small and each side is tested.
- PHP test unrun (no php binary).
