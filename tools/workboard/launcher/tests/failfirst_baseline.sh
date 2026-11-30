#!/bin/bash
# Run the new done-claim and fail-fast checks against the A0-1 baseline
# copies (commit efaa7c1). Those copies lack both behaviours, so each check
# is expected to fail. A check that passes on the baseline fails this script
# (the assertion would not be proving a change). Does not call tmux, and
# does not write outside the temp dir. The temp dir is left in place.
set -u
HERE=$(dirname "$(readlink -f "$0")")
REPO=$(readlink -f "$HERE/../../../..")
BASE=efaa7c1
ROOT=$(mktemp -d /tmp/a0-failfirst.XXXXXX)
echo "temp $ROOT"
mkdir -p "$ROOT/base"
git -C "$REPO" show "$BASE:tools/workboard/launcher/grokjob" > "$ROOT/base/grokjob"
git -C "$REPO" show "$BASE:tools/workboard/launcher/clawjob" > "$ROOT/base/clawjob"
chmod 755 "$ROOT/base/grokjob" "$ROOT/base/clawjob"

red=0
green=0
note() { echo "$*" | tee -a "$ROOT/results.txt"; }

check_fail() { # name, condition-command...
  local name=$1
  shift
  if "$@"; then
    green=$((green + 1))
    note "UNEXPECTED PASS $name"
  else
    red=$((red + 1))
    note "RED $name"
  fi
}

# --- done-claim: baseline grokjob foreground, claimed done with no hash ---
dh=$ROOT/donehome
mkdir -p "$dh/.local/bin" "$dh/claude-jobs" "$dh/bin"
cp "$HERE/../joblock.sh" "$dh/.local/bin/joblock.sh"
chmod 755 "$dh/.local/bin/joblock.sh"
cat > "$dh/bin/grok" << 'EOF'
#!/bin/bash
if [ "${1:-}" = mcp ]; then exit 0; fi
printf '%s\n' '{"type":"end","stopReason":"end_turn","num_turns":1,"total_cost_usd":0.01}'
exit 0
EOF
chmod 755 "$dh/bin/grok"
drepo=$ROOT/drepo
mkdir -p "$drepo"
git -C "$drepo" init -q -b main
git -C "$drepo" config user.email t@example.com
git -C "$drepo" config user.name t
echo a > "$drepo/f.txt"
git -C "$drepo" add f.txt
git -C "$drepo" commit -qm init
printf 'Title: Baseline\nWhy: fail first\n' > "$dh/prompt.md"
printf -- '- [x] Claimed — done\n' > "$dh/claude-jobs/a0base.progress.md"
set +e
timeout 40 env \
  HOME="$dh" \
  GROK_BIN="$dh/bin/grok" \
  GROK_INDEX=0 \
  GROK_RTK=0 \
  GROK_FOREGROUND=1 \
  GROK_AUTOCONTINUE=0 \
  PATH="/usr/bin:/bin" \
  bash "$ROOT/base/grokjob" a0base "$dh/prompt.md" "$drepo" \
  >"$ROOT/grok.out" 2>"$ROOT/grok.err"
grc=$?
set -e
note "baseline grokjob exit $grc"
done_line=$(grep ' grok a0base ' "$dh/claude-jobs/done.log" 2>/dev/null | tail -1 || true)
note "baseline done.log <${done_line:-missing}>"
# New behaviour: the done line names the unverified claim, and a run record says so.
check_fail "done.log incomplete_unverified" bash -c '[[ "$1" == *incomplete_unverified* ]]' _ "$done_line"
rec_ok=1
if [ -d "$dh/claude-jobs/runs" ]; then
  if grep -l incomplete_unverified "$dh/claude-jobs/runs/"*.json >/dev/null 2>&1; then
    rec_ok=0
  fi
fi
check_fail "run record incomplete_unverified" test "$rec_ok" -eq 0

# --- fail-fast: baseline clawjob has no --fail-fast switch ---
ff_one() {
  local name=$1 model=$2
  local home=$ROOT/ff-$name
  mkdir -p "$home/.openclaw" "$home/claw/tools/bin" "$home/bin"
  printf '\n' > "$home/.openclaw/.env"
  cat > "$home/claw/tools/bin/gitleaks" << 'EOF'
#!/bin/bash
exit 0
EOF
  chmod 755 "$home/claw/tools/bin/gitleaks"
  cat > "$home/bin/openclaw" << 'EOF'
#!/bin/bash
echo 'Error: 429 Too Many Requests' >&2
exit 1
EOF
  chmod 755 "$home/bin/openclaw"
  set +e
  timeout 25 env \
    HOME="$home" \
    CLAWJOB_OPENCLAW="$home/bin/openclaw" \
    CLAWJOB_DONE_LOG="$home/done.log" \
    CLAWJOB_CLAUDE_NOTIFY_DIR="$home/notify" \
    CLAW_BACKOFF_BASE=1 \
    CLAW_BACKOFF_CAP=1 \
    CLAW_BACKOFF_TOTAL=2 \
    CLAW_429_SLEEP=0 \
    CLAW_WATCH_SEC=0 \
    PATH="/usr/bin:/bin" \
    /usr/bin/python3 "$ROOT/base/clawjob" \
      --name "$name" --prompt "Title: t\nWhy: y\nhello" \
      --model "$model" --floor 0 --claude-notify --timeout 5 --fail-fast \
      >"$home/out" 2>"$home/err"
  local rc=$?
  set -e
  note "baseline clawjob $name exit $rc"
  local log=""
  [ -f "$home/claw-jobs/$name.log" ] && log=$(cat "$home/claw-jobs/$name.log")
  # New behaviour: exit 3 (or 4 for a bad tool call) and one FAIL-FAST line.
  if [ "$rc" -eq 3 ] || [ "$rc" -eq 4 ]; then
    if printf '%s' "$log" | grep -q 'FAIL-FAST:'; then
      return 0
    fi
  fi
  return 1
}

check_fail "fail-fast rate_limit" ff_one ff-rl "zai/glm-4.7-flash"
check_fail "fail-fast timeout" ff_one ff-to "gemini/gemini-3.5-flash-lite"
check_fail "fail-fast bad_tool_call" ff_one ff-bt "nvidia/nvidia/nemotron-3-ultra-550b-a55b"

note "RED=$red PASS=$green"
echo "RED=$red PASS=$green"
[ "$red" -ge 1 ]
[ "$green" -eq 0 ]
