#!/bin/bash
# Fixture tests for launcher run records. Synthetic logs only.
# A skip (missing tool, missing repo) is a failure.
set -u
ROOT=$(dirname "$(dirname "$(readlink -f "$0")")")
HOOK="$ROOT/runrecord_hook.sh"
PY=/usr/bin/python3
pass=0
fail=0
ok() { pass=$((pass + 1)); }
bad() { echo "FAIL: $1"; fail=$((fail + 1)); }

home=$(mktemp -d "${TMPDIR:-/tmp}/rr-launch.XXXXXX")
export HOME="$home"
export JOBS_DIR="$home/claude-jobs"
export RUNS_DIR="$home/claude-jobs/runs"
mkdir -p "$HOME/.local/bin" "$JOBS_DIR" "$RUNS_DIR"
cp "$ROOT/joblock.sh" "$HOME/.local/bin/joblock.sh"
chmod 755 "$HOME/.local/bin/joblock.sh" "$HOOK"

repo=$(mktemp -d "${TMPDIR:-/tmp}/rr-repo.XXXXXX")
git -C "$repo" init -b feat >/dev/null
git -C "$repo" config user.email dan@19labs.com
git -C "$repo" config user.name Sarge
echo a > "$repo/f.txt"
git -C "$repo" add f.txt
git -C "$repo" -c commit.gpgsign=false commit -m one >/dev/null
sha=$(git -C "$repo" rev-parse HEAD)

prompt="$home/prompt.md"
log="$JOBS_DIR/job.log"
printf 'hello\nno headings\n' > "$prompt"
: > "$log"
bash "$HOOK" warn --prompt "$prompt" --log "$log" >"$home/warn.out" 2>"$home/warn.err"
grep -q 'runrecord: warning: prompt has no Title: line' "$home/warn.err" && ok || bad "title stderr"
grep -q 'runrecord: warning: prompt has no Why: line' "$home/warn.err" && ok || bad "why stderr"
grep -q 'no Title:' "$log" && ok || bad "title log"
[ ! -s "$home/warn.out" ] && ok || bad "warn wrote stdout"

printf 'Title: Synthetic record\nWhy: prove the hook\n' > "$prompt"
: > "$log"
printf '%s\n' '{"type":"end","stopReason":"end_turn","num_turns":2,"total_cost_usd":1.25,"usage":{"input_tokens":10,"output_tokens":4,"cache_read_input_tokens":1,"cache_creation_input_tokens":2,"reasoning_tokens":3},"modelUsage":{"grok-4.7":{"modelCalls":2}}}' >> "$log"
printf '%s\n' '{"type":"end","stopReason":"end_turn","num_turns":4,"total_cost_usd":1.25,"usage":{"input_tokens":5,"output_tokens":6,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"reasoning_tokens":1},"modelUsage":{"grok-4.7":{"modelCalls":4}}}' >> "$log"
printf -- '- [x] One — done — %s\n' "$sha" > "$JOBS_DIR/item.progress.md"
rid=$(bash "$HOOK" begin --builder grok --item item --kind build --model grok-4.7 --provider xai \
  --dir "$repo" --log "$log" --prompt "$prompt" --progress "$JOBS_DIR/item.progress.md" --quiet-warn)
[ -n "$rid" ] && ok || bad "begin id"
out=$(bash "$HOOK" close --run-id "$rid" --status ok --style status --dir "$repo" --log "$log" \
  --progress "$JOBS_DIR/item.progress.md" --provider xai --usage grok)
case "$out" in
  "ok" | "ok"$'	') ok ;;
  *) bad "close status <$out>" ;;
esac
rec=$(cat "$RUNS_DIR/$rid.json")
printf '%s' "$rec" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); assert d["cost_usd"]==2.5; assert d["turns"]==6; assert d["tokens"]["xai"]["in"]==15; assert d["tokens"]["xai"]["calls"]==6; assert d["commits_on_branch"]==0; assert d["status"]=="ok"; assert d["checklist"]["verified"]==1; assert d["title"].startswith("Synthetic")'
[ $? -eq 0 ] && ok || bad "grok record fields"

printf -- '- [x] A8 Tests — done — this commit\n' > "$JOBS_DIR/bad.progress.md"
rid2=$(bash "$HOOK" begin --builder claude --item bad --kind build --model opus --provider anthropic \
  --dir "$repo" --log "$log" --prompt "$prompt" --progress "$JOBS_DIR/bad.progress.md" --quiet-warn)
plain=$(bash "$HOOK" close --run-id "$rid2" --status auto --style plain --dir "$repo" --log "$log" \
  --progress "$JOBS_DIR/bad.progress.md" --provider anthropic --usage claude)
case "$plain" in
  " status=incomplete_unverified unverified="*) ok ;;
  *) bad "plain suffix <$plain>" ;;
esac
printf '%s' "$plain" | grep -q 'A8 Tests' && ok || bad "unverified label"
# command substitution strips the trailing newline; the value itself stays one line
case "$plain" in
  *$'\n'*) bad "suffix not one line" ;;
  *) ok ;;
esac
"$PY" -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["status"]=="incomplete_unverified"' \
  "$RUNS_DIR/$rid2.json" && ok || bad "record status override"

