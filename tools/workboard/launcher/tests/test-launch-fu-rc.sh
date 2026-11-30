#!/bin/bash
# Exit codes, requeue, and FU_FAIL_FAST for the repo copy of launch-fu.sh.
# Adapted from ~/claude-jobs/test-launch-fu-rc.sh. Uses FU_* overrides and a
# stub clawjob. Does not touch the live repo, the live lock, or fu-queue.
# The temp dir from mktemp is left in place (no rm -rf of /tmp).
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
LAUNCH=${LAUNCH:-$HERE/../launch-fu.sh}
ROOT=$(mktemp -d /tmp/launch-fu-rc-test.XXXXXX)
echo "temp $ROOT"
export HOME="$ROOT/home"
mkdir -p "$HOME"
export FU_JOBS="$ROOT/jobs" FU_REPO="$ROOT/repo" FU_CLAWJOB="$ROOT/stub-clawjob" FU_LOCK="$ROOT/claw.lock" \
       FU_PREFIX=testrc FU_REQUEUE_WAIT=0 FU_SLOT_WAIT=0 FU_REQUEUE_MAX=3 FU_BUILDERS=0
mkdir -p "$FU_JOBS/plans" "$FU_REPO" "$ROOT/calls"
git -C "$FU_REPO" init -q
git -C "$FU_REPO" checkout -q -b main 2>/dev/null || git -C "$FU_REPO" symbolic-ref HEAD refs/heads/main
git -C "$FU_REPO" -c user.name=t -c user.email=t@t config core.abbrev 9
echo test > "$FU_REPO/README"
git -C "$FU_REPO" add README
git -C "$FU_REPO" -c user.name=t -c user.email=t@t commit -qm 'init'
printf 'cut from main `11747ad16`\nBase: main `11747ad16`\n' > "$FU_JOBS/plans/CLAWPROMPT_testrc-1-exitrc.md"
touch "$FU_LOCK"

cat > "$FU_CLAWJOB" << 'STUB'
#!/bin/bash
STATE_DIR=${STUB_DIR:?}
echo "$*" >> "$STATE_DIR/invocations"
n=$(wc -l < "$STATE_DIR/invocations")
code=$(sed -n "${n}p" "$STATE_DIR/codes" 2>/dev/null || true)
[ -n "$code" ] || code=0
exit "$code"
STUB
chmod +x "$FU_CLAWJOB"
export STUB_DIR="$ROOT"

reset_case() {
  local wt="$FU_REPO/.claude/worktrees/testrc-1-exitrc"
  if [ -d "$wt" ]; then
    git -C "$FU_REPO" worktree remove --force "$wt"
  fi
  git -C "$FU_REPO" worktree prune >/dev/null 2>&1 || true
  git -C "$FU_REPO" branch -D fix/testrc-1-exitrc >/dev/null 2>&1 || true
  rm -f "$FU_JOBS/launch-testrc-1-exitrc.log" "$ROOT/invocations"
  : > "$ROOT/invocations"
}

run_case() {
  local name="$1" codes="$2" expect="$3" expect_inv="$4"
  reset_case
  printf '%s\n' $codes > "$ROOT/codes"
  set +e
  FU_PREFIX=testrc bash "$LAUNCH" 1 exitrc </dev/null
  rc=$?
  set -e
  inv=$(wc -l < "$ROOT/invocations")
  if [ "$rc" -ne "$expect" ] || [ "$inv" -ne "$expect_inv" ]; then
    echo "FAIL $name: exit=$rc expected=$expect invocations=$inv expected=$expect_inv"
    echo "--- launch log ---"
    cat "$FU_JOBS/launch-testrc-1-exitrc.log" 2>/dev/null || true
    echo "--- invocations ---"
    cat "$ROOT/invocations"
    return 1
  fi
  if grep -q -- '--fail-fast' "$ROOT/invocations"; then
    echo "FAIL $name: default launch passed --fail-fast"
    return 1
  fi
  echo "OK $name: exit=$rc invocations=$inv"
  if [ "$name" = "requeue-then-ok" ]; then
    grep -q -- "--resume" "$ROOT/invocations" || { echo "FAIL $name: second call missing --resume"; return 1; }
    test "$(grep -c -- '--requeue-ok' "$ROOT/invocations")" -eq 2 || { echo "FAIL $name: expected 2 --requeue-ok"; cat "$ROOT/invocations"; return 1; }
  fi
  if [ "$name" = "requeue-exhausted" ]; then
    test "$(grep -c -- '--requeue-ok' "$ROOT/invocations")" -eq 3 || { echo "FAIL $name: expected 3 --requeue-ok of 4"; cat "$ROOT/invocations"; return 1; }
    tail -1 "$ROOT/invocations" | grep -q -- "--resume" || { echo "FAIL $name: last call missing --resume"; return 1; }
    tail -1 "$ROOT/invocations" | grep -q -- "--requeue-ok" && { echo "FAIL $name: last call should omit --requeue-ok"; return 1; }
  fi
  return 0
}

