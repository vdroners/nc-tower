#!/bin/bash
# chain-w3.sh <job> <branch> <gs|g|og|cs|co|x> <builder-label>
# AUDIT FIX 20261128 (Sarge 1:24 PM PT): (3) the Grok review runs on grokjob (SuperGrok, grok-4.7, effort high, read-only review wrapper,
#   GROK_REVIEW=1); Cursor Grok-high is only the fallback if grokjob fails to start or hits a usage/balance error; then the Claude fallback.
#   (4) the review-family guard FAILS CLOSED: the builder family comes from the queue entry (NJ name) and the label; unknown family, or a
#   label that disagrees with the entry, stops the chain with an error before any review. OpenClaw/Grok builds need cs/co; safety types need co.
# ROUTING v2 (Sarge Nov 28 11:01-11:24 AM PT, applied Alfred/Grok Bot 11:5x AM PT): ONE batched review per slice at the gate
#   (before the merge test), by a different model family than the builder. NO second review, even on safety, until production.
#   gs = single Grok-high via Cursor; fallback Claude OPUS high (safety slices, Claude builds).
#   g  = single Grok-high via Cursor; fallback Claude Sonnet high (non-safety).
#   og = RETIRED (dual). Downgraded to gs unless ALLOW_DUAL=1 (Sarge-approved production gate only).
# v2 additions: empty-report auto-retry once; diffstat + previous fix list pre-inlined in review prompts; Sonnet fix-check trial
#   (3 fix rounds, counter in reviews/fixcheck-trial.json, GAPS are injected into the review prompt, never stop the chain);
#   Cursor pool % logged at launch (gate reviews are never blocked by the 75% cap).
# Sarge 2026-11-28 10:23 AM PT: safety-slice dual reviews = Opus c1 + Grok-high via Cursor c2,
#   fallback two Opus when Cursor is out. U15-style single review = Grok-high via Cursor
#   (fallback Sonnet high, then the caller can still send a failed build to Opus).
# GROK-BUILD ROUTING (Sarge Nov 28 2026 1:00-1:01 PM PT; Grok Bot): builders on grokjob/cursorjob (Grok family) must NOT get a Grok review.
#   cs = single Claude SONNET high review (U15-style, non-safety); fallback Claude Opus high (queue failure or empty report after the retry).
#   co = single Claude OPUS high review (safety: PR-12c, data); the empty-report retry is Opus again.
#   x  = single Codex review via codexjob (gpt-6.2-astra, effort ultra, read-only). May gate Claude, Grok or Cursor builds,
#        including safety slices. A Codex build must not get a Codex review (use cs/co or gs/g). Safety builds stay on Claude.
#   cs/co refuse a Claude builder label (cross-family rule); gs/g/og refuse a builder label that names Grok; x refuses a Codex builder.
#   cs/co keep: empty-report auto-retry once, inlined diffstat + previous fix list, merge test gated on the verdict, Sonnet fix-check trial.
# Modes:
#   og = c1 Claude Opus high via enqueue-review-w3.py + c2 Grok 4.7 high via
#        CURSOR_MODEL=grok-4.7-high cursorjob revgrok-<job> (bak-20261127-cursor prompt /
#        worktree / notify). Merge test gated on both verdicts.
#   g  = one Grok 4.7 high review via cursorjob revgrok-<job>.
# Fallback: if cursorjob fails to start, or the review log/notify reports a usage/limit
#   error (e.g. "Weekly usage limit reached"), automatically enqueue a Claude review
#   instead (Opus high for og c2; Sonnet high for g) and log it.
# Does not replace chain-w2.sh (leave running chains on w2 alone). Notify name is still
#   notify/chain-$NAME.md so existing downstream watchers see the same file.
# Wakes: reviews use NO_WEBHOOK; this chain posts exactly one final webhook.
# Sarge 2026-11-23 8:57 AM PT: NO merge test until EVERY review verdict is PASS or PASS WITH NOTES.
# SKIP_BUILD=1: skip the builder-notify wait (same rules as chain-w2.sh).
job=$1; BR=$2; mode=$3; bl=$4
RV=${CHAIN_REVIEWS:-$HOME/claude-jobs/reviews}; NAME=${NJ:-$job}; exec >>$RV/chain-$NAME.log 2>&1
ND=${CHAIN_NOTIFY:-$HOME/claude-jobs/notify}
REPO=${CHAIN_REPO:-/media/4TB/nc-gcs}; W=$REPO/.claude/worktrees/$job; N=$ND/$NAME.md; BASE=${BASE:-301ba1567}; ADD=${ADDF:-$job-addendum.md}
POLL=${CHAIN_POLL_SLEEP:-60}
SETTLE=${CHAIN_SETTLE_SLEEP:-20}
JQ=${CHAIN_JOBQUEUE:-$HOME/.local/bin/jobqueue}
GROKJOB=${CHAIN_GROKJOB:-$HOME/.local/bin/grokjob}
CURSORJOB=${CHAIN_CURSORJOB:-$HOME/.local/bin/cursorjob}
FASTTEST=${CHAIN_FASTTEST:-fasttest}
HERE=$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")
RR=${CHAIN_RUNRECORD:-$HERE/runrecord.py}
RR_PY=${CHAIN_PYTHON:-/usr/bin/python3}
declare -A RR_GATE
RR_MERGE=""
rr_warn() { echo "runrecord: $1 failed"; }
rr_begin() { # builder item kind [model [provider]]
  local id
  id=$("$RR_PY" "$RR" start --builder "$1" --item "$2" --kind "$3" \
        ${4:+--model "$4"} ${5:+--provider "$5"} \
        --worktree "$W" --branch "$BR" --attempt 1 2>/dev/null) || { rr_warn start; return 0; }
  printf '%s' "$id" | tr -d '\n'
}
rr_end() { # id status [category detail note]
  [ -n "${1:-}" ] || return 0
  "$RR_PY" "$RR" end "$1" --status "$2" \
    ${3:+--reason-category "$3"} ${4:+--reason-detail "$4"} ${5:+--reason-note "$5"} \
    >/dev/null 2>&1 || rr_warn end
}
reviewer_builder() {
  case "$1" in
    grok) case "${GROK_VIA:-}" in cursor) echo cursor;; *) echo grok;; esac ;;
    codex|x) echo codex ;;
    *) echo claude ;;
  esac
}
reviewer_model() {
  case "$1" in
    grok) case "${GROK_VIA:-}" in cursor) echo grok-4.7-high;; *) echo grok-4.7;; esac ;;
    codex|x) echo "${CODEX_REV_MODEL:-gpt-6.2-astra}" ;;
    *) echo "${CLAUDE_REV_MODEL:-opus}" ;;
  esac
}
reviewer_provider() {
  case "$1" in
    grok) case "${GROK_VIA:-}" in cursor) echo cursor;; *) echo xai;; esac ;;
    codex|x) echo openai ;;
    *) echo anthropic ;;
  esac
}
gate_begin() { # tag — builder is the reviewer that is about to run
  local b m p
  b=$(reviewer_builder "$1"); m=$(reviewer_model "$1"); p=$(reviewer_provider "$1")
  RR_GATE[$1]=$(rr_begin "$b" "$job" gate "$m" "$p")
}
gate_end() { # tag report-file. A missing VERDICT: line fails the run closed.
  local id="${RR_GATE[$1]:-}" rf="$2"
  if [ -z "$id" ]; then
    gate_begin "$1"
    id="${RR_GATE[$1]:-}"
  fi
  local stamp="${3-}"
  if [ -n "$stamp" ] && { [ ! -f "$rf" ] || [ ! "$rf" -nt "$stamp" ]; }; then
    rf=""
  fi
  if [ -n "$rf" ] && [ -f "$rf" ] && grep -q 'VERDICT:' "$rf"; then
    rr_end "$id" ok
  else
    echo "gate ran, no record ($1) $(date)"
    rr_end "$id" failed harness launcher "gate ran, no record"
  fi
  RR_GATE[$1]=""
}
close_open_records() {
  local t id
  if [ -n "${RR_MERGE:-}" ]; then
    echo "gate ran, no record (merge_test) $(date)"
    rr_end "$RR_MERGE" failed harness launcher "gate ran, no record"
    RR_MERGE=""
  fi
  for t in c1 c2 grok codex; do
    id="${RR_GATE[$t]:-}"
    if [ -n "$id" ]; then
      echo "gate ran, no record ($t) $(date)"
      rr_end "$id" failed harness launcher "gate ran, no record"
      RR_GATE[$t]=""
    fi
  done
}
NOTIFIED=""
stopnotify() { echo "STOP: $2 $(date)"; close_open_records; NOTIFIED=1; python3 $RV/chain-notify.py chain-$NAME "$1" "$2"; exit 3; }
trap 'rc=$?; if [ $rc -ne 0 ] && [ -z "$NOTIFIED" ]; then NOTIFIED=1; echo "ERROR exit rc=$rc $(date)"; python3 $RV/chain-notify.py chain-$NAME error "chain-$NAME exited rc=$rc before finishing; see reviews/chain-$NAME.log"; fi' EXIT
if [ "$mode" = og ] && [ "${ALLOW_DUAL:-0}" != 1 ]; then
  echo "ROUTING v2: dual review (og) retired; running single Grok-high gate review (gs) instead (set ALLOW_DUAL=1 to force dual) $(date)"; mode=gs
