# ALF-51 long jobs mergetest fix, round 1

| Item | Status | Commit |
| --- | --- | --- |
| Remove the jsdom override from the long jobs spec | done | 82fa027 |
| Verify the spec with the repository Vitest configuration | done | 82fa027 |
| Record the verification in both slice progress copies | done | This progress commit |

Known traps: 30 applies. Record full test counts and verify the two slice progress copies match.

## Verification

- Fix commit: `82fa027`. The spec inherits Tower's `happy-dom` configuration.
- Targeted Vitest: 4 passed in 1 file at the two existing viewport widths.
- Both `fasttest` invocations exited 1 with `is not an nc-gcs checkout`. The Tower suites ran directly and matched the prior recorded Tower counts.
- Full Tower Vitest: 240 passed in 16 files. Full sidecar unittest: 167 passed.
- `cmp.sh` on the Tower verification summary reported 16 passed files, `EXIT=0`, and an empty new-failures list. The helper uses an NC GCS baseline, so the prior Tower counts above are the relevant comparison.
- The two slice progress copies were compared with `cmp`.
