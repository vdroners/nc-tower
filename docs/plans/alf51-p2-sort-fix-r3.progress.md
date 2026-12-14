# alf51-p2-sort fix r3 (gate rev-alf51-p2-sort-fix-r2: FIX NEEDED, F1 + F2)

- Builder: cc, Opus 5.5, effort high (dispatcher header 2026-12-11 20:02). Branch `fix/alf51-p2-sort`, Tower repo. Push: no.
- Code commit: `75d777e`, on top of `247965b`. Local main `1a10836` is an ancestor: `git merge-base --is-ancestor main HEAD` exits 0, so no merge was needed.

## Fixes

- **F1 (major): untyped decimals sorted as versions.** `compareCell` (`src/components/DataTable.vue`) now takes the version path only for values that can only be versions: 3 or more dotted segments, a `v` prefix, or a `-prerelease` suffix (new `isUnambiguousVersion`). It never takes it when either side is a JS number. Two-part strings such as `0.5` and `35.12` go back to main's `parseFloat` order. The two-part version case from r1 F3 is now handled per column: Ops `packageColumns` Installed/Available (`src/views/Ops.vue`) declare `sortType: 'version'`, so `1.2` < `1.11` still holds there. Apps already declared it.
- **F2 (minor): prerelease compared as text.** New `comparePrerelease` uses semver identifier precedence: dot-separated identifiers, numeric pairs compared as numbers (`beta.2` < `beta.10`), a numeric identifier before an alphanumeric one, and a shorter list first (`alpha` < `alpha.1`). A bare release still sorts before its prereleases. This is the documented Tower choice and matches main, so I kept it.

## Tests

New `src/__tests__/dataTableViewColumns.spec.js` (6 tests). It reads the **real** column arrays from `Ops.data()` (`containerColumns`, `gpuColumns`, `packageColumns`) and `Apps.data()` (`appColumns`, `updateColumns`). It then mounts `DataTable` with `new Vue(...).$mount()` and clicks the header `<th>` (trap 19). If a production column loses its `sortType`, the spec fails.

Changed expectation (trap 23, owner note): the r2 spec `F3` in `dataTableSort.spec.js` now puts `sortType: 'version'` on its column. The expected order (`1.2`, `1.11`) is unchanged. The gate ruled that a two-part value needs a per-column type, because an untyped `1.11` cannot be told apart from a decimal.

### Fail-first (branch at `247965b`, new spec only, before any source change)

```
   × ... F1: sorts sub-1% container CPU (float cpu_pct) numerically
   × ... F1: sorts GPU power draw with the same integer part numerically
   × ... F1: sorts two-part decimal strings in an untyped column as numbers
   ✓ ... F1/F3: package Installed and Available columns sort two-part versions by segment
   × ... F2: orders numeric prerelease identifiers numerically, beta.2 before beta.10
   × ... F2: follows semver identifier rules inside the prerelease
AssertionError: expected [ '0.50%', '0.05%', '0.12%' ] to deeply equal [ '0.05%', '0.12%', '0.50%' ]
AssertionError: expected [ '35.5', '35.12' ] to deeply equal [ '35.12', '35.5' ]
AssertionError: expected [ '0.5', '0.25' ] to deeply equal [ '0.25', '0.5' ]
AssertionError: expected [ '1.0.0-beta.10', '1.0.0-beta.2' ] to deeply equal [ '1.0.0-beta.2', '1.0.0-beta.10' ]
AssertionError: expected [ '1.0.0', '1.0.0-beta', …(2) ] to deeply equal [ '1.0.0', '1.0.0-beta', …(2) ]
      Tests  5 failed | 1 passed (6)
```

The red values match the gate's repros exactly. The package test passed on the branch only because of the over-broad untyped version check that F1 removes.

### Intermediate (DataTable fix applied, Ops `sortType` not yet added)