fi
case "$mode" in
  og) GROK_FALLBACK_TAG=c2; GROK_FALLBACK_MODEL=opus; GROK_FALLBACK_EFFORT=high ;;
  gs) GROK_FALLBACK_TAG=c1; GROK_FALLBACK_MODEL=opus; GROK_FALLBACK_EFFORT=high ;;
  g)  GROK_FALLBACK_TAG=c1; GROK_FALLBACK_MODEL=sonnet; GROK_FALLBACK_EFFORT=high ;;
  cs) CLAUDE_REV_MODEL=sonnet; GROK_FALLBACK_TAG=c1; GROK_FALLBACK_MODEL=opus; GROK_FALLBACK_EFFORT=high ;;
  co) CLAUDE_REV_MODEL=opus;   GROK_FALLBACK_TAG=c1; GROK_FALLBACK_MODEL=opus; GROK_FALLBACK_EFFORT=high ;;
  x)  CLAUDE_REV_MODEL=opus;   GROK_FALLBACK_TAG=c1; GROK_FALLBACK_MODEL=opus; GROK_FALLBACK_EFFORT=high ;;
  *) stopnotify error "unknown review mode '$mode' (use gs, g, og, cs, co or x)";;
esac
# Cross-family guard, FAIL CLOSED (Sarge Nov 28 2026; audit fix 1:24 PM PT). Family = queue entry builder (by NJ/NAME) cross-checked with the label.
fam_of_text() { case "$(printf '%s' "$1" | tr 'A-Z' 'a-z')" in
  *claude*|*ccjob*) echo claude;; *grok*) echo grok;; *openclaw*|*clawjob*) echo openclaw;; *codex*|*codexjob*|*chatgpt*) echo codex;; *cursor*) echo cursor;; *) echo "";; esac; }
