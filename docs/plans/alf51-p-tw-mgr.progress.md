# alf51-p-tw-mgr — P-TWR-MGR (ALF-51 Track B, Tower F7)

Do not replace manager UIDs from a missing form field.

- Builder: cc — model Claude Opus 5.5 (`claude-opus-5-5`), effort high, family Anthropic Claude, profile 2. Cost: not visible to the builder (no usage meter in this session); dispatcher to fill from the profile-2 ledger.
- Worktree `/media/4TB/nc-tower-wt/alf51-p-tw-mgr`, branch `fix/alf51-p-tw-mgr`, rebased onto main `6cffb42` at start. Push: none.
- Status: **done**, awaiting gate.
- Note: writing `~/claude-jobs/alf51-p-tw-mgr.progress.md` was refused by the session's permission mode, so only this committed copy exists. Copy it there byte-for-byte (`cp docs/plans/alf51-p-tw-mgr.progress.md ~/claude-jobs/`) so `cmp` prints nothing.

## Items

| Item | Status | Commit |
|---|---|---|
| 1. Do not replace manager UIDs from a missing form field; omit the field explicitly | done | `1794c67` |
| 2. Fail-first tests (real mount for UI, PHP stub test), then fix, commit by path | done | `1794c67` |
| 3. Merge main, gitleaks clean, worktree clean | done | this docs commit |

- [x] 1. Edit POST omits `managerids`; `saveuser` leaves the stored list alone when `managerids` is missing (commit 1794c67)
- [x] 2. Red tests first (pasted below), then the fix (commit 1794c67)
- [x] 3. `git merge main` (already up to date at `6cffb42`), gitleaks clean, `git status --short` clean (this commit)

## What changed

- `src/views/Users.vue` `submitEdit`: no `managerids` in the `/saveuser` body (the dialog has no manager field; `/edituser` returns only the first manager uid). Dead `edit.managerids` state removed from `data()`, `openEdit` reset and the load assign.
- `lib/Controller/UserController.php` `saveuser`: `if ($managerids !== null && $user->getManagerUids() <> $managerids)`. **Declared-file expansion, needed for item 1:** Nextcloud passes `null` for a missing route parameter, and the old compare `['mgr-one'] <> null` is true, so a client-only omit would have written `[null]` over every non-empty manager list (proven red below). One-line guard, no other PHP change.
- `newuser` path unchanged: it still sends `managerids: []`; a fresh account has `[]`, so no manager write (PHP test case 4).

## Write-path audit (trap 29)

| file:line | human / automatic | client gate | server gate | test |
|---|---|---|---|---|
| `src/views/Users.vue:289` `submitEdit` → `/saveuser` | human (Save in Edit dialog) | field omitted | `UserController.php:329` null → no write | `usersEditManagers.spec.js` (2 users × 2 widths), `UserSaveManagersTest.php` cases 1-3 |
| `src/views/Users.vue:324` `submitCreate` → `/newuser` → `saveuser` | human (Create) | sends `[]` | `[] <> []` false → no write on a fresh account | `UserSaveManagersTest.php` case 4 |
| `lib/Controller/UserController.php:332` `setManagerUids` | only writer of manager UIDs in the app (grep `setManagerUids` over `lib src sidecar templates appinfo`) | — | guarded at :329 | cases 1-5 |

## Tests

Fail-first on the base (`6cffb42`, Users.vue and UserController.php unchanged):

```
node node_modules/vitest/vitest.mjs run src/__tests__/usersEditManagers.spec.js
 FAIL  ... Users edit save at 1280px (P-TWR-MGR) > does not send managerids for a user with managers
 FAIL  ... Users edit save at 1024px (P-TWR-MGR) > does not send managerids for a user with managers
AssertionError: expected true to be false // Object.is equality
 ❯ src/__tests__/usersEditManagers.spec.js:161:68
 FAIL  ... Users edit save at 1280px (P-TWR-MGR) > does not send managerids for a user with no managers
 FAIL  ... Users edit save at 1024px (P-TWR-MGR) > does not send managerids for a user with no managers
AssertionError: expected true to be false // Object.is equality
 ❯ src/__tests__/usersEditManagers.spec.js:181:68
 Test Files  1 failed (1)
      Tests  4 failed | 2 passed (6)
```
(The 2 passes are the control "the edit dialog shows no manager field", true on the base too.)

