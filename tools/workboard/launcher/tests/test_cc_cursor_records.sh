#!/bin/bash
# One foreground fixture each for the repo ccjob and cursorjob.
# Temp HOME, fake agent binaries, no tmux. The temp dir is left in place.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
ROOT_LAUNCH=$(dirname "$HERE")
PY=/usr/bin/python3
home=$(mktemp -d /tmp/rr-cccur.XXXXXX)
echo "temp $home"
export HOME="$home"
# The live claude family cap is 0 until Thu Dec 3; the ccjob fixture needs one slot.
export JOB_MAX_CLAUDE=1
mkdir -p "$HOME/.local/bin" "$HOME/claude-jobs" "$HOME/bin"
cp "$ROOT_LAUNCH/joblock.sh" "$HOME/.local/bin/joblock.sh"
chmod 755 "$HOME/.local/bin/joblock.sh"
# ccjob resolves a Claude profile and runs the in-job guard before it starts. Give it the repo copies,
# pin profile 1 with its hold over, and seed a fresh cached usage reading so ccprofile.py never runs the
# real claude binary or touches the network. Nothing here reads a credential.
cp "$ROOT_LAUNCH/ccprofile.py" "$HOME/.local/bin/ccprofile.py"
cp "$ROOT_LAUNCH/ccguard.py" "$HOME/.local/bin/ccguard.py"
cp "$ROOT_LAUNCH/overage_approval.py" "$HOME/.local/bin/overage_approval.py"
cp "$ROOT_LAUNCH/ccusage.py" "$HOME/.local/bin/ccusage.py"
chmod 755 "$HOME/.local/bin/ccprofile.py" "$HOME/.local/bin/ccguard.py" "$HOME/.local/bin/ccusage.py"
export CC_PROFILE=1 CC_PROFILE1_HOLD_UNTIL=2000-01-01
mkdir -p "$HOME/claude-jobs/queue"
printf '%s\n' '{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","unifiedWindows":{"five_hour":{"utilization":0.1,"status":"allowed","resetsAt":"2099-01-01T00:00:00Z"},"seven_day":{"utilization":0.1,"status":"allowed"}}}}' > "$HOME/claude-jobs/queue/usage-probe-p1.log"

repo=$(mktemp -d /tmp/rr-cccur-repo.XXXXXX)
git -C "$repo" init -q -b main
git -C "$repo" config user.email t@example.com
git -C "$repo" config user.name t
echo a > "$repo/f.txt"
git -C "$repo" add f.txt
git -C "$repo" -c commit.gpgsign=false commit -qm one
sha=$(git -C "$repo" rev-parse HEAD)

cat > "$HOME/bin/claude" << 'EOF'
#!/bin/bash
# The synced live ccprofile.py (WP-S2 baseline) runs a fresh probe for CC_PROFILE=1, so the fake
# binary also answers with a low usage reading (no network, no credential).
printf '%s\n' '{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","unifiedWindows":{"five_hour":{"utilization":0.1,"status":"allowed","resetsAt":4070908800},"seven_day":{"utilization":0.1,"status":"allowed"}}}}'
printf '%s\n' '{"type":"result","is_error":false,"total_cost_usd":0.5,"usage":{"input_tokens":3,"output_tokens":4}}'
exit 0
EOF
cat > "$HOME/bin/cursor-agent" << 'EOF'
#!/bin/bash
printf '%s\n' '{"type":"result","is_error":false,"usage":{"inputTokens":5,"outputTokens":6,"cacheReadTokens":7,"cacheWriteTokens":8}}'
exit 0
EOF
chmod 755 "$HOME/bin/claude" "$HOME/bin/cursor-agent"

printf 'Title: Cc fixture\nWhy: prove the record\n' > "$HOME/cc-prompt.md"
printf -- '- [x] Claimed — done\n' > "$HOME/claude-jobs/a0cc.progress.md"
CC_BIN="$HOME/bin/claude" CC_FOREGROUND=1 CC_INDEX=0 CC_RTK=0 \
  bash "$ROOT_LAUNCH/ccjob" a0cc "$HOME/cc-prompt.md" "$repo" >"$home/cc.out" 2>"$home/cc.err"
grep -q 'started slot' "$home/cc.out"
cc_line=$(grep ' cc a0cc ' "$HOME/claude-jobs/done.log" | tail -1)
case "$cc_line" in
  *' status=incomplete_unverified unverified='*) ;;
  *) echo "cc done.log <$cc_line>" >&2; exit 1 ;;
esac
cc_rec=$("$PY" -c '
import glob, json, os, sys
for path in glob.glob(os.path.join(sys.argv[1], "*.json")):
    d=json.load(open(path))
    if d.get("item")=="a0cc":
        assert d["status"]=="incomplete_unverified", d["status"]
        assert d["builder"]=="claude"
        assert d["checklist"]["claimed_unverified"]>=1
        print("yes")
' "$HOME/claude-jobs/runs")
[ "$cc_rec" = yes ]

# WP-S2 fix r1: the Cursor overage gate fails closed without a fresh pool reading, so seed one
# under 100% in the temp HOME (no approval file; the gate answers cursor_overage=off).
printf '{"pct": 10, "as_of_epoch": %s}\n' "$(date +%s)" > "$HOME/claude-jobs/queue/cursor-pool.json"
printf 'Title: Cursor fixture\nWhy: prove the record\n' > "$HOME/cur-prompt.md"
printf -- '- [x] One — done — %s\n' "$sha" > "$HOME/claude-jobs/a0cur.progress.md"
CURSOR_BIN="$HOME/bin/cursor-agent" CURSOR_FOREGROUND=1 CURSOR_RTK=0 \
  bash "$ROOT_LAUNCH/cursorjob" a0cur "$HOME/cur-prompt.md" "$repo" >"$home/cur.out" 2>"$home/cur.err"
grep -q 'started slot' "$home/cur.out"
cur_line=$(grep ' cursor a0cur ' "$HOME/claude-jobs/done.log" | tail -1)
case "$cur_line" in
  *unverified*) echo "cursor done.log unverified <$cur_line>" >&2; exit 1 ;;
esac
case "$cur_line" in
  *'status='*) echo "cursor done.log gained a status field <$cur_line>" >&2; exit 1 ;;
esac
cur_rec=$("$PY" -c '
import glob, json, os, sys
for path in glob.glob(os.path.join(sys.argv[1], "*.json")):
    d=json.load(open(path))
    if d.get("item")=="a0cur":
        assert d["status"]=="ok", d["status"]
        assert d["builder"]=="cursor"
        assert "cost_usd" not in d
        assert d["tokens"]["cursor"]["in"]==5
        assert d["tokens"]["cursor"]["cache_write"]==8
        assert d["checklist"]["verified"]==1
        print("yes")
' "$HOME/claude-jobs/runs")
[ "$cur_rec" = yes ]
echo "cc+cursor fixtures passed"
