# WP-D5 fix round 3

| Item | Status | Commit |
| --- | --- | --- |
| F1 Pipeline count-map key masking | done | 479599c |
| F2 Summary attention signals | done | 5e6c829 |
| F3 Waiting work in Summary and Queue | done | 1457e59 |
| F4 Needs Sarge eligibility | done | c85646e |
| F5 Optional pipeline total | done | 3e2abdf |
| Merge current local main | done | 8b689ff |

## Verification

Tower-worktree test evidence from `sidecar/` with `TMPDIR=/media/4TB/tmp` after integrating local `main`:

```text
$ python3 -m unittest test_workboard test_workboard_views_http
Ran 127 tests
OK

$ python3 -m unittest discover -p 'test_*.py'
Ran 218 tests
OK
```

The six round-three regression tests reproduced the findings before their fixes. Summary Next Up lists free-tier queue entries first, then fills any remaining slots with waiting board items. Queue detail uses the existing pipeline sanitizer's 100-row limit.

- `tests/unit/WorkboardQueryWhitelistTest.php` passed all 33 checks with the local PHP 8.2 CLI image in an isolated container.
- `git merge-base --is-ancestor main HEAD` exited 0 with local `main` at `f5cbdfa`.
- Gitleaks v8.21.2 with `--redact=100 --log-opts=main..HEAD` exited 0 with no leaks through merge commit `8b689ff`.
- `git diff --check main..HEAD` passed.
- `cmp docs/plans/wp-d5-fix-r3.progress.md /home/vdroners/claude-jobs/wp-d5-fix-r3.progress.md` exited 0. The original, round-one, and round-two progress pairs also matched byte for byte.
