# tower-ship

App-only deploy helper for nc_tower. `scripts/ship/tower-ship.sh` is the
entry point. The default is `--dry-run`: it prints one plan line and
does not bump, commit, push, or deploy.

```bash
bash scripts/ship/tower-ship.sh \
  --repo /path/to/nc-tower \
  --tags ui \
  --date 2026-12-01 \
  --summary "$HOME/claude-jobs/ship/tower-ship-last.txt"
```

`--repo` is required so a bare invocation cannot touch a checkout by
accident. `--tags` is required. A missing or empty list is `tags
unknown`, not a pass. Tag tokens are split on anything that is not a
letter or digit. `safety`, `seat`, `auth`, `gateway`, `migration`,
`arm`, and `flight` stop the run before any bump. The summary starts
with `needs Alfred:` and the exit code is 3.

`--date` is the changelog calendar day (`YYYY-MM-DD`). When it is
omitted the shell computes it in `America/Los_Angeles` and labels it
PT on stderr. That value is passed to `make bump-patch` as `DATE=`.
The Makefile inserts the changelog heading. This script does not write
a second one. If the heading is missing or duplicated after the bump,
the run stops and names the reason.

## Apply

Pass `--apply` to leave dry-run. Dry-run does not claim that tests,
gitleaks, occ, or container ids succeeded, because it does not read
them.

1. Refuse a forbidden tag list, a bad date, or a secret path
   (`.env`, `auth.json`, `config.php`, `events.jsonl`, `sim.env`,
   `Dockerfile`, `docker-compose*`, `lua-disabled`, `sidecar/.env`).
2. Require a safe check: `--safe-check FILE`, or
   `scripts/assert-safe-to-rebuild.sh` in the repo. If neither exists,
   exit 9 with `safe check missing` before the bump. This repo does
   not ship that armed probe.
3. `make bump-patch`. Stage only `appinfo/info.xml`, `package.json`,
   `README.md`, `CHANGELOG.md`, and any `--files REL` paths. Never the
   whole tree.
4. Commit `chore(nc_tower): bump patch version to X`.
5. `gitleaks git <repo> --log-opts=<base>..HEAD --redact=100
   --no-banner --exit-code 7`. The base defaults to `origin/main`
   (`--leaks-base` overrides it). A missing binary or a missing base
   is `unknown`, not clean. Finding text is not printed.
6. `make test`. A failure does not push and does not deploy.
7. `git push origin HEAD:<branch>`. The script has no forced-update
   flag. A detached HEAD is `branch unknown`.
8. Run the safe check. Nonzero stops with `armed: not deployed` and
   does not back up or deploy. There is no rollback of the push.
   Check output is passed through `tools/workboard/scrub.py`. A line
   the scrubber drops is withheld.
9. `docker cp cloud_app:/var/www/html/custom_apps/nc_tower` into
   `--backup-dir` (default `$HOME/claude-jobs/ship/backups`). The
   directory name's timestamp is PT. Live state names (`queue.json`,
   `done.log`, `lanes.json`, `workboard.json`) are refused.
10. Read `mavlink_gateway` and `gcs_sitl` with `docker inspect`. A
    missing container is `absent`. Any other inspect failure is
    `unknown` and blocks `make deploy`. Do not call the ship Make
    target: that target also starts the lab sidecar.
11. Compare the container `info.xml` version and `occ app:list`
    (`enabled.nc_tower`) to X. A mismatch stops. The raw occ body is
    not printed.
12. Inspect the two containers again. The summary names each one
    `unchanged`, `absent`, or `changed`. `gateway+SITL unchanged` is
    used only when both reads matched. A change prefixes the line with
    `!!!` and exits 11. An unread id is `unknown`, not unchanged.

The summary file is one line. The same line is printed on stderr.
There is no automatic rollback and no gateway restart.

## Tests

```bash
python3 -m unittest discover -s scripts/ship/tests -p "test_*.py"
```

The suite builds a temp git repo with a local bare `origin` and PATH
shims for `git`, `gitleaks`, and `docker`. `make` is the temp
Makefile. It does not call the live checkout, `make deploy` on the
host, or `git push` to GitHub.
