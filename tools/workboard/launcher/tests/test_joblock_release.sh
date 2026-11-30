#!/bin/bash
# test_joblock_release.sh : tests for joblock_release function
# Temp dir only, set -euo pipefail, prints PASS/FAIL lines and exits non-zero on failure.
set -euo pipefail

HERE=$(dirname "$(readlink -f "$0")")
JOBDIR=$(mktemp -d "$HERE/../.openclaw/tmp/joblock-release.XXXXXX")
export JOBLOCK_DIR="$JOBDIR"
echo "temp $JOBDIR"

# Source the library
. "$HERE/../joblock.sh"

# Helper: run a test case
run_test() {
  local name=$1
  shift
  echo "=== $name ==="
  if "$@"; then
    echo "PASS: $name"
    return 0
  else
    echo "FAIL: $name" >&2
    return 1
  fi
}

# Test 1: own pid -> all three files removed
test_own_pid() {
  local lock="$JOBDIR/.lock"
  mkdir -p "$JOBDIR"
  echo "12345" > "$lock"
  echo "test:name" > "$lock.name"
  echo "/some/dir" > "$lock.dir"
  touch "$lock.flock"

  joblock_release "$lock" "12345"

  [ ! -f "$lock" ] && [ ! -f "$lock.name" ] && [ ! -f "$lock.dir" ]
}

# Test 2: other pid -> all kept + stderr message
test_other_pid() {
  local lock="$JOBDIR/.lock.s2"
  mkdir -p "$JOBDIR"
  echo "99999" > "$lock"
  echo "test:name" > "$lock.name"
  echo "/some/dir" > "$lock.dir"
  touch "$lock.flock"

  out=$(joblock_release "$lock" "12345" 2>&1)
  local rc=$?

  [ -f "$lock" ] && [ -f "$lock.name" ] && [ -f "$lock.dir" ] || return 1
  echo "$out" | grep -q "joblock_release: $lock owned by 99999; kept"
  [ $rc -eq 0 ]
}

# Test 3: missing lock -> no error
test_missing_lock() {
  local lock="$JOBDIR/.lock.s3"
  # lock does not exist

  out=$(joblock_release "$lock" "12345" 2>&1)
  local rc=$?

  [ $rc -eq 0 ]
  [ -z "$out" ]
}

# Test 4: two concurrent releases (one owner, one not) -> owner's files removed, no error
test_concurrent() {
  local lock="$JOBDIR/.lock.s4"
  mkdir -p "$JOBDIR"
  echo "11111" > "$lock"
  echo "test:name" > "$lock.name"
  echo "/some/dir" > "$lock.dir"
  touch "$lock.flock"

  # Simulate two concurrent releases by running them in background
  # Owner first (should succeed)
  joblock_release "$lock" "11111" &
  local p1=$!
  # Non-owner (should keep files)
  # But lock is already gone, so this should just return 0
  joblock_release "$lock" "22222" &
  local p2=$!

  wait $p1
  wait $p2

  # Files should be removed since owner released
  [ ! -f "$lock" ] && [ ! -f "$lock.name" ] && [ ! -f "$lock.dir" ]
}

# Test 5: check that each launcher calls joblock_release and no longer contains unconditional rm -f of the lock
test_launcher_call_sites() {
  local ok=1

  # grokjob
  if ! grep -q 'joblock_release "\$lock" "\$\$"' "$HERE/../grokjob"; then
    echo "grokjob missing joblock_release call" >&2
    ok=0
  fi
  if grep -q 'rm -f "\$lock" "\${lock}.name" "\${lock}.dir"' "$HERE/../grokjob"; then
    echo "grokjob still has unconditional rm -f" >&2
    ok=0
  fi

  # cursorjob (has joblock_release \$lock \$\$ with single escaping)
  if ! grep -q 'joblock_release \\\$lock \\\$\\\$' "$HERE/../cursorjob"; then
    echo "cursorjob missing joblock_release call" >&2
    ok=0
  fi
  if grep -q 'rm -f \\\$lock \\\$lock.name \\\$lock.dir' "$HERE/../cursorjob"; then
    echo "cursorjob still has unconditional rm -f" >&2
    ok=0
  fi

  # ccjob (has joblock_release \$lock \$\$ with single escaping)
  if ! grep -q 'joblock_release \\\$lock \\\$\\\$' "$HERE/../ccjob"; then
    echo "ccjob missing joblock_release call" >&2
    ok=0
  fi
  if grep -q 'rm -f \\$lock \\$lock.name \\$lock.dir' "$HERE/../ccjob"; then
    echo "ccjob still has unconditional rm -f" >&2
    ok=0
  fi

  [ $ok -eq 1 ]
}

# Run all tests
failed=0
run_test "own pid removes files" test_own_pid || failed=1
run_test "other pid keeps files" test_other_pid || failed=1
run_test "missing lock no error" test_missing_lock || failed=1
run_test "concurrent releases" test_concurrent || failed=1
run_test "launcher call sites" test_launcher_call_sites || failed=1

if [ $failed -eq 0 ]; then
  echo "ALL TESTS PASSED"
  exit 0
else
  echo "SOME TESTS FAILED" >&2
  exit 1
fi