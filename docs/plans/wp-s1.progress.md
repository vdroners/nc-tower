# wp-s1 progress: (SAFETY) Host approvals

Plan: `docs/plans/work-page-redesign.md` r3 (local main `46217ae`), section 6 and slice WP-S1. Branch `feat/wp-s1`. Push allowed: NO. Not pushed, not deployed, nothing restarted.

Session note: the first session crashed at turn 46 with about 850 lines uncommitted. This session reviewed that work, fixed it (`validate_request` never returned its record), finished it and committed it.

> **Fix round 1 (2026-12-04):** gate `rev-wp-s1` FIX NEEDED and Alfred's line review were addressed in `docs/plans/wp-s1-fix-r1.progress.md` (items R1 to R10; F8 rejected by Alfred). Several "Found, not fixed" entries below (wake notice, PHP refusals in the audit, run-now head) are resolved there.
>
> **Fix round 2 (2026-12-04):** the `rev-wp-s1` re-review (F1 to F10) and Alfred's line review r2 were addressed in `docs/plans/wp-s1-fix-r2.progress.md` (items S1 to S9; gate F5 rejected by Alfred and pinned by a test).

## Items

- [x] 1. Approval store under `~/claude-jobs/approvals/overage-<account>.json` with fields `{account, user, at, until, duration_s, reason}`. The write is atomic: temp file in the same dir (O_EXCL, O_NOFOLLOW, 0600), fsync, rename, then fsync of the dir. A symlink or non-file at the target is refused. A failed rename leaves no file and is reported `unknown`. (commit 579fab6)
- [x] 2. New verbs: `pushdeploy_pause` (C1), `pushdeploy_resume` (C3, typed), `pushdeploy_run_now` (C3, typed, `repo` gcs|tower, optional `mode` push-only|deploy-only), `pushdeploy_clear_flag` (C2), `approve_overage` (C3, typed), `revoke_overage` (C1). `VERBS` in `sidecar/workboard_command.py` is the only list; the runner imports it. (579fab6)
- [x] 3. Retired `fu_queue_pause`, `fu_queue_resume`, `reorder_queue` and the dormant `approve_deploy`: they get a 400 `retired_verb` at PHP and at the sidecar, and a refusal at the runner, which no longer has a handler for them. This follows Sarge's 9:36/9:39 AM PT 12/3 ruling "Retired FU queue: remove it and its controls entirely" and plan 6.1 for `approve_deploy` (WT-3). (579fab6)
- [x] 4. Hard-limit table in code (`HARD_LIMITS` in Python, `WORKBOARD_NEVER_VERBS` / `WORKBOARD_NEVER_ACCOUNTS` in PHP). It is checked before the allowlist. `p1` is refused in any spelling (`P1`, `claude-p1`, `profile_1`, `team`, ...) as an account, and also as a verb name. An import guard fails if a never-verb or retired verb ever enters `VERBS`. (579fab6)
- [x] 5. Preview: `GET /tower/workboard/preview` → sidecar `/ops/workboard/preview`. It is read-only and returns the facts, blockers, server phrase, `preview_at`, a sha256 `preview_hash` and `expires_at` (10 min). The confirm POST must carry the hash and `preview_at`. The sidecar recomputes the facts from the current board (409 `stale_preview`) and so does the runner (refused `stale_preview`). An expired or future-dated preview is refused as `preview_expired`. (579fab6)
- [x] 6. Typed confirm phrases come from the server: `resume pushdeploy`, `run gcs now [push-only|deploy-only]`, `overage p2 until 7:00 PM` (PT, with DST computed in code so the slim image needs no tzdata). (579fab6)
- [x] 7. Audit read endpoint: `GET /tower/workboard/audit?limit=1..500` → sidecar `/ops/workboard/audit`. It reads the newest entries first, from a bounded tail, and returns known keys only, passed through `mask_secrets`. The mirror file `<commands>/../audit.jsonl` holds ids, enums and machine reasons only. The runner writes `ok` / `refused` / `adjusted` / `unknown`; the sidecar writes `queued` and its own `refused` lines. Free text (reason, note, confirm text) stays in the host log `~/claude-jobs/workboard-audit.log`, masked, as before. (579fab6)
- [x] 8. Runner handlers use list-form subprocess only (`shell=False`; an existing test scans for `shell=True`). Run-now argv is fixed: `systemd-run --user --unit=pushdeploy-now-<repo>-<ts> --collect /usr/bin/python3 <pushdeploy.py> run --live --repo <repo> [--push-only|--deploy-only]`. Only the validated enums vary. Every pushdeploy check still runs inside that run. (579fab6)
- [x] 9. Run-now refuses with a visible reason when the armed probe says not safe (`not_safe`), when the armed probe gives no answer (`unknown`), and when a flight session is open (`flight_session_open`). It also refuses when the flight probe fails (`flight_probe_unknown` / `flight_probe_no_token` / `flight_probe_missing`). The flight probe is wired for production (trap 51): the runner asks the gateway `GET /api/flights/active` with the same URL and env file pushdeploy's own gate uses (`WORKBOARD_GATEWAY_URL` / `WORKBOARD_GATEWAY_ENV`). It is safe only on HTTP 200 with `flights: []`. The token goes into that one header and nowhere else. (579fab6)
- [x] 10. The kill switch refuses every verb before the board is read and before any probe. (579fab6)
- [x] 11. Replay: the same idempotency key inside the 10-minute window returns the original uuid even if the board has moved since. The lock is held across prune, lookup and insert (trap 68; existing concurrency test still green). (579fab6)
- [x] 12. PHP: `workboardCommandRefusal()` runs after the admin gate and the rate limit, and before anything is forwarded. The user id comes from the session. `args` is forwarded as a JSON object; without this, an empty PHP array would encode as `[]` and every no-arg verb would 400 at the sidecar. Refusals go to the Nextcloud log with a safe verb and reason. (579fab6)
- [x] 13. Shared fixture `tests/fixtures/workboard-hard-limits.json` (68 forged rows plus the tables) is read by PHP, the sidecar and the runner tests (trap 28). (579fab6)

