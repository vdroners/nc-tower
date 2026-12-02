#!/bin/bash
# Run-record helper for grokjob, ccjob, cursorjob and codexjob.
# A failure here logs one "runrecord:" line and exits 0. It must not fail the job.
#   warn  --prompt FILE [--log FILE] [--stderr-only|--log-only]
#   begin --builder B --item I --kind K --model M --provider P --dir D --log L --prompt F [--progress P] [--quiet-warn]
#   close --run-id ID --status S --dir D --log L --progress P --provider P --usage grok|claude|cursor|codex --style plain|status
set +e
set +u

here=$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")
rr=${RUNRECORD:-$here/runrecord.py}
py=${PYTHON:-/usr/bin/python3}
jobs_dir=${JOBS_DIR:-${HOME}/claude-jobs}

rr_warn() {
  local line=$1 log=$2 mode=$3
  if [ "$mode" != log ]; then
    printf '%s\n' "$line" >&2
  fi
  if [ "$mode" != stderr ] && [ -n "$log" ]; then
    printf '%s\n' "$line" >> "$log"
  fi
}

rr_one_fail() {
  local what=$1 log=$2
  rr_warn "runrecord: ${what} failed" "$log" both
}

cmd_warn() {
  local prompt=$1 log=$2 mode=$3
  [ -f "$prompt" ] || return 0
  if ! grep -q '^Title:' "$prompt"; then
    rr_warn "runrecord: warning: prompt has no Title: line" "$log" "$mode"
  fi
  if ! grep -q '^Why:' "$prompt"; then
    rr_warn "runrecord: warning: prompt has no Why: line" "$log" "$mode"
  fi
}

field_line() {
  local key=$1 file=$2
  [ -f "$file" ] || return 0
  grep -m1 "^${key}:" "$file" | sed "s/^${key}:[[:space:]]*//" | tr '\n\r\t' '   ' | head -c 300
}

cmd_begin() {
  local builder=$1 item=$2 kind=$3 model=$4 provider=$5 dir=$6 log=$7 prompt=$8 progress=$9 quiet=${10}
  local title why branch base id errf
  if [ "$quiet" != quiet ]; then
    cmd_warn "$prompt" "$log" both
  fi
  title=$(field_line Title "$prompt")
  why=$(field_line Why "$prompt")
  branch=$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null)
  base=$(git -C "$dir" rev-parse HEAD 2>/dev/null)
  mkdir -p "$jobs_dir" "$(dirname "$log")" 2>/dev/null
  errf=$(mktemp "${jobs_dir}/.rr-err.XXXXXX" 2>/dev/null || mktemp)
  local args=("$py" "$rr" start --builder "$builder" --item "$item" --kind "$kind")
  [ -n "$model" ] && args+=(--model "$model")
  [ -n "$effort" ] && args+=(--effort "$effort")
  [ -n "$family" ] && args+=(--family "$family")
  [ -n "$plan_pct" ] && args+=(--plan-pct "$plan_pct")
  [ -n "$tier_id" ] && args+=(--tier-id "$tier_id")
  [ -n "$provider" ] && args+=(--provider "$provider")
  [ -n "$branch" ] && args+=(--branch "$branch")
  [ -n "$base" ] && args+=(--base "$base")
  [ -n "$dir" ] && args+=(--worktree "$dir")
  [ -n "$log" ] && args+=(--log "$log")
  args+=(--attempt 1)
  [ -n "$title" ] && args+=(--title "$title")
  [ -n "$why" ] && args+=(--why "$why")
  if ! id=$("${args[@]}" 2>"$errf"); then
    rr_one_fail start "$log"
    rm -f "$errf"
    exit 0
  fi
  rm -f "$errf"
  id=${id//$'\n'/}
  if [ -z "$id" ]; then
    rr_one_fail start "$log"
    exit 0
  fi
  mkdir -p "$jobs_dir"
  printf 'run_id=%s\nbase=%s\nbranch=%s\n' "$id" "$base" "$branch" > "${jobs_dir}/.rr-meta-${id}"
  printf '%s\n' "$id"
  exit 0
}

# Print one JSON object: tokens/cost/turns/is_error from a launcher log.
parse_usage() {
  local log=$1 kind=$2
  "$py" - "$log" "$kind" << 'PY'
import json, sys
path, kind = sys.argv[1], sys.argv[2]

def num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value

def add_usage(tok, usage):
    if not isinstance(usage, dict):
        return False
    tok["in"] += num(usage.get("input_tokens", usage.get("inputTokens")))
    tok["out"] += num(usage.get("output_tokens", usage.get("outputTokens")))
    tok["cache_read"] += num(usage.get("cache_read_input_tokens", usage.get("cacheReadTokens", usage.get("cache_read"))))
    tok["cache_write"] += num(usage.get("cache_creation_input_tokens", usage.get("cacheWriteTokens", usage.get("cache_write"))))
    reasoning = usage.get("reasoning_tokens")
    if reasoning is None and isinstance(usage.get("output_tokens_details"), dict):
        reasoning = usage["output_tokens_details"].get("thinking_tokens")
    tok["reasoning"] += num(reasoning)
    return True

def calls_of(obj):
    total = 0
    model_usage = obj.get("modelUsage")
    if isinstance(model_usage, dict):
        for info in model_usage.values():
            if isinstance(info, dict) and isinstance(info.get("modelCalls"), int) and not isinstance(info.get("modelCalls"), bool):
                total += info["modelCalls"]
    if total:
        return total
    turns = obj.get("num_turns")
    if isinstance(turns, int) and not isinstance(turns, bool):
        return turns
    return 1

tok = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0, "calls": 0}
cost = None
turns = 0
turns_seen = False
found = False
partial = False
is_error = False
finals = []
per_call = []
try:
    handle = open(path, encoding="utf-8", errors="replace")
