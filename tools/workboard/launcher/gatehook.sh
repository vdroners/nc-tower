#!/bin/bash
# Shared pre-gate / findings / recheck helpers (Sarge 2026-12-02).
# Source from watchers and from ccjob/cursorjob/codexjob. No model use.
# SKIP_PREGATE=1 bypasses the cheap checks (emergency only).
# Pregate failure exit code for launchers: 10
# Recheck: 0 narrow pass (caller runs mergetest+gitleaks+merge), 1 another fix round, 2 full review.
#
# This file is safe to source under `set -e`. Functions return status; they do not exit the caller
# except gatehook_pregate_cli (used when this file is executed, not sourced).

# shellcheck disable=SC2034
GATEHOOK_PREGATE_RC=10
GATEHOOK_BIN="${GATEHOOK_BIN:-$HOME/.local/bin}"
GATEHOOK_TRIAGE="${GATEHOOK_TRIAGE:-$HOME/claude-jobs/triage}"
GATEHOOK_REVDIR="${GATEHOOK_REVDIR:-$HOME/claude-jobs/reviews}"

gatehook_is_gate_name() {
  local n=${1:-}
  case "$n" in
    rev-*|revc[0-9]*-*|gate-*|cg-*|*-composer-g[0-9]*|ft-*-composer-g[0-9]*) return 0 ;;
    *) return 1 ;;
  esac
}

# Strip review/gate/free-tier suffixes to the slice name used for PREGATE- and findings files.
gatehook_slice_name() {
  python3 -c '
import re,sys
n=sys.argv[1]
n=re.sub(r"^(revc\d+-|rev-|gate-|cg-)","",n)
n=re.sub(r"^ft-","",n)
n=re.sub(r"-composer-g\d+$","",n)
print(n or sys.argv[1])
' "$1"
}

gatehook_findings_path() {
  local slice=$1
  echo "$GATEHOOK_REVDIR/rev-${slice}.findings.json"
}

gatehook_pregate_md() {
  local slice=$1
  echo "$GATEHOOK_TRIAGE/PREGATE-${slice}.md"
}

gatehook_gatebase_path() {
  local slice=$1
  echo "$GATEHOOK_TRIAGE/GATEBASE-${slice}"
}

gatehook_record_gatebase() {
  local slice=$1 wt=$2
  mkdir -p "$GATEHOOK_TRIAGE"
  git -C "$wt" rev-parse HEAD > "$(gatehook_gatebase_path "$slice")"
}

# 0 = pregate passed (or skipped: no worktree / SKIP_PREGATE / not a git dir)
# 1 = pregate failed (PREGATE md written; do not launch the paid gate)
gatehook_run_pregate() {
  local slice=$1 wt=$2 base=${3:-main}
  if [ "${SKIP_PREGATE:-0}" = 1 ]; then
    echo "pregate skipped (SKIP_PREGATE=1) for $slice"
    return 0
  fi
  if [ ! -d "$wt" ] || { [ ! -d "$wt/.git" ] && [ ! -f "$wt/.git" ]; }; then
    echo "pregate skipped: $wt is not a git worktree"
    return 0
  fi
  mkdir -p "$GATEHOOK_TRIAGE"
  local py="${GATEHOOK_BIN}/pregate.py"
  [ -f "$py" ] || py="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/pregate.py"
  if [ ! -f "$py" ]; then
    echo "pregate.py missing; fail closed (do not launch paid gate)"
    return 1
  fi
  python3 "$py" --job "$slice" --worktree "$wt" --base "$base" --out-dir "$GATEHOOK_TRIAGE"
}

