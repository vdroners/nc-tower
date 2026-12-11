#!/bin/bash
# auto-gate-merge.sh <name> <worktree> <branch> [repo]
# After a finished non-safety build: cheap pregate, then a paid Composer 2.5 gate,
# then mergetest + gitleaks + local merge under the lock.
# Sarge 2026-12-02. Push allowed: NO. Never deploy, never restart the gateway.
#
# Exit codes:
#   0  mergetest+merge succeeded
#  10  pregate failed (PREGATE-<name>.md written; skip the paid gate, go to a fix round)
#  11  gate verdict FIX NEEDED (review + findings.json written)
#  12  mergetest/gitleaks/merge failed
#  13  safety/gateway/seat: refused
#  14  gate produced no review / unreadable verdict
#   2  usage / missing args
set -euo pipefail
export PATH=$HOME/.local/bin:$PATH
. "$HOME/.local/bin/gatehook.sh"

NAME=${1:?usage: auto-gate-merge.sh <name> <worktree> <branch> [repo]}
WT=${2:?}
BR=${3:?}
REPO=${4:-}

LOG=${AUTO_GATE_LOG:-$HOME/claude-jobs/auto-gate-merge.log}
JOBS=$HOME/claude-jobs
REVDIR=$GATEHOOK_REVDIR
MERGETEST=${MERGETEST:-$HOME/claude-jobs/alf51-mergetest-merge.sh}

log() { echo "$(date '+%F %T %Z') [$NAME] $*" | tee -a "$LOG"; }
python3 "$HOME/.local/bin/wakegate.py" mark --job "$NAME" --source auto-gate-merge >/dev/null 2>&1 || true

if [ -z "$REPO" ]; then
  REPO=$(git -C "$WT" rev-parse --show-toplevel 2>/dev/null || true)
fi
[ -n "$REPO" ] || { log "cannot resolve repo"; exit 2; }

touches_sensitive() {
  local files
  files=$(git -C "$REPO" diff --name-only main..."$BR" 2>/dev/null || true)
  echo "$files" | grep -Ei '(^|/)(.*seat.*|.*mavlink.*|.*safety.*|BATT_FS|services/sim/params)(/|$|\.)' >/dev/null 2>&1
}

if touches_sensitive; then
  log "REFUSED: diff touches safety/gateway/seat"
  exit 13
fi

if ! gatehook_run_pregate "$NAME" "$WT"; then
  log "pregate failed; paid gate skipped. See $(gatehook_pregate_md "$NAME")"
  exit 10
fi
gatehook_record_gatebase "$NAME" "$WT" || true

# Write / launch the gate (Composer 2.5) unless a current review already exists and SKIP_EXISTING_REVIEW=1
GPROMPT=$JOBS/PROMPT_rev-${NAME}.md
mkdir -p "$REVDIR" "$JOBS"
head=$(git -C "$WT" rev-parse --short=9 HEAD)
ncommits=$(git -C "$WT" rev-list --count main..HEAD 2>/dev/null || echo "?")
cat > "$GPROMPT" <<PROMPT
Title: Gate review (Composer 2.5): ${NAME}, branch ${BR}
Why: Independent cross-family gate. Head ${head}, ${ncommits} commit(s) over local main. Push allowed: NO.

REVIEW ONLY: no edits, commits, checkout, merge, push, deploy, or gateway restart. The only files you write are \`/home/vdroners/claude-jobs/reviews/rev-${NAME}.md\` and the findings.json named below. Never print a credential, token, or the contents of any secret file.

Worktree \`${WT}\`, branch \`${BR}\`, repo \`${REPO}\`. Review \`git log --oneline main..HEAD\` and \`git diff main...HEAD\`.

## Required checks
1. The slice's acceptance criteria are actually met. Do not rubber-stamp.
2. Tests: fail-first coverage exists for the behavior that changed.
3. Scope and hygiene. Only this slice. No secrets. Commits are on the own branch only, explicit paths.
4. If the diff or the required fix would touch safety, gateway, or seat logic, verdict FIX NEEDED and say so plainly.

Write the report: FIRST line exactly \`VERDICT: PASS\`, \`VERDICT: PASS WITH NOTES\`, or \`VERDICT: FIX NEEDED\`; then brief findings. Only real problems; no praise.
PROMPT
gatehook_append_findings_block "$GPROMPT" "$NAME"

# Archive a previous review so this attempt is distinct
if [ -f "$REVDIR/rev-${NAME}.md" ]; then
  n=1
  while [ -f "$REVDIR/rev-${NAME}.r${n}.md" ]; do n=$((n+1)); done
  mv "$REVDIR/rev-${NAME}.md" "$REVDIR/rev-${NAME}.r${n}.md"
  [ -f "$REVDIR/rev-${NAME}.findings.json" ] && mv "$REVDIR/rev-${NAME}.findings.json" "$REVDIR/rev-${NAME}.r${n}.findings.json" || true
fi

log "launching cursorjob rev-${NAME} model=composer-2.5 (pregate passed)"
if ! CURSOR_MODEL=composer-2.5 SKIP_PREGATE=1 \
    /home/vdroners/.local/bin/cursorjob "rev-${NAME}" "$GPROMPT" "$WT" >> "$LOG" 2>&1; then
  log "cursorjob rev-${NAME} failed to start"
  exit 14
fi

# Wait for the review file (cursorjob is async via tmux)
logf=$(ls -1t "$JOBS"/*-cursor-rev-${NAME}.log 2>/dev/null | head -1 || true)
i=0
while [ ! -f "$REVDIR/rev-${NAME}.md" ] && [ "$i" -lt 720 ]; do
  if [ -n "${logf:-}" ] && grep -q '^DONE$' "$logf" 2>/dev/null; then
    sleep 5
    break
  fi
  sleep 15
  i=$((i+1))
done
if [ ! -f "$REVDIR/rev-${NAME}.md" ]; then
  log "gate produced no review file"
  exit 14
fi
gatehook_harvest_findings "$NAME" || true
verdict=$(head -n1 "$REVDIR/rev-${NAME}.md" | sed 's/\r$//')
log "verdict: $verdict"
case "$verdict" in
  "VERDICT: PASS"|"VERDICT: PASS WITH NOTES")
    if touches_sensitive; then
      log "REFUSED after PASS: diff now touches safety/gateway/seat"
      exit 13
    fi
    log "mergetest+merge under lock (no push, no deploy)"
    if ! "$MERGETEST" "$NAME"; then
      log "mergetest failed"
      exit 12
    fi
    log "merged $NAME"
    exit 0
    ;;
  "VERDICT: FIX NEEDED")
    log "FIX NEEDED; findings=$(gatehook_findings_path "$NAME")"
    exit 11
    ;;
  *)
    log "unreadable verdict: $verdict"
    exit 14
    ;;
esac