except OSError:
    print("{}")
    raise SystemExit(0)
with handle:
    for line in handle:
        raw = line.strip()
        start = raw.find("{")
        if start < 0:
            continue
        try:
            obj = json.loads(raw[start:])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        kind_type = obj.get("type")
        if kind_type == "usage" and isinstance(obj.get("usage"), dict):
            per_call.append(obj)
        if kind_type in ("turn.completed", "token_count") and isinstance(obj.get("usage"), dict):
            per_call.append(obj)
        if kind_type in ("end", "result") and (isinstance(obj.get("usage"), dict) or "total_cost_usd" in obj):
            finals.append(obj)
            if obj.get("is_error") is True:
                is_error = True
        if kind == "codex" and isinstance(obj.get("usage"), dict) and kind_type not in ("usage", "turn.completed", "token_count", "end", "result"):
            per_call.append(obj)

if kind == "grok":
    chosen = [obj for obj in finals if obj.get("type") == "end"]
elif kind == "cursor":
    chosen = [obj for obj in finals if obj.get("type") == "result"][-1:]
elif kind == "codex":
    chosen = [obj for obj in finals if obj.get("type") in ("end", "result")]
    if not chosen:
        chosen = []
else:
    chosen = [obj for obj in finals if obj.get("type") == "result"][-1:]
if not chosen and per_call:
    chosen = per_call
    partial = True
for obj in chosen:
    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    if add_usage(tok, usage):
        found = True
        tok["calls"] += 1 if partial else calls_of(obj)
    if not partial and isinstance(obj.get("total_cost_usd"), (int, float)) and not isinstance(obj.get("total_cost_usd"), bool):
        cost = (cost or 0) + float(obj["total_cost_usd"])
    if not partial and isinstance(obj.get("num_turns"), int) and not isinstance(obj.get("num_turns"), bool):
        turns += obj["num_turns"]
        turns_seen = True
out = {"is_error": is_error}
if found:
    if partial:
        tok["partial"] = True
    out["tokens"] = tok
if cost is not None:
    out["cost_usd"] = cost
if turns_seen:
    out["turns"] = turns
print(json.dumps(out))
PY
}