```
   × DataTable sort regressions (ALF-51 P2-TWR-SORT fix r2) > F3: untyped two-part versions sort by segment, 1.2 before 1.11
   × DataTable with real Ops columns (ALF-51 P2-TWR-SORT fix r3) > F1/F3: package Installed and Available columns sort two-part versions by segment
AssertionError: expected [ '1.11', '1.2' ] to deeply equal [ '1.2', '1.11' ]
AssertionError: expected [ '1.11', '1.2' ] to deeply equal [ '1.2', '1.11' ]
      Tests  2 failed | 24 passed (26)
```

This run shows that the Ops `sortType: 'version'` line is what the package columns need.

### Green at `75d777e`

Focused (`TMPDIR=/media/4TB/tmp npx --no-install vitest run` on the three DataTable specs):

```
 ✓ src/__tests__/dataTableSort.spec.js (12 tests)
 ✓ src/__tests__/dataTableTypedSort.spec.js (8 tests)
 ✓ src/__tests__/dataTableViewColumns.spec.js (6 tests)
 Test Files  3 passed (3)
      Tests  26 passed (26)
```

Full Tower suite (`TMPDIR=/media/4TB/tmp npx --no-install vitest run`):

```
 Test Files  36 passed (36)
      Tests  429 passed (429)
```

This is the Tower-worktree equivalent of `fasttest --full` (trap 30). I did not run `fasttest`, because it may refuse nc-tower checkouts. The worktree has no installed node_modules, so I symlinked the entries of `/media/4TB/nc-tower/node_modules` (including `.bin`) for the runs and then deleted only those symlinks. `.vite` and `.vitest-cache` remain and are git-ignored. No `npm install` (trap 25). ESLint not run: there is no project config, as the earlier gates noted.

## Checks

- `git merge-base --is-ancestor main HEAD`: exit 0.
- `git diff --check`: clean.
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: no leaks found. The result for the final HEAD is in the hand-back.
- Changed paths in r3: `src/components/DataTable.vue`, `src/views/Ops.vue` (2 column lines), `src/__tests__/dataTableSort.spec.js`, `src/__tests__/dataTableViewColumns.spec.js`, and this progress file. No version bump. No gateway, sidecar, compose, `BATT_FS_*` or `services/sim/params/` changes.
- Progress copies: this file and `~/claude-jobs/alf51-p2-sort-fix-r3.progress.md` are identical under `cmp`. The r1 and r2 copies are unchanged and also match their `~/claude-jobs/` copies under `cmp`.

## Known traps

- 19 (mount, not grep): every new spec mounts `DataTable` and clicks real headers.
- 21 (fail-first): the red run on the base is pasted above.
- 23 (changed expectation): one spec column gained `sortType`, with the expected value unchanged. Owner note above.
- 25 (npm): `--no-install` only, and the symlinks were removed.
- 30 (proof): Tower vitest equivalent and `cmp` pasted above.
- 49 (drive the real component): the column config comes from the real `Ops`/`Apps` `data()`, and `DataTable` itself is mounted. The full `Ops` view is not mounted for these sort cases, because that needs the whole Ops fetch harness. The column arrays are the only production input to the sort.

## Found, not fixed

- Debian package versions in the Ops Installed/Available columns (`2.38.1-5+deb12u1`, `1:2.3-1`) now use `compareVersion`. The core segments compare correctly (`2.38.1` > `2.4`, which main's `parseFloat` got wrong). The `+debNuM` revision is compared as a prerelease identifier, and an epoch (`1:`) segment is compared as text. Full dpkg ordering would need its own comparator. Not a regression against main.
- A bare release still sorts before its prerelease (`1.2.3` < `1.2.3-rc.1`), which is the reverse of semver. This is the documented Tower choice and matches main. The gate left it alone, so I did too.
- An untyped column whose values are only two-part versions, without `sortType: 'version'`, sorts them as decimals (main behaviour). The only known production columns, Ops packages and Apps, are typed.
- The slice-level `alf51-p2-sort.progress.md` named in the original prompt still exists in neither location, as the gate noted. Only fix-round copies exist.

## Cost

Not available inside the session. See the dispatcher log `20261211-2002-alf51-p2-sort-fix-r3.log`.