```
docker run --rm --network none -v "$PWD":/app:ro -w /app php:8.2-cli php tests/unit/UserSaveManagersTest.php
FAIL missing managerids: no manager write (two managers) ([[null]])
FAIL missing managerids: two managers kept ([null])
PASS missing managerids: save still ok
PASS missing managerids: response does not claim a manager value
FAIL missing managerids: no manager write (one manager) ([[null]])
FAIL missing managerids: one manager kept
PASS missing managerids: no manager write (none)
PASS missing managerids: still no managers
PASS explicit [] on a user with none: no manager write
PASS explicit uid: written as a one-element list
6 passed, 4 failed
```

After the fix:

- `usersEditManagers.spec.js`: **6 passed** (real mount of `Users.vue`, real NcButton/NcActionButton/NcTextField; only NcActions popover and NcDialog modal shell replaced; deep-equal of the whole POST body at 1280 and 1024 px).
- `UserSaveManagersTest.php` (`php:8.2-cli`, `--network none`, read-only mount): **10 passed, 0 failed**. `php -l` clean on `UserController.php` and the test.
- `npx vitest related --run src/views/Users.vue`: exit 0, 5 files, 50 tests passed.
- Full vitest: **34 files, 411 tests passed**.
- `fasttest --full` / `cmp.sh`: not applicable (fasttest refuses this repo: not an nc-gcs checkout; same as earlier nc-tower jobs).
- ESLint: the repo has no ESLint config, so plain `npx eslint` exits 2 (also on main). With the installed preset (`--no-eslintrc -c node_modules/@nextcloud/eslint-config/index.js`): `usersEditManagers.spec.js` 0 errors (6 jsdoc/style warnings, same style as existing specs); `Users.vue` 28 errors, all pre-existing (main's copy has 30 under the same preset; this change removed 2 `object-property-newline` hits).
- Test deps: worktree had no `node_modules`; a gitignored local dir of per-package symlinks to the main checkout was used read-only (so Vite cache writes stay local), and removed before finishing. No npm install.
- gitleaks `main..HEAD`: clean (run before this commit, re-run after).

## Known traps

Applicable: 1 (every save path: newuser path audited, unchanged, test case 4), 16 (missing field fails closed to "unchanged", never a write), 19/20 (real mount, dialog opened through the real Edit action and Save button), 21 (red pasted above, triggering state is a user with stored managers), 22 (deep-equal of the full POST body), 23 (no existing expectation changed), 25 (no npm; symlink dir only), 29 (write-path audit above), 33 (no `rm -rf /tmp`), 53/67 (PHP expansion justified above; manager-wrap code predates the slice: `git log` shows fb901df / 6ebdeaa), 70 (no DI/optional-param seam added; signature unchanged), 75 (checkbox items).

## Found, not fixed

- `lib/Controller/UserController.php:331` `saveuser` still wraps any non-null value as `[$managerids]`: an array body becomes `[[...]]` and a string replaces a multi-manager list. No current client sends a changing value; normalise to a list of uids if a manager field is ever added.
- `lib/Controller/UserController.php:244-246` `edituser` returns only the first manager uid as a string, not the list.
- `lib/Controller/UserController.php:285-286` `saveuser` does not check `$user` for null (unknown uid → fatal, 500).
- `lib/Controller/UserController.php:358` `newuser` ignores `saveuser`'s `ok:false` (password failure) and reports the user created.
- `src/views/Users.vue:259` `openEdit` uid race is Tower F6, a separate ALF-51 slice; not touched.
- Repo has no ESLint config (plain `npx eslint` exits 2 on main too).