cmd_close() {
  local run_id=$1 status=$2 dir=$3 log=$4 progress=$5 provider=$6 usage_kind=$7 style=$8
  local incoming=$status
  local meta base branch suffix checklist parsed cost turns tokens commits errf
  if [ -z "$run_id" ]; then
    if [ "$style" = status ]; then
      printf '%s\t%s\n' "${status:-ok}" ""
    fi
    exit 0
  fi
  meta="${jobs_dir}/.rr-meta-${run_id}"
  base=$(sed -n 's/^base=//p' "$meta" 2>/dev/null | head -1)
  branch=$(sed -n 's/^branch=//p' "$meta" 2>/dev/null | head -1)
  [ -n "$branch" ] || branch=HEAD
  suffix=""
  checklist=""
  if [ -f "$progress" ]; then
    errf=$(mktemp "${jobs_dir}/.rr-err.XXXXXX" 2>/dev/null || mktemp)
    if checklist=$("$py" "$rr" donecheck --progress "$progress" --worktree "$dir" --branch "$branch" 2>"$errf"); then
      local claimed labels
      claimed=$("$py" -c 'import json,sys; print(json.loads(sys.argv[1]).get("claimed_unverified") or 0)' "$checklist" 2>/dev/null)
      if [ "${claimed:-0}" -gt 0 ] 2>/dev/null; then
        status=incomplete_unverified
        labels=$("$py" -c '
import json, sys
report = json.loads(sys.argv[1])
labels = []
for row in report.get("rows") or []:
    if row.get("state") == "claimed_unverified":
        text = str(row.get("label") or "").replace("\n", " ").replace("\t", " ").strip()
        if text:
            labels.append(text)
joined = ",".join(labels)
if len(joined) > 180:
    joined = joined[:180].rstrip(", ") + "..."
print(joined)
' "$checklist" 2>/dev/null)
        labels=${labels//$'\n'/}
        suffix=" unverified=${labels}"
      fi
    else
      rr_one_fail donecheck "$log"
      checklist=""
    fi
    rm -f "$errf"
  fi
  parsed=$(parse_usage "$log" "$usage_kind" 2>/dev/null)
  cost=$("$py" -c 'import json,sys; d=json.loads(sys.argv[1] or "{}"); print("" if d.get("cost_usd") is None else d["cost_usd"])' "${parsed:-{\}}" 2>/dev/null)
  turns=$("$py" -c 'import json,sys; d=json.loads(sys.argv[1] or "{}"); print("" if d.get("turns") is None else d["turns"])' "${parsed:-{\}}" 2>/dev/null)
  tokens=$("$py" -c 'import json,sys; d=json.loads(sys.argv[1] or "{}"); t=d.get("tokens"); print("" if not t else json.dumps({sys.argv[2]: t}))' "${parsed:-{\}}" "$provider" 2>/dev/null)
  # is_error applies only when the launcher did not already classify the run.
  # A done-claim miss stays incomplete_unverified either way.
  if [ "$incoming" = auto ] && [ "$status" != incomplete_unverified ]; then
    status=ok
    bad=$("$py" -c 'import json,sys; print("yes" if json.loads(sys.argv[1] or "{}").get("is_error") else "")' "${parsed:-{\}}" 2>/dev/null)
    if [ "$bad" = yes ]; then
      status=error
    fi
  fi
  commits=""
  if [ -n "$base" ] && [ -d "$dir" ]; then
    commits=$(git -C "$dir" rev-list --count "${base}..HEAD" 2>/dev/null)
    case "$commits" in ''|*[!0-9]*) commits="" ;; esac
  fi
  errf=$(mktemp "${jobs_dir}/.rr-err.XXXXXX" 2>/dev/null || mktemp)
  local args=("$py" "$rr" end "$run_id" --status "$status")
  [ -n "$turns" ] && args+=(--turns "$turns")
  [ -n "$cost" ] && args+=(--cost-usd "$cost")
  [ -n "$tokens" ] && args+=(--tokens-json "$tokens")
  [ -n "$commits" ] && args+=(--commits-on-branch "$commits")
  [ -n "$checklist" ] && args+=(--checklist-json "$checklist")
  if ! "${args[@]}" 2>"$errf"; then
    rr_one_fail end "$log"
  fi
  rm -f "$errf"
  if [ "$style" = status ]; then
    printf '%s\t%s\n' "$status" "$suffix"
  else
    if [ "$status" = incomplete_unverified ]; then
      printf ' status=incomplete_unverified%s\n' "$suffix"
    fi
  fi
  exit 0
}

usage() {
  echo "usage: runrecord_hook.sh warn|begin|close ..." >&2
  exit 0
}

cmd=${1:-}
shift || true
case "$cmd" in
  warn)
    prompt="" log="" mode=both
    while [ $# -gt 0 ]; do
      case "$1" in
        --prompt) prompt=$2; shift 2 ;;
        --log) log=$2; shift 2 ;;
        --stderr-only) mode=stderr; shift ;;
        --log-only) mode=log; shift ;;
        *) shift ;;
      esac
    done
    cmd_warn "$prompt" "$log" "$mode"
    ;;
  begin)
    builder="" item="" kind=build model="" effort="" family="" plan_pct="" tier_id="" provider="" dir="" log="" prompt="" progress="" quiet=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --builder) builder=$2; shift 2 ;;
        --item) item=$2; shift 2 ;;
        --kind) kind=$2; shift 2 ;;
        --model) model=$2; shift 2 ;;
        --effort) effort=$2; shift 2 ;;
        --family) family=$2; shift 2 ;;
        --plan-pct) plan_pct=$2; shift 2 ;;
        --tier-id) tier_id=$2; shift 2 ;;
        --provider) provider=$2; shift 2 ;;
        --dir) dir=$2; shift 2 ;;
        --log) log=$2; shift 2 ;;
        --prompt) prompt=$2; shift 2 ;;
        --progress) progress=$2; shift 2 ;;
        --quiet-warn) quiet=quiet; shift ;;
        *) shift ;;
      esac
    done
    cmd_begin "$builder" "$item" "$kind" "$model" "$provider" "$dir" "$log" "$prompt" "$progress" "$quiet"
    ;;
  close)
    run_id="" status=ok dir="" log="" progress="" provider="" usage_kind=grok style=plain
    while [ $# -gt 0 ]; do
      case "$1" in
        --run-id) run_id=$2; shift 2 ;;
        --status) status=$2; shift 2 ;;
        --dir) dir=$2; shift 2 ;;
        --log) log=$2; shift 2 ;;
        --progress) progress=$2; shift 2 ;;
        --provider) provider=$2; shift 2 ;;
        --usage) usage_kind=$2; shift 2 ;;
        --style) style=$2; shift 2 ;;
        *) shift ;;
      esac
    done
    cmd_close "$run_id" "$status" "$dir" "$log" "$progress" "$provider" "$usage_kind" "$style"
    ;;
  *) usage ;;
esac
exit 0