read -r ENT_BUILDER ENT_MODEL ENT_TYPE < <(python3 - "$NAME" <<'PY'
import json, os, sys
try:
    q = json.load(open(os.environ.get("CHAIN_QUEUE") or "/home/vdroners/claude-jobs/queue/queue.json"))
    e = next((j for j in q['jobs'] if j['name'] == sys.argv[1]), None)
    print((e.get('builder') or '-') if e else '-', (e.get('model') or '-') if e else '-', (e.get('type') or '-') if e else '-')
except Exception:
    print('- - -')
PY
)
FAM_ENT=""
case "$ENT_BUILDER" in cc) FAM_ENT=claude;; grok) FAM_ENT=grok;; openclaw) FAM_ENT=openclaw;; codex) FAM_ENT=codex;;
  cursor) case "$ENT_MODEL" in *grok*) FAM_ENT=grok;; *) FAM_ENT=cursor;; esac;; esac
FAM_LAB=$(fam_of_text "$bl")
[ -n "$FAM_ENT$FAM_LAB" ] || stopnotify error "builder family unknown (no queue entry '$NAME' and builder label '$bl' names no family); refusing to pick a review (fail closed)"
[ -z "$FAM_ENT" ] || [ -z "$FAM_LAB" ] || [ "$FAM_ENT" = "$FAM_LAB" ] || stopnotify error "builder label '$bl' ($FAM_LAB) disagrees with queue entry '$NAME' builder $ENT_BUILDER/$ENT_MODEL ($FAM_ENT); refusing (fail closed)"
FAM=${FAM_ENT:-$FAM_LAB}
case "$FAM:$mode" in
  claude:cs|claude:co) stopnotify error "mode $mode is a Claude review but the builder family is Claude (cross-family rule)";;
  grok:gs|grok:g|grok:og) stopnotify error "mode $mode is a Grok review but the builder family is Grok; use cs (Sonnet), co (Opus), or x (Codex)";;
  openclaw:gs|openclaw:g|openclaw:og) stopnotify error "an OpenClaw build gets a Claude review (cs/co) or a Codex review (x), not $mode";;
  codex:x) stopnotify error "mode x is a Codex review but the builder family is Codex (cross-family rule); use cs/co or gs/g";;
esac
case "$FAM:$ENT_TYPE" in
  codex:security|codex:migration) stopnotify error "safety/migration builds stay on Claude, not Codex";;
esac
case "$FAM:$ENT_TYPE:$mode" in
  grok:security:cs|grok:migration:cs|openclaw:security:cs|openclaw:migration:cs|cursor:security:cs|cursor:migration:cs) stopnotify error "safety/migration slice from a $FAM build needs the Opus gate (co) or a Codex review (x), not cs";;
esac
echo "family guard: builder=$FAM (entry=${FAM_ENT:-none} label=${FAM_LAB:-none}) type=$ENT_TYPE mode=$mode OK $(date)"
CLAUDE_REV_MODEL=${CLAUDE_REV_MODEL:-opus}
echo "chain-w3 mode=$mode job=$job NAME=$NAME fallback=${GROK_FALLBACK_MODEL}/${GROK_FALLBACK_EFFORT} as $GROK_FALLBACK_TAG $(date)"
if [ "${SKIP_BUILD:-0}" = 1 ]; then
  echo "SKIP_BUILD=1: skipping builder-notify wait $(date)"
  [ -d "$W" ] || stopnotify error "SKIP_BUILD=1 but worktree $W does not exist"
  dirty=$(git -C "$W" status --porcelain)
  [ -z "$dirty" ] || stopnotify error "SKIP_BUILD=1 but worktree $W is not clean"
  H=$(git -C $W rev-parse --short=9 HEAD); echo "builder head $H $(date)"
  [ "$BASE" = auto ] && { BASE=$(git -C $REPO merge-base main $BR | cut -c1-9); echo "BASE=auto -> merge-base(main,$BR) $BASE"; }
  ahead=$(git -C $W rev-list --count ${BASE}..HEAD 2>/dev/null || echo 0)
  if [ "$H" = "$BASE" ] || [ "${ahead:-0}" -le 0 ]; then
    stopnotify builder_failed "no commits on $BR over $BASE; no reviews launched"
  fi
else
  echo "chain-w3 (reviews gate the merge test) waiting for $N $(date)"; while [ ! -f $N ]; do sleep "$POLL"; done
  grep -qE "Status: (ok|ended|success)$" $N || stopnotify builder_failed "builder $NAME did not finish ok ($(grep -m1 Status: $N)); no reviews launched; see $N"
  sleep "${CHAIN_BUILDER_SLEEP:-30}"; H=$(git -C $W rev-parse --short=9 HEAD); echo "builder head $H $(date)"
  [ "$BASE" = auto ] && { BASE=$(git -C $REPO merge-base main $BR | cut -c1-9); echo "BASE=auto -> merge-base(main,$BR) $BASE"; }
  [ "$H" = "$BASE" ] && stopnotify builder_failed "no commits on $BR over $BASE; no reviews launched"