# Cursor result has tokens and no cost. Claude is_error stays off the plain done line.
clog="$JOBS_DIR/cursor.log"
printf '%s\n' '{"type":"result","is_error":false,"usage":{"inputTokens":5,"outputTokens":6,"cacheReadTokens":7,"cacheWriteTokens":8}}' > "$clog"
rid3=$(bash "$HOOK" begin --builder cursor --item cur --kind build --model auto --provider cursor \
  --dir "$repo" --log "$clog" --prompt "$prompt" --progress "$JOBS_DIR/none.progress.md" --quiet-warn)
empty=$(bash "$HOOK" close --run-id "$rid3" --status auto --style plain --dir "$repo" --log "$clog" \
  --progress "$JOBS_DIR/none.progress.md" --provider cursor --usage cursor)
[ -z "$empty" ] && ok || bad "cursor plain suffix should be empty <$empty>"
"$PY" -c 'import json,sys; d=json.load(open(sys.argv[1])); assert "cost_usd" not in d; assert d["tokens"]["cursor"]["in"]==5; assert d["tokens"]["cursor"]["cache_write"]==8; assert d["status"]=="ok"' \
  "$RUNS_DIR/$rid3.json" && ok || bad "cursor tokens"

# Hook failure must not abort a set -e caller.
if bash -c "set -e; id=\$(bash \"$HOOK\" begin --builder grok --item z --kind build --model m --provider xai --dir \"$repo\" --log \"$log\" --prompt \"$prompt\" --quiet-warn); echo CONTINUED" \
  >/dev/null; then
  ok
else
  bad "begin aborted set -e"
fi
RUNRECORD="$home/missing-runrecord.py" bash -c "set -e; bash \"$HOOK\" begin --builder grok --item z2 --kind build --model m --provider xai --dir \"$repo\" --log \"$log\" --prompt \"$prompt\" --quiet-warn >/dev/null; echo CONTINUED" \
  >"$home/cont.out" 2>"$home/cont.err"
grep -q CONTINUED "$home/cont.out" && ok || bad "failed runrecord aborted"
grep -q 'runrecord: start failed' "$home/cont.err" && ok || bad "missing fail warning"

# grokjob foreground with a fake grok. No tmux.
fake="$home/fake-grok"
cat > "$fake" << 'EOF'
#!/bin/bash
if [ "${1:-}" = mcp ]; then exit 0; fi
printf '%s\n' '{"type":"end","stopReason":"end_turn","num_turns":2,"total_cost_usd":1.5,"usage":{"input_tokens":10,"output_tokens":4,"cache_read_input_tokens":1,"cache_creation_input_tokens":2,"reasoning_tokens":3},"modelUsage":{"grok-4.7":{"modelCalls":2}}}'
exit 0
EOF
chmod 755 "$fake"
gprompt="$home/gprompt.md"
printf 'Title: Foreground grok\nWhy: wire the launcher\n' > "$gprompt"
printf -- '- [x] One — done — %s\n' "$sha" > "$JOBS_DIR/rrwire.progress.md"
GROK_BIN="$fake" GROK_INDEX=0 GROK_RTK=0 GROK_FOREGROUND=1 GROK_AUTOCONTINUE=0 \
  bash "$ROOT/grokjob" rrwire "$gprompt" "$repo" >"$home/grok.out" 2>"$home/grok.err"
grep -q 'finished slot' "$home/grok.out" && ok || bad "grokjob finished line"
done_line=$(grep ' grok rrwire ' "$JOBS_DIR/done.log" | tail -1)
case "$done_line" in
  *" status=ok"|*" status=ok "*) ok ;;  # live line now ends with model= effort= family=
  *) bad "done.log <$done_line>" ;;
esac
case "$done_line" in
  *unverified*) bad "done.log unverified on a good hash" ;;
  *) ok ;;
esac
found=$("$PY" -c '
import glob, json, os, sys
runs=sys.argv[1]
for path in glob.glob(os.path.join(runs, "*.json")):
    d=json.load(open(path))
    if d.get("item")=="rrwire":
        assert d["status"]=="ok"
        assert d["cost_usd"]==1.5
        assert d["turns"]==2
        assert d["tokens"]["xai"]["out"]==4
        assert d["checklist"]["verified"]==1
        print("yes")
        break
' "$RUNS_DIR")
[ "$found" = yes ] && ok || bad "grokjob run record"

# A broken runrecord still lets grokjob finish.
RUNRECORD="$home/missing-runrecord.py" GROK_BIN="$fake" GROK_INDEX=0 GROK_RTK=0 \
  GROK_FOREGROUND=1 GROK_AUTOCONTINUE=0 \
  bash "$ROOT/grokjob" rrfail "$gprompt" "$repo" >"$home/fail.out" 2>"$home/fail.err"
grep -q 'finished slot' "$home/fail.out" && ok || bad "grokjob did not finish after runrecord failure"
grep -q 'runrecord: start failed' "$home/fail.err" && ok || bad "grokjob failure warning"
grep -q 'status=' "$JOBS_DIR/done.log" && ok || bad "done.log missing after failure"

echo "pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