## Tests

Fail-first: the new tests were run against `HEAD` before this commit (a `git archive` copy). Results: sidecar `test_workboard_s1` FAILED (failures=1, errors=26); runner `test_runner_s1` FAILED (errors=28); PHP `WorkboardHardLimitsTest.php` fatal on the missing constants.

After (this branch):
- `cd sidecar && python3 -m unittest discover -p "test_*.py"`: **Ran 249 tests, OK** (27 new in `test_workboard_s1.py`; `test_workboard_command.py` updated for the retired verbs).
- `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` (from the repo root): **Ran 646 tests, OK** (28 new in `test_runner_s1.py`; FU and `approve_deploy` tests removed from `test_runner.py`).
- PHP in a throwaway `php:8.2-cli` container (no php on the host): `WorkboardHardLimitsTest.php` **199 passed, 0 failed**; `WorkboardQueryWhitelistTest.php` 33 passed; `WorkboardCommandRateLimitTest.php` 22 passed. `php -l` clean.
- `fasttest /media/4TB/nc-tower-wt/wp-s1` and `fasttest --full`: **not run**. Both refuse this repo ("is not an nc-gcs checkout"), the same as WP-D5.
- `cmp.sh`: not found on this host. gitleaks: not on PATH. A grep of the staged diff for key patterns was clean (the fixtures only use `sk-FAKE...` / `tok-FAKE...`).
- vitest: not run. No JS changed, and the worktree has no `node_modules`.

Covered by test, all three layers unless noted: every never-verb; every retired verb; unknown verb; `account: p1` in five spellings; extra args; extra body field; over-long reason, note and confirm text; path characters in repo, flag, account and item; `until` more than 12 h, at 12 h + 1 min, in the past, equal to now, with an offset, or an impossible date; a non-string arg; args given as a list. Further cases tested at the sidecar and runner: stale preview (repo ahead changed, flag set, overage state changed); expired or future preview; preview missing; wrong phrase; replay; kill switch; armed `not_safe`; armed result missing or empty; open flight session; broken flight probe; gateway probe statuses; launch failure; an `until` that lapsed while the file waited; failed atomic replace → `unknown`; symlinked approval, ENABLED and flag files; audit lines for ok, refused, adjusted and unknown; free text never in argv and never in the audit mirror.

