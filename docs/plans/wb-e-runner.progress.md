# Work board E — command queue, host runner, armed check

Branch: feat/wb-e-runner · Base: main 89a2df7

- [x] E1 sidecar `POST/GET /ops/workboard/command` — `0771106`
- [x] E2 PHP `workboardCommand` and `workboardCommandStatus` — `27535b0`
- [x] E3 host runner and systemd unit copies — `d4a0bc4`
- [x] E4 armed check — `aeac488`
- [x] tests — `aeac488` (full suites below were run on this commit, before this progress file)

Each hash is a commit object (`git cat-file -t`).

## Report

### Files

No compose file, Dockerfile, `.env`, or `info.xml` was edited.

| File | Commit | Lines |
|---|---|---|
| `sidecar/workboard_command.py` | 0771106 | 521 new |
| `sidecar/test_workboard_command.py` | 0771106 | 523 new |
| `sidecar/app.py` | 0771106 | +15 route wiring |
| `lib/Controller/TowerController.php` | 27535b0 | +152 |
| `appinfo/routes.php` | 27535b0 | +2 |
| `tools/workboard/runner.py` | d4a0bc4 | 1010 new |
| `tools/workboard/tests/test_runner.py` | d4a0bc4 | 795 new |
| `tools/workboard/launcher/systemd/workboard-runner.path` | d4a0bc4 | 9 new |
| `tools/workboard/launcher/systemd/workboard-runner.service` | d4a0bc4 | 8 new |
| `tools/workboard/armed.py` | aeac488 | 79 new |
| `tools/workboard/tests/test_armed.py` | aeac488 | 135 new |

### Tests

Commands run on `aeac488`, from `/media/4TB/nc-tower-wt/wb-e-runner`:

- `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` — Ran 296 tests, OK
- `python3 -m unittest discover -s sidecar -p "test_*.py"` — Ran 98 tests, OK
- `npx vitest run` — Test Files 7 passed (7), Tests 149 passed (149)
- `php -l lib/Controller/TowerController.php` — ok
- `php -l appinfo/routes.php` — ok

PHP has no unit harness in this repo. The sidecar discover was started with `-s sidecar` from the repo root. Same 98 tests as a discover whose start directory is `sidecar/`.

Coverage in those suites includes the exact verb set, bad args, idempotency, atomic mode 0600 writes, GET path jail, the kill switch, a stale or missing board, armed unknown/timeout for stop and approve-deploy, resume against a child process holding a real flock versus one injected launch, reorder of a STARTed row, first-answer-wins on two threads, stop of a lock owned by another item, approve-deploy without PASS or merged, and audit lines that mask `sk-FAKEtoken99`. A source check that `shell=True` is absent is extra, beside the list-argv tests.

### PHP guard lines (`lib/Controller/TowerController.php`)

- `requireGroupAccess()` line 348. Null session returns 403. `groupManager->isAdmin($userId)` line 358 returns 403.
- `workboardCommand()` line 379. Calls `requireGroupAccess()` (380), reads the session user (384), returns 403 if that user is null (385–390), rate-limits at 393–394 (429 `rate_limited`), `unset($body['user'])` then `$body['user'] = $userId` (397–398), forwards with `requestJson('POST', '/ops/workboard/command', $body, 30)` (399). This method has no `#[NoCSRFRequired]`.
- `workboardCommandStatus()` line 403 has `#[NoCSRFRequired]`, the same admin gate (404), a uuid4 check (408, 400 `bad_id`), and `getJson` (411).
- Routes in `appinfo/routes.php` lines 101–102: POST `/tower/workboard/command`, GET `/tower/workboard/command/{id}`.
- The rate-limit seam is `setWorkboardRateLimit(callable)` (line 40), not a constructor argument. No `exec`, `shell_exec`, `proc_open`, or backticks in this file. The forward uses the existing curl client inside `requestJson`.

### Compose

No bind mount was added.

The host runner and the code default (`WORKBOARD_COMMANDS_DIR=/media/4TB/ops/workboard/commands`) are host paths. `sidecar/docker-compose.yml` is the generic file and must not gain a lab path. `sidecar/docker-compose.lab.yml` already mounts `/media/4TB/ops` read-write at `/ops` and `/media/4TB` read-only, and it bind-mounts `workboard.py` but not `workboard_command.py`. The image `COPY` lists `app.py chassis_fan.py parity.py inventory.py workboard.py` only.

Alfred, when nothing is armed or airborne:

- Set the sidecar env `WORKBOARD_COMMANDS_DIR=/ops/workboard/commands` so the container writes the same directory the host runner watches.
- Add `workboard_command.py` to the Dockerfile `COPY` and to the lab file mounts.
- Install the repo unit copies under the vdroners user systemd directory. This job did not install, enable, or start them.

`approve_deploy` only appends an approvals line. It does not deploy. Resume starts one `fu-queue-run` through an injected launcher in tests. The production argv is `systemd-run --user --unit=fu-queue-<ts> <fu-queue-run> <manifest>`. If that runner binary is not installed, resume fails closed.

Queue manifests are `queue/<id>.state.json` with a `rows` list (`id`, `state` of `STARTED`, `queued`, or `held`). A command left in `processing/` is reported as `pending` by GET.

### UI

No Vue, route, or rendered page changed. Nothing to click. SITL and the browser were not used.

STATUS: DONE