fi

launch_claude() { # launch_claude <name> <prompt> <dir> <model> <effort>
  o=$(python3 $RV/enqueue-review-w3.py "$1" "$2" "$3" ${REV_TURNS:-120} "$4" "$5" 2>&1); echo "$1: $o $(date)"
  case "$o" in queued*) ( "$JQ" tick >/dev/null 2>&1 & ); return 0;; *) return 1;; esac
}

launch_cursor() { # launch_cursor <name> <prompt> <dir>
  echo "$1: cursor pool: $(python3 ~/claude-jobs/queue/cursorpool.py status 2>/dev/null || echo unknown) (gate review: never blocked by the 75% cap)"
  # Retry slot-full / same-worktree BLOCKED (bak-20261127-cursor). Any other start failure is a fallback.
  for i in $(seq 1 240); do
    o=$(NO_WEBHOOK=1 JOB_MAX_SLOTS=6 CURSOR_MODEL=grok-4.7-high "$CURSORJOB" "$1" "$2" "$3" 2>&1)
    echo "$1: $o $(date)"
    case "$o" in
      *started\ slot*) return 0 ;;
      *BLOCKED:\ all\ *\ job\ slots\ busy*|*BLOCKED:\ same\ worktree*|*BLOCKED:\ a\ job\ named*)
        echo "$1: slots busy, retry in 120s ($i/240) $(date)"; sleep 120 ;;
      *)
        echo "$1: cursorjob failed to start; falling back ($(echo "$o" | tail -1)) $(date)"
        return 1 ;;
    esac
  done
  echo "$1: gave up after 8 h of full slots; falling back $(date)"
  return 1
}

launch_grok() { # launch_grok <name> <prompt> <dir>: grokjob (SuperGrok), grok-4.7 effort high, READ-ONLY review wrapper, no index, no auto-continue
  for i in $(seq 1 240); do
    o=$(NO_WEBHOOK=1 JOB_MAX_SLOTS=6 GROK_REVIEW=1 GROK_INDEX=0 GROK_AUTOCONTINUE=0 GROK_MODEL=grok-4.7 GROK_EFFORT=high GROK_MAX_TURNS=${REV_TURNS:-120} "$GROKJOB" "$1" "$2" "$3" 2>&1)
    echo "$1: grokjob: $o $(date)"
    case "$o" in
      *started\ slot*) return 0 ;;
      *BLOCKED:\ all\ *\ job\ slots\ busy*|*BLOCKED:\ same\ worktree*|*BLOCKED:\ a\ job\ named*)
        echo "$1: slots busy, retry in 120s ($i/240) $(date)"; sleep 120 ;;
      *) echo "$1: grokjob failed to start ($(echo "$o" | tail -1)) $(date)"; return 1 ;;
    esac
  done
  echo "$1: gave up after 8 h of full slots (grokjob) $(date)"; return 1
}
GROK_VIA=""
launch_grok_review() { # grokjob first; Cursor Grok-high only if grokjob cannot start
  if launch_grok "$@"; then GROK_VIA=grokjob; return 0; fi
  echo "$1: falling back from grokjob to Cursor Grok-high $(date)"
  if launch_cursor "$@"; then GROK_VIA=cursor; return 0; fi
  return 1
}

CODEXJOB=${CHAIN_CODEXJOB:-$HOME/.local/bin/codexjob}
launch_codex() { # launch_codex <name> <prompt> <dir>: codexjob review mode, read-only sandbox
  for i in $(seq 1 240); do
    o=$(NO_WEBHOOK=1 JOB_MAX_SLOTS=6 CODEX_REVIEW=1 CODEX_MODEL=${CODEX_REV_MODEL:-gpt-6.2-astra} CODEX_EFFORT=${CODEX_REV_EFFORT:-ultra} "$CODEXJOB" "$1" "$2" "$3" 2>&1)
    echo "$1: codexjob: $o $(date)"
    case "$o" in
      *started\ slot*) return 0 ;;
      *BLOCKED:\ all\ *\ job\ slots\ busy*|*BLOCKED:\ same\ worktree*|*BLOCKED:\ a\ job\ named*)
        echo "$1: slots busy, retry in 120s ($i/240) $(date)"; sleep 120 ;;
      *) echo "$1: codexjob failed to start ($(echo "$o" | tail -1)) $(date)"; return 1 ;;
    esac
  done
  echo "$1: gave up after 8 h of full slots (codexjob) $(date)"; return 1
}

cursor_usage_hit() { # cursor_usage_hit <notify> [log]
  local nf="$1" lg="${2:-}" txt=""
  [ -z "$lg" ] && [ -f "$nf" ] && lg=$(grep -m1 -oE '/home/vdroners/claude-jobs/[0-9-]+-(cursor|grok)-[^[:space:]]+\.log' "$nf")
  [ -f "$nf" ] && txt=$(cat "$nf")
  [ -n "$lg" ] && [ -f "$lg" ] && txt="$txt$(printf '\n'; cat "$lg")"
  printf '%s' "$txt" | grep -qiE 'Weekly usage limit reached|ActionRequiredError|usage limit reached|rate.?limit (reached|exceeded)|out of (usage|quota)|quota exceeded|resource_exhausted|Buy credits to keep going|paywall|402 Payment Required|usage balance exhausted'
}

