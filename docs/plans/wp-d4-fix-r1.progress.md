# wp-d4 fix r1 progress: merge local main into feat/wp-d4

Status: done. Main merged (no rebase, no force, no reset). Not pushed.

- Merged main SHA: 142b4bda2f9eee153cbd67d7ac273a0fa9111ffd (merge commit is the branch tip after this progress commit; see `git log`)
- Conflict: `tools/workboard/collect.py` only. Both sides were additive (`_attach_pushdeploy` from this branch, `_attach_pipeline`/`_pipeline_json` from main). Resolved by keeping both; in `collect_board` the order is `_attach_pipeline` then `_attach_pushdeploy`. No safety, gateway or seat logic touched.
- `git merge-base --is-ancestor main HEAD`: exit 0.

## Tower-worktree proof (TMPDIR=/media/4TB/tmp)
- `python3 -m unittest tools.workboard.tests.test_pushdeploy_state`: Ran 9 tests, OK.
- `python3 -m unittest discover -s tools/workboard/tests`: Ran 606 tests, OK.
- gitleaks `git . --log-opts=main..HEAD --no-banner --redact=100`: no leaks found.
- `fasttest --full` / `cmp.sh`: not run; fasttest refuses nc-tower checkouts (known Tower harness limit). No Tower fasttest was invented and the harness is unchanged.
- `cmp docs/plans/<file> ~/claude-jobs/<file>` for wp-d4.progress.md and wp-d4-fix-r1.progress.md: both print nothing (identical).

## Known traps
27: no ruling items in this slice; none left open. 28/29/32/35-40: PHP/JS seat, lock and record paths are not touched; the merge only combined two Python attach functions. 30: Tower-worktree proof pasted above in place of fasttest/cmp.sh, progress copies identical. 31: no pending ruling. 33: no `rm -rf` of /tmp; TMPDIR=/media/4TB/tmp. 34: not applicable. Reviewer notes WT-1 (sanitizer deferred to WP-D5), WT-2, WT-10 (no dedicated test) are out of scope for this round and unchanged.

## Found, not fixed, needs Alfred
- Same as wp-d4.progress.md: sanitizer for `pushdeploy` in `sidecar/workboard.py` is WP-D5 scope; hard-coded `DEFAULT_REPOS`; fasttest/cmp.sh cannot run on Tower.
