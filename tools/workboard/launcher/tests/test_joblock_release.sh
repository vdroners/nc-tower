#!/bin/bash
# Ownership and concurrency checks for joblock_release; uses only a temp dir.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/joblock-release.XXXXXX")
echo "temp $ROOT"
. "$HERE/../joblock.sh"

make_lock() {
  printf '%s\n' "$2" > "$1"
  printf 'test:name\n' > "$1.name"
  printf '/test/dir\n' > "$1.dir"
}

test_own_pid() {
  local lock="$ROOT/own.lock"
  make_lock "$lock" '12345 second-token'
  joblock_release "$lock" 12345
  [ ! -e "$lock" ] && [ ! -e "$lock.name" ] && [ ! -e "$lock.dir" ]
}

test_other_pid() {
  local lock="$ROOT/other.lock" err="$ROOT/other.err"
  make_lock "$lock" '99999 12345'
  joblock_release "$lock" 12345 2>"$err"
  [ -f "$lock" ] && [ -f "$lock.name" ] && [ -f "$lock.dir" ] || return 1
  grep -Fxq "joblock_release: $lock owned by 99999; kept" "$err"
}

test_missing_lock() {
  local lock="$ROOT/missing.lock" err="$ROOT/missing.err"
  printf 'test:name\n' > "$lock.name"
  printf '/test/dir\n' > "$lock.dir"
  joblock_release "$lock" 12345 2>"$err"
  [ ! -s "$err" ] && [ -f "$lock.name" ] && [ -f "$lock.dir" ]
}

test_concurrent() {
  local lock="$ROOT/concurrent.lock"
  make_lock "$lock" 11111
  joblock_release "$lock" 22222 2>"$ROOT/nonowner.err" & local other=$!
  joblock_release "$lock" 11111 2>"$ROOT/owner.err" & local owner=$!
  wait "$other" && wait "$owner" || return 1
  [ ! -e "$lock" ] && [ ! -e "$lock.name" ] && [ ! -e "$lock.dir" ] || return 1
  [ ! -s "$ROOT/owner.err" ]
}

test_launcher_call_sites() {
  grep -Fq 'joblock_release "$lock" "$$"' "$HERE/../grokjob" || return 1
  grep -Fq 'joblock_release \$lock \$\$' "$HERE/../cursorjob" || return 1
  grep -Fq 'joblock_release \$lock \$\$' "$HERE/../ccjob" || return 1
  ! grep -Eq 'rm[[:space:]]+-f[^;|&]*\\?\$lock' \
    "$HERE/../grokjob" "$HERE/../cursorjob" "$HERE/../ccjob"
}

failed=0
for case_name in own_pid other_pid missing_lock concurrent launcher_call_sites; do
  if "test_$case_name"; then
    echo "PASS: $case_name"
  else
    echo "FAIL: $case_name" >&2
    failed=1
  fi
done
if [ "$failed" -ne 0 ]; then
  echo "FAIL: joblock_release" >&2
  exit 1
fi
echo "PASS: joblock_release"
