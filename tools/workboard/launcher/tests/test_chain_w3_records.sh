#!/bin/bash
# Gate and merge-test run records for the repo copy of chain-w3.sh.
# Temp HOME, temp reviews, fake review tools. Does not call the live
# launchers and does not write outside the temp dir. The temp dir is left
# in place (no rm -rf of /tmp).
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
CHAIN=${CHAIN:-$HERE/../chain-w3.sh}
REAL_HOME=${REAL_HOME:-$HOME}
ROOT=$(mktemp -d /tmp/chain-w3-a0.XXXXXX)
echo "temp $ROOT"
JOB=a0w3rec
BR=feat/a0w3rec

sha256sum \
  "$REAL_HOME/.local/bin/grokjob" \
  "$REAL_HOME/.local/bin/ccjob" \
  "$REAL_HOME/.local/bin/cursorjob" \
  "$REAL_HOME/.local/bin/joblock.sh" \
  "$REAL_HOME/claw/bin/clawjob" \
  "$REAL_HOME/claude-jobs/launch-fu.sh" \
  "$REAL_HOME/claude-jobs/reviews/chain-w3.sh" \
  > "$ROOT/live-before.sha"

fail() {
  echo "FAIL: $*" >&2
  if [ -n "${LOG:-}" ] && [ -f "$LOG" ]; then
    echo "---- chain log ----" >&2
    tail -n 50 "$LOG" >&2
  fi
  exit 1
}

plant_tools() {
  local rv=$1 nd=$2 bin=$3
  mkdir -p "$rv" "$nd" "$bin" "$rv/baseline"
  cat > "$rv/mkrev.py" << 'PY'
import sys
job, tag = sys.argv[1], sys.argv[5]
with open("PROMPT_rev%s-%s.md" % (tag, job), "w", encoding="utf-8") as handle:
    handle.write("synthetic review prompt\n")
PY
  cat > "$rv/enqueue-review-w3.py" << 'PY'
import os, sys, time
time.sleep(0.05)
name = sys.argv[1]
job = os.environ["A0_JOB"]
rest = name[3:] if name.startswith("rev") else name
suffix = "-" + job
tag = rest[:-len(suffix)] if rest.endswith(suffix) else "c1"
nd = os.environ["CHAIN_NOTIFY"]
rv = os.environ["CHAIN_REVIEWS"]
with open(os.path.join(nd, name + ".md"), "w", encoding="utf-8") as handle:
    handle.write("- Status: ok\n")
if os.environ.get("A0_VERDICT") == "pass":
    with open(os.path.join(rv, "%s.%s.md" % (job, tag)), "w", encoding="utf-8") as handle:
        handle.write("VERDICT: PASS\n")
print("queued " + name)
PY
  cat > "$rv/chain-notify.py" << 'PY'
import os, sys
nd = os.environ["CHAIN_NOTIFY"]
name, kind, msg = sys.argv[1], sys.argv[2], sys.argv[3]
with open(os.path.join(nd, name + ".md"), "w", encoding="utf-8") as handle:
    handle.write(kind + "\n" + msg + "\n")
PY
  cat > "$rv/gwdiff.py" << 'PY'
print("NEW gateway test failures vs baseline: 0")
PY
  cat > "$rv/cmp.sh" << 'SH'
#!/bin/bash
echo "new failures vs baseline:"
echo "baseline failures now passing:"
SH
  cat > "$rv/gwfull.sh" << 'SH'
#!/bin/bash
printf 'gw\n' > "$2"
printf '\n' > "$2.failed"
SH
  cat > "$bin/fasttest" << 'SH'
#!/bin/bash
echo fasttest
exit 0
SH
  cat > "$bin/jobqueue" << 'SH'
#!/bin/bash
exit 0
SH
  chmod +x "$bin/fasttest" "$bin/jobqueue"
}

make_repo() {
  local repo=$1
  git -C "$repo" init -q
  git -C "$repo" checkout -q -b main
  git -C "$repo" config user.email t@example.com
  git -C "$repo" config user.name t
  echo base > "$repo/README"
  git -C "$repo" add README
  git -C "$repo" commit -qm init
  git -C "$repo" checkout -q -b "$BR"
  echo slice > "$repo/SLICE"
  git -C "$repo" add SLICE
  git -C "$repo" commit -qm slice
  git -C "$repo" checkout -q main
  mkdir -p "$repo/.claude/worktrees"
  git -C "$repo" worktree add -q "$repo/.claude/worktrees/$JOB" "$BR"
}

records() {
  python3 - "$1" << 'PY'
import json, os, sys
runs = sys.argv[1]
rows = []
for name in sorted(os.listdir(runs)):
    if not name.endswith(".json"):
        continue
    with open(os.path.join(runs, name), encoding="utf-8") as handle:
        rows.append(json.load(handle))
print(len(rows))
for row in rows:
    reason = row.get("reason") or {}
    print("|".join([
        str(row.get("kind", "")),
        str(row.get("status", "")),
        str(row.get("builder", "")),
        str(row.get("model", "")),
        str(row.get("provider", "")),
        str(reason.get("category", "")),
        str(reason.get("detail", "")),
        str(reason.get("note", "")),
        "ended" if row.get("ended_at") else "noend",
        str(row.get("item", "")),
    ]))
PY
}