inline_context() { # inline_context <prompt-file>: cheap, read-only facts so the reviewer does not re-derive them
  local f="$1" ff; ff=$(ls -t ~/claude-jobs/plans/FIX_${job}_r*.md 2>/dev/null | head -1)
  {
    printf '\n## Pre-inlined context (Alfred, routing v2; saves your turns, verify rather than re-derive)\n'
    printf 'Range %s..%s. Diffstat:\n```\n' "$BASE" "$H"
    git -C "$W" diff --stat "$BASE..$H" 2>/dev/null | tail -60
    printf '```\n'
    if [ -n "$ff" ] && [ -f "$ff" ]; then
      printf '\nPrevious fix list (%s, first 90 lines; every item must be verified fixed in the diff):\n```\n' "$ff"
      sed -n 1,90p "$ff"; printf '```\n'
    fi
    if [ -f "$RV/fixcheck-$job.md" ] && [ "$RV/fixcheck-$job.md" -nt "$T0" ]; then
      printf '\nCheap pre-check (Sonnet, fix-round trial) of that fix list; treat its GAPS as leads to confirm or refute:\n```\n'
      sed -n 1,60p "$RV/fixcheck-$job.md"; printf '```\n'
    fi
  } >> "$f"
}
write_c2_focus() {
  inline_context "$1"
  cat >> "$1" <<'FOCUS'

## Your focus (reviewer c2 of two independent reviews)
Tests and audit first: are the new tests fail-first and meaningful (reason about the base code; are the pasted reds genuine)? Real mount tests at 1280/1024 for UI (no source-grep tests, trap 19); shared client/server/gateway fixtures (trap 28); re-grep and verify the write-path audit table row by row (trap 29); progress file counts vs logs on disk (trap 30); changed expectations (trap 23). Run the targeted tests yourself. Still report any correctness bug you find.
FOCUS
}
write_c1_focus() {
  inline_context "$1"
  cat >> "$1" <<'FOCUS'

## Your focus (reviewer c1 of two independent reviews)
Correctness and safety first: every owner ruling (R1-R16, the Sarge rulings quoted in the brief) and every brief item against the actual code; every path that writes or changes a record (trap 26/35: no carved-out path); arm/flight safety, seat, auth and permission checks; races and failure/undo paths (does the record always point at what really exists?); hidden-symptom fixes (Rule 1). Still check tests, but your verdict must stand on code you read yourself.
FOCUS
}
write_single_focus() {
  inline_context "$1"
  cat >> "$1" <<'FOCUS'

## Your focus (single review)
Full scope: correctness, rulings, safety, tests (fail-first, real mounts), write-path audit, hygiene. You are the single reviewer for this slice.
FOCUS
}

prepare_fallback_prompt() {
  # prepare_fallback_prompt: write PROMPT_rev$GROK_FALLBACK_TAG-$job.md if missing
  local dest=$RV/PROMPT_rev$GROK_FALLBACK_TAG-$job.md
  if [ "$GROK_FALLBACK_TAG" = c2 ]; then
    python3 mkrev.py $job $BASE..$H claude-opus-high-c2 "$bl" c2 >/dev/null
    cat $ADD >> "$dest"
    write_c2_focus "$dest"
  else
    python3 mkrev.py $job $BASE..$H claude-${GROK_FALLBACK_MODEL}-${GROK_FALLBACK_EFFORT}-c1 "$bl" c1 >/dev/null
    cat $ADD >> "$dest"
    write_single_focus "$dest"
  fi
}

fallback_grok() {
  echo "FALLBACK: Grok-high via Cursor unavailable or hit a usage/limit error; enqueue Claude ${GROK_FALLBACK_MODEL} ${GROK_FALLBACK_EFFORT} as rev${GROK_FALLBACK_TAG}-$job $(date)"
  prepare_fallback_prompt
  launch_claude rev$GROK_FALLBACK_TAG-$job $RV/PROMPT_rev$GROK_FALLBACK_TAG-$job.md $W "$GROK_FALLBACK_MODEL" "$GROK_FALLBACK_EFFORT" \
    || stopnotify failed "fallback rev$GROK_FALLBACK_TAG-$job could not be queued"
  gate_begin "$GROK_FALLBACK_TAG"
  TYPES=$(echo " $TYPES " | sed "s/ grok / $GROK_FALLBACK_TAG /" | awk '{$1=$1;print}')
  echo "TYPES now: $TYPES $(date)"
}

cd $RV
T0=$RV/.chain-$NAME.t0; touch $T0
keep() { case " ${KEEP_TYPES:-} " in *" $1 "*) return 0;; esac; return 1; }
for t in c1 c2 grok; do keep $t && continue; [ -f $job.$t.md ] && mv $job.$t.md $job.$t.prev-$(date +%H%M).md; done

