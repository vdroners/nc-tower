#!/bin/bash
# launch-fu.sh <n> <slug> [vue]  [FU_PREFIX=w5-audit; default w5-fu]  (Grok Bot, Sun Nov 29 2026; Sarge 10:55 AM PT pt2060u: one OpenClaw job per follow-up, graded alone)
# Cuts fix/<FU_PREFIX>-<n>-<slug> (default fix/w5-fu-<n>-<slug>) from current main into its own worktree, waits for the clawjob lock (clawjob runs ONE job at a time, flock)
# and a free builder slot (grokjob + clawjob < 3), then launches ONE clawjob pinned to zai/glm-4.7-flash (free, Z.ai, non-safety).
# clawjob --claude-notify writes ~/claude-jobs/notify/<name>.md and appends ~/claude-jobs/done.log on finish (wakes Alfred).
# Relaunch after a throttled try: REUSE=1 bash launch-fu.sh <n> <slug> [vue].
# No gate review is armed here (Claude weekly at 90%): Alfred picks the grader. Never merges or deploys.
# Exit 5 from clawjob is a rate-limit requeue: sleep FU_REQUEUE_WAIT (default 1800s), wait for the lock and a builder slot,
# then relaunch the SAME worktree and job dir with --resume. FU_REQUEUE_MAX (default 3) is the requeue cap; the last relaunch
# omits --requeue-ok so it ends with a normal notify.
# The script exits with clawjob's real rc on every launch path (a non-5 failure no longer falls through as 0).
# ABORT paths still exit 1 or 2. FU_REPO, FU_JOBS, FU_CLAWJOB, FU_LOCK and FU_BUILDERS override paths/slots for tests only.
# FU_FAIL_FAST=1 (Sarge 3:27 PM PT): pass --fail-fast, do not pass --requeue-ok, and do not loop.
# The launch runs once. Unset, the --requeue-ok loop is unchanged.
n=$1; slug=$2; vue=${3:-}
J=${FU_JOBS:-$HOME/claude-jobs}; R=${FU_REPO:-/media/4TB/nc-gcs}; CLAW=${FU_CLAWJOB:-/home/vdroners/claw/bin/clawjob}
LOCK=${FU_LOCK:-$HOME/claw-jobs/.lock}
PFX=${FU_PREFIX:-w5-fu}
[[ "$PFX" =~ ^[a-z0-9][a-z0-9-]{0,20}$ ]] || { echo "ABORT: bad FU_PREFIX '$PFX'" >&2; exit 2; }
N=$PFX-$n-$slug; WT=$R/.claude/worktrees/$N; BR=fix/$N
LOG=$J/launch-$N.log; exec >>$LOG 2>&1
PROMPT=$J/plans/CLAWPROMPT_$N.md
echo "armed $(date '+%F %T %Z') pid $$"
[ -f "$PROMPT" ] || { echo "ABORT: no prompt $PROMPT"; exit 1; }
if [ "${REUSE:-0}" = 1 ] && [ -d "$WT" ]; then
  # relaunch after a throttled/failed try: reuse the clean worktree only if it still sits on its recorded base; move the old job dir aside
  BASE=$(cat $J/.fu-base-$N 2>/dev/null)
  [ -n "$BASE" ] && [ "$(git -C $WT rev-parse --short=9 HEAD)" = "$BASE" ] && [ -z "$(git -C $WT status --porcelain)" ] || { echo "ABORT: REUSE needs a clean worktree at its recorded base"; exit 1; }
  [ -e "$HOME/claw-work/jobs/$N" ] && mv "$HOME/claw-work/jobs/$N" "$HOME/claw-work/jobs/$N.prev-$(date +%H%M)"
  for f in $HOME/claw-jobs/$N.log $HOME/claw-jobs/$N.json; do [ -e "$f" ] && mv "$f" "${f%.*}.prev-$(date +%H%M).${f##*.}"; done
  [ -e $J/notify/$N.md ] && mv $J/notify/$N.md $J/notify/$N.stale-$(date +%H%M).md
  echo "REUSE: worktree $WT at base $BASE"
