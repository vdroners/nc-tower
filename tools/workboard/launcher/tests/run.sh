#!/bin/bash
# Fixture jobs for every launcher, each in its own temp HOME.
# A missing script or a silent skip fails the suite. Live launcher files
# are hashed before and after; a change fails the suite. Temp dirs are
# left in place (no rm -rf of /tmp).
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
REAL_HOME=${REAL_HOME:-$HOME}
ROOT=$(mktemp -d /tmp/a0-run-sh.XXXXXX)
echo "temp $ROOT"

sha256sum \
  "$REAL_HOME/.local/bin/grokjob" \
  "$REAL_HOME/.local/bin/ccjob" \
  "$REAL_HOME/.local/bin/cursorjob" \
  "$REAL_HOME/.local/bin/joblock.sh" \
  "$REAL_HOME/claw/bin/clawjob" \
  "$REAL_HOME/claude-jobs/launch-fu.sh" \
  "$REAL_HOME/claude-jobs/reviews/chain-w3.sh" \
  > "$ROOT/live-before.sha"

need() {
  [ -f "$1" ] || { echo "MISSING $1" >&2; exit 1; }
}
need "$HERE/failfirst_baseline.sh"
need "$HERE/test_launcher_records.sh"
need "$HERE/test_cc_cursor_records.sh"
need "$HERE/test_clawjob_a0.py"
need "$HERE/test_runrecord.py"
need "$HERE/test-launch-fu-rc.sh"
need "$HERE/test_chain_w3_records.sh"
need "$HERE/test_joblock_release.sh"
need "$HERE/test_joblock_caps.sh"
need "$HERE/test_rev_done.sh"
need "$HERE/../runrecord.py"
need "$HERE/../grokjob"
need "$HERE/../ccjob"
need "$HERE/../cursorjob"
need "$HERE/../clawjob"
need "$HERE/../launch-fu.sh"
need "$HERE/../chain-w3.sh"

echo "=== fail-first against A0-1 baseline ==="
bash "$HERE/failfirst_baseline.sh" | tee "$ROOT/failfirst.txt"
grep -q '^RED=' "$ROOT/failfirst.txt"

echo "=== unittest discover ==="
/usr/bin/python3 -m unittest discover -s "$HERE" >"$ROOT/unittest.txt" 2>&1
tail -n 5 "$ROOT/unittest.txt"

echo "=== grokjob fixture ==="
bash "$HERE/test_launcher_records.sh"

echo "=== ccjob and cursorjob fixtures ==="
bash "$HERE/test_cc_cursor_records.sh"

echo "=== launch-fu FU_FAIL_FAST ==="
bash "$HERE/test-launch-fu-rc.sh"

echo "=== chain-w3 gate with and without VERDICT ==="
bash "$HERE/test_chain_w3_records.sh"

echo "=== joblock_release tests ==="
bash "$HERE/test_joblock_release.sh"
echo "=== joblock caps tests ==="
bash "$HERE/test_joblock_caps.sh"

echo "=== rev-done review-status fixture ==="
bash "$HERE/test_rev_done.sh"

sha256sum \
  "$REAL_HOME/.local/bin/grokjob" \
  "$REAL_HOME/.local/bin/ccjob" \
  "$REAL_HOME/.local/bin/cursorjob" \
  "$REAL_HOME/.local/bin/joblock.sh" \
  "$REAL_HOME/claw/bin/clawjob" \
  "$REAL_HOME/claude-jobs/launch-fu.sh" \
  "$REAL_HOME/claude-jobs/reviews/chain-w3.sh" \
  > "$ROOT/live-after.sha"
cmp "$ROOT/live-before.sha" "$ROOT/live-after.sha"

echo "ALL FIXTURES PASSED"