## Write-path audit (traps 29, WT-14)

| file:line | what it writes | human / automatic | client gate | server gates | test |
|---|---|---|---|---|---|
| `lib/Controller/TowerController.php:497` `workboardCommand` | forwards POST to sidecar | human (Work page) | none yet (S3/S4) | admin gate, CSRF (no `NoCSRFRequired`), rate limit, `workboardCommandRefusal` (`:732`), session user | `WorkboardHardLimitsTest.php` (forged rows, source order) |
| `TowerController.php:534` `workboardPreview` | nothing (GET) | human | — | admin gate, repeated-key check, verb and arg whitelist | `WorkboardHardLimitsTest.php` preview rows |
| `TowerController.php:560` `workboardAudit` | nothing (GET) | human | — | admin gate, `limit` 1..500 only | `WorkboardHardLimitsTest.php` audit rows |
| `sidecar/workboard_command.py:805` `submit_command` → `_atomic_write` (`:729`) | `pending/<uuid>.json` | automatic on POST | — | token, `validate_request` (`:307`: hard limits `:294`, args, text, until window, preview presence, phrase), `check_preview` (`:602`) against the live board, idempotency lock | `test_workboard_s1.py` Forged/Preview/Replay |
| `workboard_command.py:669` `_audit_refusal`, `:854` queued line → `append_audit` (`:638`) | `audit.jsonl` mirror | automatic | — | ids/enums only, `safe_reason` | `test_queued_line_has_ids_only`, forged-row mirror asserts |
| `tools/workboard/runner.py:812` `_do_pd_pause` | unlinks `~/.config/pushdeploy/ENABLED` | automatic (runner) | — | re-validate, kill switch (`:1294`), lstat must be a regular file | `test_pause_*` |
| `runner.py:829` `_do_pd_resume` | creates ENABLED (O_EXCL, O_NOFOLLOW) | automatic | — | re-validate, kill switch, preview hash, armed probe | `test_resume_*` |
| `runner.py:968` `_do_pd_run_now` | starts `systemd-run … pushdeploy.py run --live` | automatic | — | re-validate, kill switch, preview hash, armed probe, flight probe (`:871`), fixed argv (`:941`) | `test_run_now_*`, `test_gateway_probe_*` |
| `runner.py:976` `_do_pd_clear_flag` | renames `triage/<FLAG>.md` → `.cleared-<ts>-board` | automatic | — | re-validate, kill switch, preview hash (flag must be on the board), armed probe, source lstat before rename, target must not exist, flock | `test_clear_flag_*` |
| `runner.py:1068` `_do_approve_overage` → `write_approval` (`:1039`) | `approvals/overage-<acct>.json` | automatic | — | re-validate (with the runner clock), kill switch, preview hash, armed probe, `_overage_path` refuses p1 and non-allowlisted accounts, `check_until` again | `test_approve_*`, `test_adjusting_*`, `test_until_that_lapsed_*`, `test_failed_replace_*`, `test_approval_path_*`, `test_p1_overage_file_*` |
| `runner.py:1101` `_do_revoke_overage` | unlinks the approval file | automatic | — | re-validate, kill switch, `_overage_path` | `test_revoke_*` |
| `runner.py:1248` `_finish` | `done/<uuid>.json`, unlink `processing/` | automatic | — | always writes the honest outcome (`ok` / refused reason / `state: unknown`) | every runner test via `done()` |
| `runner.py:1161` `_audit` | host audit log + mirror | automatic | — | `mask_secrets`; the mirror gets safe tokens only | `test_audit_is_written_for_*` |