# --- Sonnet fix-check trial (Sarge ruling 3): only on fix rounds (a .lastreviewed-<job> marker exists), max 3 trials, never blocks ---
fixcheck_trial() {
  local ctr=$RV/fixcheck-trial.json last lh ff n o nf
  [ -f $RV/.lastreviewed-$job ] || { echo "fixcheck: first round for $job, skipped"; return 0; }
  last=$(cat $RV/.lastreviewed-$job); ff=$(ls -t ~/claude-jobs/plans/FIX_${job}_r*.md 2>/dev/null | head -1)
  [ -n "$ff" ] || { echo "fixcheck: no FIX brief for $job, skipped"; return 0; }
  n=$(python3 -c "import json;print(json.load(open('$ctr')).get('count',0))" 2>/dev/null || echo 0)
  [ "$n" -lt 3 ] || { echo "fixcheck: trial complete (3/3), skipped"; return 0; }
  rm -f $RV/fixcheck-$job.md
  cat > $RV/PROMPT_revfx-$job.md <<FXP
# Fix-check (cheap, read-only) for $job. Never edit, commit, stash, reset, restart anything or run npm in any worktree. Write ONLY $RV/fixcheck-$job.md.
Worktree: $W (branch $BR). Fix list (contract): $ff. Changes since the last reviewed commit: git -C $W diff $last..$H.
For EVERY item in the fix list print one line: "- <item id>: DONE|GAP|UNCLEAR <file:line evidence>". Do not review anything else, do not run the full test suite (you may run one targeted test per item if it is cheap). Max 40 lines.
First line of the file must be exactly "FIXCHECK: OK" (all DONE) or "FIXCHECK: GAPS" (any GAP or UNCLEAR).
FXP
  o=$(REV_TURNS=25 python3 $RV/enqueue-review-w3.py revfx-$job $RV/PROMPT_revfx-$job.md $W 25 sonnet medium 2>&1); echo "revfx-$job: $o $(date)"
  case "$o" in queued*) ;; *) echo "fixcheck: could not queue, skipped (not counted)"; return 0;; esac
  python3 - "$ctr" "$job" "$H" <<'PY'
import json,sys,time
p,job,h=sys.argv[1:4]
try: d=json.load(open(p))
except Exception: d={"count":0,"limit":3,"runs":[],"note":"Sarge ruling 3 (Nov 28): about $0.50 Sonnet check between fix rounds; trial on next 3 fix rounds; compare the cost with the review findings it predicted."}
d["count"]=d.get("count",0)+1; d["runs"].append({"job":job,"head":h,"started":time.strftime("%Y-%m-%d %H:%M")})
json.dump(d,open(p,"w"),indent=1)
PY
  ( "$JQ" tick >/dev/null 2>&1 & )
  nf=$ND/revfx-$job.md; local k=0
  until [ -f $nf ] && [ $nf -nt $T0 ]; do sleep "$POLL"; k=$((k+1)); [ $((k % 5)) = 0 ] && "$JQ" tick >/dev/null 2>&1; [ $k -gt 60 ] && { echo "fixcheck: not finished in 60 min, continuing without it"; return 0; }; done
  sleep 10
  echo "fixcheck: $(head -1 $RV/fixcheck-$job.md 2>/dev/null || echo 'no report') ($n+1/3 trial runs) $(date)"
}
fixcheck_trial || echo "fixcheck_trial error (ignored)"

if [ "$mode" = og ]; then
  python3 mkrev.py $job $BASE..$H claude-opus-high-c1 "$bl" c1 >/dev/null; cat $ADD >> PROMPT_revc1-$job.md
  write_c1_focus PROMPT_revc1-$job.md
  python3 mkrev.py $job $BASE..$H grok-4.7-high "$bl" grok >/dev/null; cat $ADD >> PROMPT_revgrok-$job.md
  write_c2_focus PROMPT_revgrok-$job.md
  TYPES="c1 grok"
elif [ "$mode" = cs ] || [ "$mode" = co ]; then
  python3 mkrev.py $job $BASE..$H claude-${CLAUDE_REV_MODEL}-high-c1 "$bl" c1 >/dev/null; cat $ADD >> PROMPT_revc1-$job.md
  write_single_focus PROMPT_revc1-$job.md
  TYPES=c1
elif [ "$mode" = x ]; then
  python3 mkrev.py $job $BASE..$H codex-gpt-6.2-astra-ultra "$bl" codex >/dev/null; cat $ADD >> PROMPT_revcodex-$job.md
  write_single_focus PROMPT_revcodex-$job.md
  TYPES=codex
else
  python3 mkrev.py $job $BASE..$H grok-4.7-high "$bl" grok >/dev/null; cat $ADD >> PROMPT_revgrok-$job.md
  write_single_focus PROMPT_revgrok-$job.md
  TYPES=grok
fi

for t in $TYPES; do
  keep $t && { echo "rev$t-$job: kept (KEEP_TYPES), not re-run"; continue; }
  if [ "$t" = grok ]; then
    if launch_grok_review revgrok-$job $RV/PROMPT_revgrok-$job.md $W; then
      echo "revgrok-$job: Grok review started via $GROK_VIA $(date)"
      gate_begin grok
    else
      fallback_grok
    fi
  elif [ "$t" = codex ]; then
    if launch_codex revcodex-$job $RV/PROMPT_revcodex-$job.md $W; then
      echo "revcodex-$job: Codex review started $(date)"
      gate_begin codex
    else
      echo "revcodex-$job: codexjob failed to start; falling back to Claude Opus high $(date)"
      fallback_grok
    fi
  else
    launch_claude rev$t-$job $RV/PROMPT_rev$t-$job.md $W $CLAUDE_REV_MODEL high \
      || { if [ "$CLAUDE_REV_MODEL" != opus ]; then echo "rev$t-$job: $CLAUDE_REV_MODEL could not be queued; falling back to Opus high $(date)"; CLAUDE_REV_MODEL=opus; launch_claude rev$t-$job $RV/PROMPT_rev$t-$job.md $W opus high; else false; fi; } \
      || stopnotify failed "rev$t-$job could not be queued"
    gate_begin "$t"
  fi
