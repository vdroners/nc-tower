# alf51-p2-sort fix r4 (gate rev-alf51-p2-sort-fix-r3: FIX NEEDED, F1 + F2)

- Builder: cc, Opus 5.5, effort high (dispatcher header 2026-12-12 12:18). Branch `fix/alf51-p2-sort`, Tower repo. Push: no.
- Merge-up: local main had moved to `a65224c` (alf51-p-tw-rec: `sidecar/app.py`, `sidecar/test_*.py`, its own progress docs), so `git merge-base --is-ancestor main HEAD` exited 1. I merged it with `git merge --no-ff main`, which gave merge commit `9b71993`. There were no conflicts and no overlap with this slice's files. No rebase, force or reset. After the merge, `git merge-base --is-ancestor main HEAD` exits 0.
- Code commit: `4b0cf18`, on top of `9b71993`.

## Fixes

- **F1 (major): typed version sort was not a total order on apt versions.** `compareVersion` (`src/components/DataTable.vue`) is rewritten as a total order. It compares, in this order:
  1. An optional numeric `N:` epoch, as an exact integer. A missing epoch counts as 0.
  2. The core before the first `-`, compared by the new `compareRuns`. This is dpkg's verrevcmp: alternating runs of non-digits and digits. Non-digit runs compare character by character with dpkg weights (`~` < end of string < letters < other characters). Digit runs compare as exact integers through `compareDigits`, which strips leading zeros and compares length, then text, with no `Number()` precision loss.
  3. A bare release before any suffix of the same core (Tower choice, unchanged), then the suffixes by `compareRuns`.
  4. The raw cell text, so values that only tie by rule (`1.01`/`1.1`, `v1.2`/`1.2`) still get one fixed order.

  Every value maps to the same kind of run sequence, so there is no longer a mix of numeric and text comparisons on one segment. `comparePrerelease` is removed. `compareRuns` gives the same results on every r3 semver case: `beta.2` < `beta.10`, `alpha` < `alpha.1` < `alpha.beta` (a number before letters), and `1.2.2` < `1.2.10-rc.1`.
- **F2 (minor): Host package columns untyped.** Host `packageColumns` Installed/Available (`src/views/Host.vue:281-282`) now declare `sortType: 'version'`, like Ops. Apt strings in Host no longer split between the `auto` version path and `parseFloat`.

### Comparator proof (node, functions taken from `DataTable.vue`)

The script is `/media/4TB/tmp/p2sort-r4/trans.mjs`. It checks every triple of 41 values: the gate's bookworm apt shapes (`2.9.14+dfsg-1.3~deb12u1`, `2.36-9+deb12u9/10`, `3.0.15-1~deb12u1`, `1:1.2.13.dfsg-1`, `5:27.3.1-1~debian.12~bookworm`, `2024a/b-0+deb12u1`, `9.2p1-2+deb12u3/10`, `10.42-2`, `252.30/31-…`, `1.10.0-1`, `1.9.2-1`, `1.5+dfsg-1`, …) plus semver, `v`, leading-zero, `~`, empty and bare-text values. It also runs 500 shuffled sorts.

```
r3  (21b98fa) compareVersion transitivity violations 102 antisymmetry/tie issues 4 distinct outputs/500 shuffles 245
r4  (4b0cf18) compareVersion transitivity violations 0 antisymmetry/tie issues 0 distinct outputs/500 shuffles 1
```

The r4 order for the apt list:
`1.1.35-1, 1.5+dfsg-1, 1.9.2-1, 1.10.0-1, 1.20.1-2+deb12u2, 2.6.1-4, 2.9.14+dfsg-1.3~deb12u1, 2.36-9+deb12u9, 2.36-9+deb12u10, 3.0.15-1~deb12u1, 3.0.15-1, 3.7.9-2+deb12u3, 7.88.1-10+deb12u8, 9.2p1-2+deb12u3, 9.2p1-2+deb12u10, 10.42-2, 252.30-1~deb12u2, 252.31-1~deb12u1, 2024a-0+deb12u1, 2024b-0+deb12u1, 1:1.2.13.dfsg-1, 5:27.3.1-1~debian.12~bookworm`.

## Tests

`src/__tests__/dataTableViewColumns.spec.js` has 6 new tests, 3 per view, in a loop over `Ops.data().packageColumns` and the new `Host.data().packageColumns` import. Each test mounts `DataTable` (`new Vue(...).$mount()`) once per input order, clicks the real `Installed`/`Available` header `<th>` (traps 19 and 49), and collects the distinct rendered orders. It asserts there is exactly one, and that it is the expected one:

- **The former cycle.** `1.10.0-1`, `1.9.2-1`, `1.5+dfsg-1` in all 6 permutations give one Installed order: `1.5+dfsg-1, 1.9.2-1, 1.10.0-1`.
- **Installed on longer lists.** Eight apt values with an epoch, `+dfsg`, `~deb12u`, letters inside a segment and `2024b`, fed in every rotation of the list and of its reverse (16 input orders).
- **Available, Debian revisions.** `2.36-9+deb12u9` < `2.36-9+deb12u10`, `3.0.15-1~deb12u1` < `3.0.15-1`, epoch last, over 10 input orders.

No existing expectation changed (trap 23).

### Fail-first (r3 `DataTable.vue` + `Host.vue` from `21b98fa`, new spec)

