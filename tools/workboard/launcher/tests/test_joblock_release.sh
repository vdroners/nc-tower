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
  grep -Eq 'joblock_release (\\\$lock|\$lock) \\\$\\\$' "$HERE/../cursorjob" || return 1
  grep -Fq 'joblock_release \$lock \$\$' "$HERE/../ccjob" || return 1
  ! grep -Eq 'rm[[:space:]]+-f[^;|&]*\\?\$lock' \
    "$HERE/../grokjob" "$HERE/../cursorjob" "$HERE/../ccjob"
}

# A held flock must not look like a successful release while the lock file remains.
test_flock_failure() {
  local lock="$ROOT/busy.lock" holder rc=0
  make_lock "$lock" 12345
  (
    flock -w 2 9 || exit 1
    sleep 8
  ) 9>>"$lock.flock" &
  holder=$!
  sleep 0.3
  JOBLOCK_RELEASE_WAIT=1 JOBLOCK_RELEASE_TRIES=2 \
    joblock_release "$lock" 12345 2>"$ROOT/busy.err" || rc=$?
  kill "$holder" 2>/dev/null || true
  wait "$holder" 2>/dev/null || true
  [ "$rc" -ne 0 ] || return 1
  [ -f "$lock" ] && [ -f "$lock.name" ] && [ -f "$lock.dir" ]
}

# The pane may exec bash after a real release. The lock file must already be gone.
test_exec_bash() {
  local lock="$ROOT/pane.lock" script="$ROOT/inner.sh" pidfile="$ROOT/pane.pid" i pane
  make_lock "$lock" 1
  cat > "$script" <<EOF
#!/bin/bash
lock=$(printf '%q' "$lock")
# shellcheck disable=SC1090
. $(printf '%q' "$HERE/../joblock.sh")
echo \$\$ > "\$lock"
echo test:name > "\$lock.name"
printf '/test/dir\n' > "\$lock.dir"
joblock_release "\$lock" "\$\$" || exit 1
echo \$\$ > $(printf '%q' "$pidfile")
exec bash -c 'exec sleep 30'
EOF
  bash "$script" &
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 25 30 35 40; do
    [ -s "$pidfile" ] && [ ! -e "$lock" ] && break
    sleep 0.1
  done
  [ ! -e "$lock" ] && [ ! -e "$lock.name" ] && [ ! -e "$lock.dir" ] || return 1
  pane=$(cat "$pidfile")
  kill -0 "$pane" 2>/dev/null || return 1
  kill "$pane" 2>/dev/null || true
  wait "$pane" 2>/dev/null || true
}

# A killed pane releases only while its pid is still the one in the lock.
test_killed_pane() {
  local lock="$ROOT/kill.lock" script="$ROOT/kill.sh" pid
  make_lock "$lock" 1
  cat > "$script" <<EOF
#!/bin/bash
lock=$(printf '%q' "$lock")
# shellcheck disable=SC1090
. $(printf '%q' "$HERE/../joblock.sh")
echo \$\$ > "\$lock"
trap 'joblock_release "\$lock" "\$\$" || true; exit 129' HUP INT TERM
while :; do read -t 30 _ || true; done
EOF
  bash "$script" &
  pid=$!
  sleep 0.3
  kill -TERM "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  [ ! -e "$lock" ] && [ ! -e "$lock.name" ] && [ ! -e "$lock.dir" ] || return 1

  lock="$ROOT/kill-other.lock"
  script="$ROOT/kill-other.sh"
  make_lock "$lock" 99999
  cat > "$script" <<EOF
#!/bin/bash
lock=$(printf '%q' "$lock")
# shellcheck disable=SC1090
. $(printf '%q' "$HERE/../joblock.sh")
trap 'joblock_release "\$lock" "\$\$" || true; exit 129' HUP INT TERM
while :; do read -t 30 _ || true; done
EOF
  bash "$script" &
  pid=$!
  sleep 0.3
  kill -TERM "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  [ -f "$lock" ] && [ -f "$lock.name" ] && [ -f "$lock.dir" ]
}

failed=0
for case_name in own_pid other_pid missing_lock concurrent launcher_call_sites flock_failure exec_bash killed_pane; do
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
