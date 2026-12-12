# flw2-tw-docs progress
STARTED 2026-12-12T00:43:52-08:00  CAP 80
- [x] docs/OPS_PANELS.md — done — bc30fbf — turns≈18
- [x] docs/plans/flw2-tw-docs.progress.md (new) — done — pend — turns≈19
## Found, not fixed
- sidecar/app.py:1651 PHP 180s vs pull 600s / compose 240s timeout gap already documented as a limit, not fixed (docs-only job).

Changed: Added "Container recreate (sidecar)" section to docs/OPS_PANELS.md covering the two methods, previous-container rename-aside, 3s settle check, failure reasons + previous_running, known limits (--rm, Compose orphan, PHP 180s vs sidecar longer, exact container-typed name lookup). No code changes.

Fail-first check (before edit):
```
$ grep -c 'Container recreate' docs/OPS_PANELS.md
0
```
(section heading absent before the change; 1 after.)

Statement → supporting line (each statement checked in sidecar/app.py unless noted):
- Two methods; Compose only with labels + no overrides; reconstructed docker run with overrides or no labels — app.py:1616 container_recreate; :1630-1633 has_overrides; :1636-1646 choose compose_target else _reconstruct_run_args + overrides; :1479 no compose labels → (None,None).
- Compose reads project/all files/service from labels, refuses incomplete/invalid/forbidden before touching — app.py:1468 _compose_recreate_target; :1481-1483 labels; :1471-1477 docstring "Every file must be pinned, or nothing runs"; :1484-1497 refusals.
- Compose argv `up -d --force-recreate --no-deps <service>` with -p project + every -f file — app.py:1656-1660.
- Reconstructed run built from inspect (restart, mounts, ports, devices, env, user, workdir, entrypoint/cmd) — app.py:1561 _reconstruct_run_args; :1564 `docker run -d --name`.
- Previous kept stopped renamed aside `<name>-nctower-prev-<id12>` until replacement proven, then removed; removal failure = warning, kept stopped — app.py:1676 backup name; :1677 stop; :1681-1683 rename + comment "until the replacement is proven running; only then is it removed"; :1706 rm previous; :1709-1710 warning text.
- 3s settle only confirms running (not health): RECREATE_SETTLE_SECONDS=3.0; one sleep + one inspect; passes only different-id Running and not Restarting; no Health wait — app.py:1464-1465; :1500-1511 _replacement_running (sleep :1502, inspect :1503, Running/Restarting :1509; no Health reference in function).
- reasons replacement_missing / replacement_not_created / replacement_not_running — app.py:1505, :1507, :1510 respectively (after settle inspect at :1503).
- compose_up_failed / replacement_run_failed when the create command itself fails — app.py:1670, :1698.
- previous_running + error replacement_failed / replacement_failed_previous_down; restore via _restore_previous; previous gone → failed replacement kept for operator — app.py:1545 _recreate_failed; :1546 restored=_restore_previous; :1554 error choice; :1556 previous_running=restored; :1514-1518 _restore_previous docstring ("if Compose already removed the previous one, the failed replacement is all that is left and is kept"); :1522-1523 previous_gone→False.
- --rm containers deleted by stop so rename fails → backup_rename_failed, restart-by-id, previous_running reported — app.py:1677 stop; :1683 rename; :1684-1694 moved!=0 → start previous_id, error backup_rename_failed, previous_running=restart exit==0. (--rm semantics are Docker's; code path is the stop→rename→backup_rename_failed sequence.)
- Compose timeout orphan `<id12>_<name>`; no --remove-orphans — app.py:1660 argv has --force-recreate/--no-deps, no --remove-orphans; timeout=240 at :1661; _run TimeoutExpired returns error timeout at :228-234. Orphan naming/behaviour is Docker Compose's (also noted docs/plans/alf51-p-tw-rec-fix-r2.progress.md:127); no orphan sweep exists in container_recreate.
- PHP waits 180s while sidecar can take longer (compose 240s, pull 600s, run 120s) — lib/Controller/TowerController.php:937 timeout 180; sidecar/app.py:1661 timeout=240; :1651 timeout=600; :1695 timeout=120.
- Name lookups container-typed exact, refuse id-prefix/other-type → name_mismatch — app.py:1436 _inspect_container_only; :1449 `inspect --type container`; :1439-1447 docstring (hex-only `db` id-prefix trap); :1457-1458 Name != name → "name_mismatch".

Test output: sidecar pytest — 283 passed, 24 errors (283 passed, 24 errors on stashed baseline too; the 24 are pre-existing sandbox socket PermissionError in HTTP route tests, unrelated to this docs-only change). Focused suite: test_container_recreate.py 25 passed. git diff --check: clean (exit 0).

STATUS: DONE