```
   ✓ ... (6 r3 tests)
   × DataTable with real Ops package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Installed gives one order for every input order of a former cycle
   × DataTable with real Ops package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Installed sorts apt versions (epoch, +dfsg, ~deb12u, letters) the same from any input order
   × DataTable with real Ops package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Available orders Debian revisions, ~ before the bare revision
   × DataTable with real Host package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Installed gives one order for every input order of a former cycle
   × DataTable with real Host package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Installed sorts apt versions (epoch, +dfsg, ~deb12u, letters) the same from any input order
   × DataTable with real Host package columns and apt versions (ALF-51 P2-TWR-SORT fix r4) > F1/F2: Available orders Debian revisions, ~ before the bare revision
AssertionError: expected [ …(3) ] to deeply equal [ Array(1) ]
AssertionError: expected [ …(6) ] to deeply equal [ Array(1) ]
AssertionError: expected [ Array(1) ] to deeply equal [ Array(1) ]
AssertionError: expected [ …(3) ] to deeply equal [ Array(1) ]
AssertionError: expected [ …(4) ] to deeply equal [ Array(1) ]
      Tests  6 failed | 6 passed (12)
```

The Ops cycle renders 3 distinct orders on r3, the same count as gate repro 1. The Host cycle also renders 3, matching the F2 repro.

### Green at `4b0cf18`

Focused (`TMPDIR=/media/4TB/tmp npx --no-install vitest run` on `dataTableSort`, `dataTableTypedSort`, `dataTableViewColumns`):

```
 Test Files  3 passed (3)
      Tests  32 passed (32)
```

Full Tower suite (`TMPDIR=/media/4TB/tmp npx --no-install vitest run`):

```
 Test Files  36 passed (36)
      Tests  435 passed (435)
```

The total is 429 from r3 plus the 6 new tests. This is the Tower-worktree equivalent of `fasttest --full` (trap 30). I did not run `fasttest`, because it may refuse nc-tower checkouts. As in r3, I symlinked the entries of `/media/4TB/nc-tower/node_modules` (including `.bin`) into the worktree's git-ignored `node_modules/` for the runs, then deleted only those symlinks (`find node_modules -maxdepth 1 -type l -delete`). Only `.vite` and `.vitest-cache` remain. No `npm install` (trap 25). The comment line added to the `comparators` doc block after the green run is comment-only.

## Checks

- `git merge-base --is-ancestor main HEAD`: exit 0 (main `a65224c`).
- `git diff --check`: clean.
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: 5 commits scanned before this doc commit, no leaks found. The result for the final HEAD is in the hand-back.
- Changed paths in r4 (excluding the main merge): `src/components/DataTable.vue`, `src/views/Host.vue` (2 column lines), `src/__tests__/dataTableViewColumns.spec.js`, and this progress file. No version bump. No gateway, sidecar, compose, `BATT_FS_*` or `services/sim/params/` changes from this round. The sidecar diff comes from main only.
- Progress copies: this file and `~/claude-jobs/alf51-p2-sort-fix-r4.progress.md` are identical under `cmp`. The r1, r2 and r3 copies are unchanged and still match their `~/claude-jobs/` copies under `cmp`.

## Corrections to the r3 progress file

The r3 file is left unchanged so its copies stay identical. Two of its statements were wrong:
- r3 line 88 said "Not a regression against main". It was a regression: r3's typed comparator was not a total order on apt versions, so Ops sorted by input order. Fixed by F1 here.
- r3 line 90 said "The only known production columns, Ops packages and Apps, are typed". Host `packageColumns` were untyped. Fixed by F2 here.

## Known traps

- 19 (mount, not grep): every new spec mounts `DataTable` and clicks real headers.
- 21 (fail-first): the red run is pasted above.
- 23 (changed expectation): none changed.
- 25 (npm): `--no-install` only, and the symlinks were removed.
- 30 (proof): Tower vitest equivalent and `cmp` pasted above.
- 49 (drive the real component): the columns come from the real `Ops`/`Host` `data()`, and `DataTable` is mounted. As in r3, the full views are not mounted.
- 67 ("pre-existing" against base): the `auto` gap below was checked against main and is described as a regression from main, not as pre-existing.

## Found, not fixed

- **The untyped `auto` path is still pairwise.** `compareCell` picks the version path, the ISO path or `parseFloat` per pair of values. A single untyped column that mixes apt-shaped strings can still be non-transitive. On 17 apt strings (`/media/4TB/tmp/p2sort-r4/apt.mjs`), both r3 and r4 `compareCell` give 6 violations and 5 distinct outputs over 500 shuffles. The gate measured 0 violations for main's `auto` on its 20-version list (repro 2), because main used `parseFloat` only. My script does not load main's `DataTable.vue`, which has a different function layout, so the main figure is the gate's, not mine. So this is a regression from main for an untyped column holding apt versions. After F2, no production package column is untyped. The one remaining untyped column that could hold dotted version strings is Ops `nicDetailColumns` `firmware` (`src/views/Ops.vue`, a few NICs per host). It only misorders when three values of different shapes form a cycle. A full fix would choose one comparator per column from all its values, instead of per pair. That is a larger change than this verdict asks for.
- A bare release still sorts before its suffix (`1.2.3` < `1.2.3-rc.1`). This is the documented Tower choice, it matches main, and the gate left it alone. For Debian strings it agrees with dpkg (`2.36` < `2.36-9`).
- The slice-level `alf51-p2-sort.progress.md` still exists in neither location. Earlier gates already noted this.

## Cost

Not available inside the session. See the dispatcher log `20261212-1220-alf51-p2-sort-fix-r4.log`.
