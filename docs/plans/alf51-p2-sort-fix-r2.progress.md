# alf51-p2-sort fix r2 (gate FIX NEEDED: F1-F3)

- Builder: cc, Sonnet 5.5, effort medium.
- F1: `compareCell` restored main's leading-number (parseFloat prefix) fallback, so "9MiB / 4GiB" < "100MiB / 4GiB" < "950MiB / 4GiB". It now runs after the version and ISO checks.
- F2: new shared `compareVersion` splits the "-prerelease" suffix before comparing numeric segments. The typed `version` comparator uses it, so 1.2.2 < 1.2.10-rc.1. A prerelease still sorts after its bare release.
- F3: the dotted-version check now runs before any decimal comparison, so untyped "1.2" < "1.11".
- Tests: 3 new mounted specs in `dataTableSort.spec.js`, one per finding, each mounting DataTable with the Ops/Apps column shape. Targeted run: 20 passed (12 + 8). Full `npx --no-install vitest run`: 34 files, 417 tests passed. I used `TMPDIR=/media/4TB/tmp` and a temporary node_modules symlink to /media/4TB/nc-tower, now removed. I did not run `fasttest`. I did not capture a fail-first run.
- ESLint not run (no project config found, as the gate noted).
- `git merge-base --is-ancestor main HEAD` exits 0. No push, no version bump.