# Append the findings.json contract to a gate prompt file (idempotent).
gatehook_append_findings_block() {
  local prompt=$1 slice=$2
  local dest
  dest=$(gatehook_findings_path "$slice")
  grep -q 'findings.json' "$prompt" 2>/dev/null && return 0
  cat >> "$prompt" <<BLK

## findings.json (mandatory, machine-readable)
Also write \`${dest}\`. It must be a JSON list. Each finding:
{"id": "F1", "severity": "blocker"|"major"|"minor", "file": "path/relative/to/the/worktree", "lines": [start, end], "checks": [{"grep": "regex", "expect": "absent"|"present", "file": "optional other file"}]}
For VERDICT: PASS or PASS WITH NOTES write \`[]\`. Every FIX NEEDED finding that a script can re-check needs a grep check (the bad pattern that should become absent, or the required fix that should become present). A finding with no machine check forces a full re-review. Never put secrets, tokens, or file contents that look like credentials in this file. The review markdown stays the human report; this file is for the narrow re-check after a small fix.
BLK
}

# After the gate finishes: if the sidecar is missing, lift a \`\`\`json block out of the review.
gatehook_harvest_findings() {
  local slice=$1
  local dest review
  dest=$(gatehook_findings_path "$slice")
  [ -s "$dest" ] && return 0
  for review in "$GATEHOOK_REVDIR/rev-${slice}.md" "$GATEHOOK_REVDIR/${slice}.md"; do
    [ -f "$review" ] || continue
    python3 - "$review" "$dest" <<'PY'
import json,re,sys
text=open(sys.argv[1],encoding="utf-8",errors="replace").read()
blocks=re.findall(r"```(?:json)?\s*(\[\s*\{.*?}\s*\])\s*```", text, re.S)
# also a bare top-level list if the file is json-ish
if not blocks:
    m=re.search(r"(\[\s*\{.*}\s*\])", text, re.S)
    blocks=[m.group(1)] if m else []
for b in blocks:
    try:
        data=json.loads(b)
    except Exception:
        continue
    if isinstance(data, list):
        open(sys.argv[2],"w").write(json.dumps(data, indent=1)+"\n")
        sys.exit(0)
sys.exit(1)
PY
    [ -s "$dest" ] && return 0
  done
  return 1
}

# Run recheck.py. Prints the decision. Returns 0 / 1 / 2 (or 2 if it cannot run).
# Safety/gateway/seat slices: recheck.py already returns 2 (full review).
gatehook_run_recheck() {
  local slice=$1 wt=$2
  local base_file findings py
  base_file=$(gatehook_gatebase_path "$slice")
  findings=$(gatehook_findings_path "$slice")
  gatehook_harvest_findings "$slice" || true
  if [ ! -s "$base_file" ] || [ ! -s "$findings" ]; then
    echo "recheck skipped for $slice: missing gate-base or findings.json -> full review"
    return 2
  fi
  py="${GATEHOOK_BIN}/recheck.py"
  [ -f "$py" ] || py="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/recheck.py"
  if [ ! -f "$py" ]; then
    echo "recheck.py missing -> full review"
    return 2
  fi
  local base
  base=$(tr -d '[:space:]' < "$base_file")
  python3 "$py" --job "$slice" --worktree "$wt" --gate-base "$base" --findings "$findings" --out-dir "$GATEHOOK_TRIAGE"
}

# Used by ccjob/cursorjob/codexjob: if this is a gate/review launch, run pregate first.
# Returns 0 to proceed, 10 to skip the paid gate (pregate failed).
gatehook_maybe_pregate_for_launch() {
  local job=$1 wt=$2
  if [ "${SKIP_PREGATE:-0}" = 1 ]; then return 0; fi
  gatehook_is_gate_name "$job" || return 0
  local slice
  slice=$(gatehook_slice_name "$job")
  if gatehook_run_pregate "$slice" "$wt"; then
    gatehook_record_gatebase "$slice" "$wt" 2>/dev/null || true
    return 0
  fi
  echo "PREGATE failed for $slice (job $job); paid gate not started. See $(gatehook_pregate_md "$slice")"
  return "$GATEHOOK_PREGATE_RC"
}

# If executed directly: `gatehook.sh pregate SLICE WT [BASE]` or `recheck SLICE WT`
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  cmd=${1:-}; shift || true
  case "$cmd" in
    pregate) gatehook_run_pregate "$@"; exit $? ;;
    recheck) gatehook_run_recheck "$@"; exit $? ;;
    slice) gatehook_slice_name "$1"; exit 0 ;;
    is-gate) gatehook_is_gate_name "$1"; exit $? ;;
    harvest) gatehook_harvest_findings "$1"; exit $? ;;
    append-findings) gatehook_append_findings_block "$1" "$2"; exit $? ;;
    maybe-pregate) gatehook_maybe_pregate_for_launch "$@"; exit $? ;;
    *) echo "usage: gatehook.sh pregate|recheck|slice|is-gate|harvest|append-findings|maybe-pregate ..." >&2; exit 2 ;;
  esac
fi