Re-grepped (`_atomic_write|_atomic_json|write_approval|append_audit|_append_line|unlink|os.rename|os.replace|O_CREAT`) across both files after the last edit. Writers from earlier slices (ack, grade, answer, stop, requeue, move) are unchanged and keep their own tests. The only other code touching `overage-*.json` is the D3 reader `tools/workboard/accounts.py:95`, which reads only (format checked compatible: `account`, `until`).

## Known traps

1, 2: the refusal runs before the first write on every path. PHP refuses before forwarding. The sidecar validates before taking the lock and checks the preview before writing. The runner checks validation, then the kill switch, then the board and preview, then the probes, then the handler. 6: clear-flag stale-checks the source (lstat, regular file) before the new name exists, and confirms afterwards that the source is gone and the target exists. 16: every missing input refuses with a visible word (`unknown`, `flight_probe_*`, `board_unavailable`, `pushdeploy_not_reported`, `account_not_reported`). 28: one fixture is read by all three layers' tests, and each layer's tables are asserted equal to it. 29: the write-path table is above. 46: audit lines are written for refusals and for `unknown` (a handler raised mid-write), and are tested through a runnable runner, not a skipped test. 51: the flight probe is wired for production (gateway), not stubbed. 68: the idempotency lock covers prune, lookup and insert, and replay is tested. 70: no optional constructor params added; the PHP checks are static helpers. 74: preview and audit are GET-only with the admin gate, and the POST keeps CSRF (source test). WT-1: no new collector fields; the preview reads blocks the D5 sanitizer already emits (`pushdeploy`, `triage.flags`, `accounts[].overage`). WT-3: only the FU and `approve_deploy` verbs are removed, citing the ruling above. WT-14: outcomes come from the runner's done file only, and the write-path table is above.

## Deviations (stricter than the plan; say if you want them loosened)

- `approve_overage` always needs the typed phrase. The plan allows one click to shorten an approval. Shortening can also be done with `revoke_overage` (one click).
- C3 `approve_overage` runs the armed probe, because plan 6.3 says C2 and C3 run it. An armed aircraft therefore blocks approving overage. Revoke and pause never probe.

## Found, not fixed — needs Alfred

1. **Alfred wake notice** on every approval and every C3 refusal (plan 6.3 item 8) is not built. I found no wake helper in this repo, and `~/.local/bin/wakegate.py` is outside the slice files. Needs a ruling on which hook to call.
2. **PHP refusals are not in the audit file.** They go to the Nextcloud log (`logger->warning`, safe verb and reason). The sidecar and runner lines are in the mirror and the host log.
3. **Run-now preview facts are partial.** They cover repo, mode, ahead, flags, blocked_since, last_result and enabled. Head SHA, apps to deploy, maintenance mode and the last gitleaks result are not in the D4 `pushdeploy` block, so the preview cannot show or hash them. Armed and flight state are checked live on the host at run time and listed as the blocker `armed_and_flight_checked_on_host`. Adding those facts needs a D4 collector change.
4. **The preview hash is unkeyed sha256** over public facts. It detects a stale preview but does not prove the client fetched it. An HMAC would need a secret shared by the sidecar and the runner. The facts are re-derived server-side either way.
5. **The live UI still sends the retired verbs.** The FU controls in `src/views/Work.vue` and `services/workboardCommands.js` now get a 400 until WP-U4 removes them, which is what the ruling asks for. Their mount tests mock the server and were not touched (no JS in this slice).
6. **Production gateway defaults** are copied from pushdeploy: `http://10.0.0.84:8180` and `/media/4TB/nc-gcs/.env`. The runner reads `GATEWAY_SERVICE_TOKEN` from that file at run time, the same way `pushdeploy.py read_token()` does. Please review in the line-by-line pass.
7. **Size:** 1,304 insertions and 239 deletions in the five code files (tests and fixtures excluded), over the about-500 Sonnet guide. The slice is rated L in the plan.
8. **Trailer:** the brief asks for `Co-authored-by: cc (model: sonnet)`, but this session ran on Opus. The commits say `Co-authored-by: cc (model: opus)` so the record is accurate.