run_case() {
  local verdict=$1
  local case_dir=$ROOT/$verdict
  local repo=$case_dir/repo rv=$case_dir/reviews nd=$case_dir/notify
  local runs=$case_dir/runs home=$case_dir/home bin=$case_dir/bin
  mkdir -p "$repo" "$home"
  plant_tools "$rv" "$nd" "$bin"
  make_repo "$repo"
  printf '%s\n' '{"jobs":[{"name":"a0w3rec","builder":"openclaw","model":"chain","type":"feature"}]}' > "$case_dir/queue.json"
  LOG=$rv/chain-$JOB.log
  set +e
  env -u NJ \
    HOME="$home" \
    RUNS_DIR="$runs" \
    A0_JOB="$JOB" \
    A0_VERDICT="$verdict" \
    SKIP_BUILD=1 \
    BASE=auto \
    CHAIN_REVIEWS="$rv" \
    CHAIN_NOTIFY="$nd" \
    CHAIN_REPO="$repo" \
    CHAIN_QUEUE="$case_dir/queue.json" \
    CHAIN_JOBQUEUE="$bin/jobqueue" \
    CHAIN_GROKJOB="$bin/grokjob-must-not-run" \
    CHAIN_CURSORJOB="$bin/cursorjob-must-not-run" \
    CHAIN_FASTTEST="$bin/fasttest" \
    CHAIN_MC="$case_dir/mc" \
    CHAIN_POLL_SLEEP=0 \
    CHAIN_SETTLE_SLEEP=0 \
    CHAIN_BUILDER_SLEEP=0 \
    CHAIN_RUNRECORD="$HERE/../runrecord.py" \
    CHAIN_PYTHON=/usr/bin/python3 \
    PATH="/usr/bin:/bin" \
    bash "$CHAIN" "$JOB" "$BR" cs "OpenClaw coder"
  CASE_RC=$?
  set -e
  LOG=$rv/chain-$JOB.log
}

bash -n "$CHAIN"

run_case pass
[ "$CASE_RC" -eq 0 ] || fail "pass case exit $CASE_RC"
grep -q 'runrecord: .* failed' "$LOG" && fail "pass case runrecord warning"
pass_rows=$(records "$ROOT/pass/runs")
printf '%s\n' "$pass_rows" > "$ROOT/pass/rows.txt"
echo "pass rows:"
printf '%s\n' "$pass_rows"
[ "$(printf '%s\n' "$pass_rows" | head -n 1)" = 2 ] || fail "pass case expected 2 records"
printf '%s\n' "$pass_rows" | grep -qx 'gate|ok|claude|sonnet|anthropic||||ended|a0w3rec' || fail "pass gate record"
printf '%s\n' "$pass_rows" | grep -qx 'merge_test|ok|openclaw||||||ended|a0w3rec' || fail "pass merge record"
grep -q 'VERDICT:' "$ROOT/pass/reviews/$JOB.c1.md" || fail "pass verdict file missing"
grep -qx 'VERDICT: PASS' "$ROOT/pass/reviews/$JOB.merge_test.md" || fail "merge verdict file"
grep -q merge_test_done "$ROOT/pass/notify/chain-$JOB.md" || fail "merge notify"
[ ! -e "$ROOT/pass/bin/grokjob-must-not-run" ] || fail "grokjob was created"
[ ! -x "$ROOT/pass/bin/grokjob-must-not-run" ] || fail "grokjob ran"

run_case none
[ "$CASE_RC" -eq 3 ] || fail "none case exit $CASE_RC"
grep -q 'runrecord: .* failed' "$LOG" && fail "none case runrecord warning"
grep -q 'gate ran, no record' "$LOG" || fail "none case missing no-record line"
none_rows=$(records "$ROOT/none/runs")
printf '%s\n' "$none_rows" > "$ROOT/none/rows.txt"
echo "none rows:"
printf '%s\n' "$none_rows"
[ "$(printf '%s\n' "$none_rows" | head -n 1)" = 2 ] || fail "none case expected 2 records"
printf '%s\n' "$none_rows" | grep -qx 'gate|failed|claude|sonnet|anthropic|harness|launcher|gate ran, no record|ended|a0w3rec' || fail "none first gate"
printf '%s\n' "$none_rows" | grep -qx 'gate|failed|claude|opus|anthropic|harness|launcher|gate ran, no record|ended|a0w3rec' || fail "none retry gate"
printf '%s\n' "$none_rows" | grep -q '^merge_test|' && fail "none case started a merge record"
[ ! -e "$ROOT/none/reviews/$JOB.merge_test.md" ] || fail "none case wrote a merge verdict"
grep -q review_fix_needed "$ROOT/none/notify/chain-$JOB.md" || fail "none notify"

sha256sum \
  "$REAL_HOME/.local/bin/grokjob" \
  "$REAL_HOME/.local/bin/ccjob" \
  "$REAL_HOME/.local/bin/cursorjob" \
  "$REAL_HOME/.local/bin/joblock.sh" \
  "$REAL_HOME/claw/bin/clawjob" \
  "$REAL_HOME/claude-jobs/launch-fu.sh" \
  "$REAL_HOME/claude-jobs/reviews/chain-w3.sh" \
  > "$ROOT/live-after.sha"
cmp "$ROOT/live-before.sha" "$ROOT/live-after.sha" || fail "a live launcher file changed"

echo ALL TESTS PASSED