done
echo "$H" > $RV/.lastreviewed-$job
echo "reviews launched on $BASE..$H $(date); waiting for verdicts ($TYPES) before any merge test"

V=""; BAD=""; EMPTY_TAGS=""
# Snapshot TYPES into a word list we can extend if fallback happens during wait
wait_tags="$TYPES"
# If fallback already replaced grok at launch, wait_tags is already updated.
for t in $wait_tags; do
  nf=$ND/rev$t-$job.md; n=0
  if keep $t; then
    rf=$RV/$job.$t.md; v=$(grep -m1 -oE 'VERDICT:[* ]*(PASS WITH NOTES|PASS|FIX NEEDED)' $rf 2>/dev/null | sed -E 's/VERDICT:[* ]*//')
    echo "rev$t-$job verdict (kept): ${v:-none} $(date)"; V="$V $t=${v:-none}"
    case "$v" in "PASS"|"PASS WITH NOTES") ;; *) BAD="$BAD rev$t=${v:-none} (reviews/$job.$t.md)";; esac
    gate_end "$t" "$rf"
    continue
  fi
  until [ -f $nf ] && [ $nf -nt $T0 ]; do
    sleep "$POLL"; n=$((n+1))
    [ $((n % 5)) = 0 ] && "$JQ" tick >/dev/null 2>&1
    [ $n -gt 1440 ] && stopnotify failed "rev$t-$job still not finished after 24 h"
  done
  sleep "$SETTLE"
  # Cursor usage/limit after a "successful" start: fall back once, then wait on the Claude review.
  if [ "$t" = grok ] && cursor_usage_hit "$nf"; then
    echo "revgrok-$job: usage/limit error in notify or log $(date)"
    mv -f "$nf" "$nf.limit-$(date +%H%M).md" 2>/dev/null || true
    gate_end grok "$RV/$job.grok.md" "$T0"
    if [ "$GROK_VIA" = grokjob ] && launch_cursor revgrok-$job $RV/PROMPT_revgrok-$job.md $W; then
      GROK_VIA=cursor; echo "revgrok-$job: grokjob hit a usage/balance limit; relaunched on Cursor Grok-high $(date)"
      T0=$RV/.chain-$NAME.t0; touch $T0
      gate_begin grok
    else
      fallback_grok
      t=$GROK_FALLBACK_TAG
    fi
    nf=$ND/rev$t-$job.md; n=0
    until [ -f $nf ] && [ $nf -nt $T0 ]; do
      sleep "$POLL"; n=$((n+1))
      [ $((n % 5)) = 0 ] && "$JQ" tick >/dev/null 2>&1
      [ $n -gt 1440 ] && stopnotify failed "rev$t-$job (fallback) still not finished after 24 h"
    done
    sleep "$SETTLE"
  fi
  rf=$RV/$job.$t.md
  if ! { [ -f $rf ] && [ $rf -nt $T0 ]; }; then
    lg=$(grep -m1 -oE '/home/vdroners/claude-jobs/[0-9-]+-rev'$t'-'$job'\.log' $nf)
    [ -z "$lg" ] && lg=$(grep -m1 -oE '/home/vdroners/claude-jobs/[0-9-]+-(cursor|grok|codex)-rev'$t'-'$job'\.log' $nf)
    [ -n "$lg" ] && [ -f "$lg" ] && python3 $RV/verdict-from-log.py "$lg" $rf && echo "rev$t-$job: report recovered from $lg"
  fi
  if [ -f $rf ] && [ $rf -nt $T0 ]; then
    v=$(grep -m1 -oE 'VERDICT:[* ]*(PASS WITH NOTES|PASS|FIX NEEDED)' $rf | sed -E 's/VERDICT:[* ]*//')
  else v="no report ($(grep -m1 Status: $nf | sed 's/- //'))"; fi
  echo "rev$t-$job verdict: ${v:-none} $(date)"
  case "$v" in
    "no report"*)
      gate_end "$t" "$rf" "$T0"
      EMPTY_TAGS="$EMPTY_TAGS $t"
      continue
      ;;
  esac
  V="$V $t=${v:-none}"
  case "$v" in "PASS"|"PASS WITH NOTES") ;; *) BAD="$BAD rev$t=${v:-none} (reviews/$job.$t.md)";; esac
  gate_end "$t" "$rf" "$T0"