else
[ -e "$WT" ] && { echo "ABORT: worktree exists (relaunch with REUSE=1)"; exit 1; }
[ -e "$HOME/claw-work/jobs/$N" ] && { echo "ABORT: jobdir exists"; exit 1; }
git -C $R show-ref --verify --quiet refs/heads/$BR && { echo "ABORT: branch $BR exists"; exit 1; }
[ -e $J/notify/$N.md ] && mv $J/notify/$N.md $J/notify/$N.stale-$(date +%H%M).md
BASE=$(git -C $R rev-parse --short=9 main)
wtout=$(git -C $R worktree add -q -b $BR $WT main 2>&1); wtrc=$?
if [ "$wtrc" -ne 0 ]; then
  echo "ABORT: git worktree add failed (rc=$wtrc): $(printf '%s\n' "$wtout" | grep -v "Updating files" | tail -3)"; exit 1
fi
[ -d "$WT" ] || { echo "ABORT: worktree add reported success but $WT is missing"; exit 1; }
for nm in $R/apps/*/node_modules; do [ -d "$nm" ] || continue; a=$(basename "$(dirname "$nm")"); [ -e "$WT/apps/$a/node_modules" ] || ln -s "$nm" "$WT/apps/$a/node_modules"; done
fi
echo "$BASE" > $J/.fu-base-$N
echo "worktree $WT branch $BR from main $BASE"
TASK=$J/.clawtask-$N.md
sed -e "s/cut from main \`11747ad16\`/cut from main \`$BASE\`/" -e "s/^Base: main \`11747ad16\`/Base: main \`$BASE\`/" "$PROMPT" > "$TASK"
builders() {
  if [ -n "${FU_BUILDERS+x}" ]; then echo "${FU_BUILDERS:-0}"; return; fi
  echo $(( $(pgrep -fc '^/bin/bash /home/vdroners/.local/bin/grokjob --_run') + $(pgrep -fc '^/usr/bin/python3 /home/vdroners/claw/bin/clawjob --name') ));
}
SEED=(); PYX=""
if [ "$vue" = vue ]; then SEED=(--seed-deps $R/apps/nc_gcs/node_modules:apps/nc_gcs/node_modules); PYX=test_pf_clear_armed_refusal_u05.py; fi
rqmax=${FU_REQUEUE_MAX:-3}
rqwait=${FU_REQUEUE_WAIT:-1800}
slotwait=${FU_SLOT_WAIT:-30}
failfast=${FU_FAIL_FAST:-0}
requeues=0
rc=0
while true; do
  until flock -n "$LOCK" true && [ "$(builders)" -lt 3 ]; do sleep "$slotwait"; done
  [ -z "$(git -C $WT status --porcelain)" ] || { echo "ABORT: worktree not clean"; exit 1; }
  extra=()
  if [ "$requeues" -gt 0 ]; then extra+=(--resume); fi
  if [ "$failfast" = 1 ]; then extra+=(--fail-fast)
  elif [ "$requeues" -lt "$rqmax" ]; then extra+=(--requeue-ok); fi
  echo "launching $N at $(date '+%F %T %Z') (builders before: $(builders))"
  "$CLAW" --name $N --prompt-file "$TASK" --repo $WT --ref $BR --model zai/glm-4.7-flash \
    --claude-notify --import-worktree $WT --timeout 3600 --max-denied 8 \
    --gitleaks-allow $HOME/claw/config/gitleaks-allow-nc-gcs.txt "${SEED[@]}" \
    --post-import-cmd "$J/fu-post.sh $WT $N $BASE $BR $PYX" "${extra[@]}"
  rc=$?
  echo "clawjob exit $rc at $(date '+%F %T %Z')"
  if [ "$failfast" = 1 ]; then break; fi
  if [ "$rc" -ne 5 ] || [ "$requeues" -ge "$rqmax" ]; then break; fi
  requeues=$((requeues + 1))
  echo "REQUEUED $requeues/$rqmax at $(date '+%F %T %Z'); next try after ${rqwait}s"
  sleep "$rqwait"
done
exit "$rc"
