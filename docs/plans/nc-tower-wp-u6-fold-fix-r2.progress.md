# nc-tower-wp-u6-fold-fix-r2 progress

STATUS: DONE. Fixes the verdict rev-nc-tower-wp-u6-fold-fix-r1.r1 (F1, F2, F3).

- F1: dispatchProblems.js reads the delivered `alerts: {read, items}` shape. An unread list names no slice. The bare-array shape is no longer read. Mount tests use the delivered shape.
- F2: offsetless date-times are read as America/Los_Angeles (as collect.py `_pt_epoch` does), not the viewer's zone. The change is in `parseReadAt`, so it also applies to the ages in the Needs you / Landed / Alerts lists. Mount tests cover `free_rescue.at` and `alert.ts` at the 24 h cutoff with the viewer in Los Angeles, UTC and Kolkata.
- F3: pipeline-problems.png re-captured from the merged component. The harness sends API-shaped needs_sarge, landed and alerts (window 1400x1060).

## Proof (Tower worktree)
- `TMPDIR=/media/4TB/tmp npx --no-install vitest run --reporter=dot`: 46 files, 521 tests passed (happy-dom AbortError teardown noise in the output).
- Same with `TZ=Asia/Kolkata`: 46 files, 521 tests passed.
- `git merge-base --is-ancestor main HEAD`: exit 0 (main 93bbbc4; no merge needed).
- `/home/vdroners/claw/tools/bin/gitleaks git . --log-opts=main..HEAD --no-banner --redact=100`: see the job report (run after this commit). This also covers the scan the first progress file lists as blocked.

## Not changed
- Verdict note on the file budget (screenshot harness counted as a test): informational, no change.