done
# Empty-report auto-retry, once per review (routing v2).
for t in $EMPTY_TAGS; do
  echo "rev$t-$job: empty report; auto-retry once $(date)"
  T1=$RV/.chain-$NAME.t1; touch $T1; sleep 2
  mv -f $ND/rev$t-$job.md $ND/rev$t-$job.md.empty-$(date +%H%M).md 2>/dev/null || true
  if [ "$t" = grok ]; then
    if launch_grok_review revgrok-$job $RV/PROMPT_revgrok-$job.md $W; then
      gate_begin grok
    else
      fallback_grok
      t=$GROK_FALLBACK_TAG
    fi
  elif [ "$t" = codex ]; then
    if launch_codex revcodex-$job $RV/PROMPT_revcodex-$job.md $W; then
      gate_begin codex
    else
      fallback_grok
      t=$GROK_FALLBACK_TAG
    fi
  else
    rm_=opus; [ "$mode" = g ] && rm_=sonnet   # cs: an empty Sonnet report retries on Opus (the Opus fallback); co: Opus again
    CLAUDE_REV_MODEL=$rm_
    launch_claude rev$t-$job $RV/PROMPT_rev$t-$job.md $W $rm_ high || stopnotify failed "retry of rev$t-$job could not be queued"
    gate_begin "$t"
  fi
  nf=$ND/rev$t-$job.md; n=0
  until [ -f $nf ] && [ $nf -nt $T1 ]; do
    sleep "$POLL"; n=$((n+1)); [ $((n % 5)) = 0 ] && "$JQ" tick >/dev/null 2>&1
    [ $n -gt 1440 ] && stopnotify failed "retry of rev$t-$job still not finished after 24 h"
  done
  sleep "$SETTLE"; rf=$RV/$job.$t.md
  if ! { [ -f $rf ] && [ $rf -nt $T1 ]; }; then
    lg=$(grep -m1 -oE '/home/vdroners/claude-jobs/[0-9-]+-(cursor-|grok-|codex-)?rev'$t'-'$job'\.log' $nf)
    [ -n "$lg" ] && [ -f "$lg" ] && python3 $RV/verdict-from-log.py "$lg" $rf && echo "rev$t-$job: report recovered from $lg"
  fi
  if [ -f $rf ] && [ $rf -nt $T1 ]; then
    v=$(grep -m1 -oE 'VERDICT:[* ]*(PASS WITH NOTES|PASS|FIX NEEDED)' $rf | sed -E 's/VERDICT:[* ]*//')
  else v="no report after retry ($(grep -m1 Status: $nf | sed 's/- //'))"; fi
  echo "rev$t-$job verdict after retry: ${v:-none} $(date)"; V="$V $t=${v:-none}"
  case "$v" in "PASS"|"PASS WITH NOTES") ;; *) BAD="$BAD rev$t=${v:-none} (reviews/$job.$t.md)";; esac
  gate_end "$t" "$rf" "$T1"
done
[ -n "$BAD" ] && stopnotify review_fix_needed "$job @ $H:$BAD; all verdicts:$V; merge test NOT started"
echo "all reviews pass:$V $(date)"
# merge-test, serialized with chain-w2.sh via the same lock
RR_MERGE=$(rr_begin "$FAM" "$job" merge_test "" "")
exec 9>$RV/.mc-w2.lock; echo "waiting for merge-test lock $(date)"; flock 9
cd $REPO; M=$(git rev-parse --short=9 main); T=$(git merge-tree --write-tree main $BR) || { echo "merge-tree conflict with main $M"; stopnotify conflict "$job merge-tree conflict with main $M"; }
C=$(git commit-tree $T -p main -p $BR -m "tmp merge-test main+$job (not a branch)"); echo "tmp commit $C on main $M tree $T"
MC=${CHAIN_MC:-/media/4TB/wt/mc-$job}
if [ -d $MC ]; then git -C $MC checkout -q --detach $C; else git worktree add -q --detach $MC $C 2>&1 | grep -v -e pointer -e portable.zip; fi
for a in $(ls apps); do [ -d apps/$a/node_modules ] && ! git ls-files --error-unmatch apps/$a/node_modules >/dev/null 2>&1 && [ ! -e $MC/apps/$a/node_modules ] && ln -sfn $REPO/apps/$a/node_modules $MC/apps/$a/node_modules; done
echo "mc worktree $(git -C $MC log -1 --format=%h) status $(git -C $MC status --short | wc -l)"
cd $MC && "$FASTTEST" --full > $RV/mc-$job.fasttest-full.log 2>&1; echo EXIT=$? >> $RV/mc-$job.fasttest-full.log
echo "fasttest done $(date)"; bash $RV/cmp.sh $RV/mc-$job.fasttest-full.log
bash $RV/gwfull.sh $MC $RV/mc-$job.gw-full.log
echo "gateway done $(date)"
GWD=$(python3 $RV/gwdiff.py $RV/baseline/gw-baseline-all.failed $RV/mc-$job.gw-full.log.failed); echo "$GWD"
VTN=$(bash $RV/cmp.sh $RV/mc-$job.fasttest-full.log | sed -n '/new failures vs baseline:/,/baseline failures now passing:/p' | grep -vc -e 'new failures vs baseline:' -e 'baseline failures now passing:' -e '^$')
GWN=$(echo "$GWD" | sed -n 's/^NEW gateway test failures vs baseline: //p')
echo "DONE (no merge) $(date)"
mf=$RV/$job.merge_test.md
if [ "${VTN:-0}" != 0 ] || [ "${GWN:-0}" != 0 ]; then
  printf 'VERDICT: FIX NEEDED\n' > "$mf"
else
  printf 'VERDICT: PASS\n' > "$mf"
fi
if [ -f "$mf" ] && grep -q 'VERDICT:' "$mf"; then
  rr_end "$RR_MERGE" ok
else
  echo "gate ran, no record (merge_test) $(date)"
  rr_end "$RR_MERGE" failed harness launcher "gate ran, no record"
fi
RR_MERGE=""
NOTIFIED=1; python3 $RV/chain-notify.py chain-$NAME merge_test_done "$job @ $H reviews:$V; merge test on main $M done: new fasttest names ${VTN:-?}, new gateway tests ${GWN:-?}; see reviews/chain-$NAME.log" >/dev/null