run_fail_fast() {
  local name="$1" codes="$2" expect="$3"
  reset_case
  printf '%s\n' $codes > "$ROOT/codes"
  set +e
  FU_FAIL_FAST=1 FU_PREFIX=testrc bash "$LAUNCH" 1 exitrc </dev/null
  rc=$?
  set -e
  inv=$(wc -l < "$ROOT/invocations")
  if [ "$rc" -ne "$expect" ] || [ "$inv" -ne 1 ]; then
    echo "FAIL $name: exit=$rc expected=$expect invocations=$inv expected=1"
    cat "$ROOT/invocations" 2>/dev/null || true
    cat "$FU_JOBS/launch-testrc-1-exitrc.log" 2>/dev/null || true
    return 1
  fi
  grep -q -- '--fail-fast' "$ROOT/invocations" || { echo "FAIL $name: missing --fail-fast"; return 1; }
  if grep -q -- '--requeue-ok' "$ROOT/invocations"; then
    echo "FAIL $name: fail-fast still passed --requeue-ok"
    return 1
  fi
  echo "OK $name: exit=$rc invocations=1 --fail-fast, no --requeue-ok"
  return 0
}

fail=0
run_case fail-rc1 "1" 1 1 || fail=1
run_case ok-rc0 "0" 0 1 || fail=1
run_case requeue-then-ok "5 0" 0 2 || fail=1
run_case requeue-exhausted "5 5 5 5" 5 4 || fail=1
run_fail_fast fail-fast-exit5 "5" 5 || fail=1
run_fail_fast fail-fast-exit3 "3" 3 || fail=1
run_fail_fast fail-fast-ok "0" 0 || fail=1

QLOG="$ROOT/q.log"
: > "$QLOG"
stub_launch="$ROOT/stub-launch"
cat > "$stub_launch" << 'L'
#!/bin/bash
case $2 in
  failjob) exit 7 ;;
  okjob) exit 0 ;;
  *) exit 0 ;;
esac
L
chmod +x "$stub_launch"
set +e
{
  while read -r envs n slug vue; do
    [ -n "$n" ] || continue
    echo "START $n $slug"
    env $envs bash "$stub_launch" $n $slug $vue </dev/null; rc=$?
    echo "END $n $slug rc=$rc"
  done <<'Q'
FOO=1 1 failjob
FOO=1 2 okjob
Q
  echo "QUEUE_DONE"
} > "$QLOG" 2>&1
set -e
if ! grep -q "END 1 failjob rc=7" "$QLOG" || ! grep -q "END 2 okjob rc=0" "$QLOG" || ! grep -q "QUEUE_DONE" "$QLOG"; then
  echo "FAIL queue-continues:"
  cat "$QLOG"
  fail=1
else
  echo "OK queue-continues: failed job rc=7 then next job ran and queue finished"
fi

if [ "$fail" -eq 0 ]; then
  echo "ALL TESTS PASSED"
  exit 0
fi
echo "SOME TESTS FAILED"
exit 1
