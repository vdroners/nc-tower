# alf51-p1-stauth fix round 5 (Sarge-approved extra scoped round)

Job alf51-p1-stauth-fix-r5, branch `fix/alf51-p1-stauth`. Scope: gate findings F1, F2, F3 only.

## Checklist

- [x] F1: `sidecar/docker-compose.yml:34` now interpolates `NC_TOWER_COMPOSE_FILES: ${NC_TOWER_COMPOSE_FILES:-}`, same as the lab manifest. Neither manifest mentions `NC_TOWER_COMPOSE_DIRS`.
- [x] F1 test: `ComposeManifestWiringTests` in `sidecar/test_stack_auth.py` reads both manifests. Fail-first: with line 34 reverted to `${NC_TOWER_COMPOSE_DIRS:-}` it fails (1 failed, 11 passed); with the fix it passes (12 passed).
- [x] F1 progress correction: the "Configuration wiring" line in `alf51-p1-stauth.progress.md` previously claimed `docker-compose.yml` used `NC_TOWER_COMPOSE_FILES`; that was wrong (it interpolated the retired `NC_TOWER_COMPOSE_DIRS`). Corrected there; the r2 and r3 notes about `docker-compose.yml:34` are superseded by this round.
- [x] F2: mounted DOM test `renders the Stacks summary as pinned compose files` added to `src/__tests__/opsProjectHeader.spec.js`. It mounts `Ops`, then asserts the `#ops.stacks` section contains `1 compose file(s) pinned` and not `pinned dirs`. Fail-first: with the old summary text restored in `Ops.vue` it fails (1 failed, 1 passed); with the current text 2 passed.
- [x] F3: `docs/CAPABILITY_MATRIX.md` now states there is no direct sidecar Compose action handler and names detached stack jobs (`stack-action`) and Compose-backed recreates as the two current action paths.

## Verification

- Sidecar full suite: `python3 -m pytest -q -p no:cacheprovider` with `TMPDIR=/media/4TB/tmp`: 184 passed. `test_stack_auth.py`: 12 passed.
- UI full suite (vitest): 22 files, 306 tests passed. The worktree had no usable `node_modules`, so the run used a temporary symlink to another worktree's dependency links. It was removed and the original directory restored; nothing from `node_modules` is committed.
- `git merge-base --is-ancestor main HEAD` exits 0 (no merge needed).
- Gitleaks v8.21.2 (docker) on `main..fix/alf51-p1-stauth` (scanned via the main repo path because the worktree git dir is not mountable): 8 commits scanned (before this record commit), no leaks found.
- Known traps: 19 (UI test mounts the component), 21, 30 (matching progress copies), 60/69 (wiring verified against the manifest files, not only `COMPOSE_FILES` patching; no live deployment or container run was done).

## Found, not fixed

None for the three scoped findings.
