#!/bin/bash
# joblock.sh : slot locks for ccjob / grokjob / cursorjob / codexjob (Sarge OK 2026-11-15 09:16 PT:
# "Parallel, up to 3 jobs on separate branches"; raised 2026-11-30 12:36 PT to
# grok=5, cursor=3, claude=0 until Thu Dec 3; ALF-50 2026-12-02 added codex family, default 5).
# Source it (functions below) or run it: joblock.sh rtk-add|rtk-del <pid> <tool> | status
#
# Slots: 1 = ~/claude-jobs/.lock (legacy path), 2 = .lock.s2, 3 = .lock.s3 ...
# Each slot: <lock> (pid), <lock>.name ("tool:name"), <lock>.dir (worktree dirs, one per line).
# A slot is free if its lock file is missing or its pid is dead.
# Family caps (defaults): JOB_MAX_GROK=20, JOB_MAX_CURSOR=5, JOB_MAX_CLAUDE=2, JOB_MAX_CODEX=1.
# Claude is also capped at JOB_MAX_CLAUDE_PER_PROFILE (default 1) for tags
# claude:p1:<name> and claude:p2:<name> (Sarge 2026-12-02 8:11 AM PT: one job
# at a time on the low-usage accounts, per Claude profile, any model).
# JOB_MAX_SLOTS default is the sum of those (28 historical; now 20+5+2+1=28)
# and is the number of physical slot files; a 21st grok job is blocked even if
# cursor slots are free.
# JOB_MAX_SLOTS=1 still restores a single shared slot if set explicitly.
# Guards: BLOCKED if all physical slots are busy, if the family cap is reached, if a
# live job uses the same worktree/dir (from <lock>.dir, else /proc/<pid>/cwd), or if
# a live job already has the same name.
# JOBLOCK_DIR overrides ~/claude-jobs (tests only).


joblock_jobs_dir() { printf '%s\n' "${JOBLOCK_DIR:-$HOME/claude-jobs}"; }
joblock_family_max() {
  local fam=$1 m
  case "$fam" in
    grok) m=${JOB_MAX_GROK:-20} ;;  # Sarge 2026-12-01 8:25 AM PT: raise to 20 (was 14; 7:49 AM PT lift from 5)
    cursor) m=${JOB_MAX_CURSOR:-5} ;;  # Sarge pre-approved up to 5 when gates back up (2026-12-01 7:57 AM PT; was 3)
    claude) m=${JOB_MAX_CLAUDE:-2} ;;  # two profiles, one job each (Sarge 2026-12-02 8:11 AM)
    codex) m=${JOB_MAX_CODEX:-1} ;;  # Sarge 2026-12-02 8:11 AM PT: ChatGPT Plus, one job at a time (was 5)
    *) m="" ;;
  esac
  case "$m" in ''|*[!0-9]*) m=0 ;; esac
  echo "$m"
}
joblock_tag_family() {
  case "$1" in
    grok:*) echo grok ;;
    cursor:*) echo cursor ;;
    claude:*) echo claude ;;
    codex:*) echo codex ;;
    *) echo other ;;
  esac
}

# Claude profile from a lock tag: claude:p1:foo -> p1. Empty if unscoped (legacy).
joblock_claude_profile() {
  case "$1" in
    claude:p1:*) echo p1 ;;
    claude:p2:*) echo p2 ;;
    *) echo "" ;;
  esac
}
joblock_max() {
  local m=${JOB_MAX_SLOTS:-} g c l x
  if [ -z "$m" ]; then
    g=$(joblock_family_max grok); c=$(joblock_family_max cursor); l=$(joblock_family_max claude); x=$(joblock_family_max codex)
    m=$((g + c + l + x))
  fi
  case "$m" in ''|*[!0-9]*|0) m=8 ;; esac
  echo "$m"
}
# Slots scanned for liveness: at least 3 so a lower JOB_MAX_SLOTS still sees every running job,
# and up to the highest existing .lock.sN so a default launcher/status still sees a slot-4+ job
# started with JOB_MAX_SLOTS>3 (2026-11-15 4th slot). Also at least joblock_max so new
# grok/cursor slots 4..8 are visible.
joblock_scan() {
  local m f k; m=$(joblock_max); [ "$m" -lt 3 ] && m=3
  for f in "$(joblock_jobs_dir)"/.lock.s*; do
    k=${f##*.lock.s}; case "$k" in ''|*[!0-9]*) continue ;; esac
    [ "$k" -gt "$m" ] && m=$k
  done
  echo "$m"
}
joblock_slot_path() {
  local d; d=$(joblock_jobs_dir)
  if [ "$1" = 1 ]; then echo "$d/.lock"; else echo "$d/.lock.s$1"; fi
}
joblock_pid() { local p; p=$(head -1 "$1" 2>/dev/null | tr -d '[:space:]'); case "$p" in ''|*[!0-9]*) return 1 ;; esac; echo "$p"; }
joblock_live() { local p; p=$(joblock_pid "$1") || return 1; kill -0 "$p" 2>/dev/null; }
joblock_norm() { readlink -f "$1" 2>/dev/null || echo "$1"; }
# Dirs a live slot is using: its .dir file, else the cwd of its pid (pre-slot jobs).
joblock_slot_dirs() {
  local l=$1 p
  if [ -s "$l.dir" ]; then cat "$l.dir"; return; fi
  p=$(joblock_pid "$l") && readlink -f "/proc/$p/cwd" 2>/dev/null
}
# Print every live slot: "<lock path>\t<name>"
joblock_list_live() {
  local i l n; n=$(joblock_scan)
  for i in $(seq 1 "$n"); do
    l=$(joblock_slot_path "$i")
    joblock_live "$l" && printf '%s\t%s\n' "$l" "$(cat "$l.name" 2>/dev/null || echo '?')"
  done
  return 0
}
# Count live slots whose .name starts with <prefix>, excluding lock path <self> (may be empty).
joblock_count_prefix() {
  local pfx=$1 self=$2 c=0 l nm
  while IFS=$'\t' read -r l nm; do
    [ -n "$l" ] || continue
    [ "$l" = "$self" ] && continue
    case "$nm" in "$pfx"*) c=$((c + 1)) ;; esac
  done < <(joblock_list_live)
  echo "$c"
}
# joblock_acquire <owner-pid> <tool:name> <dir> [extra dir ...]
# On success prints the chosen lock path and writes pid/.name/.dir there (owner-pid holds it
# until the tmux job overwrites the pid). On failure prints a BLOCKED line and returns 2.
joblock_acquire() {
  local owner=$1 tag=$2; shift 2
  local d jd max scan i l live=0 free="" names="" want=() x y nm
  local fam fmax flive=0
  jd=$(joblock_jobs_dir); mkdir -p "$jd"
  for d in "$@"; do [ -n "$d" ] && want+=("$(joblock_norm "$d")"); done
  max=$(joblock_max); scan=$(joblock_scan)
  fam=$(joblock_tag_family "$tag"); fmax=$(joblock_family_max "$fam")
  exec 8>>"$jd/.lock.select"; flock -w 15 8 || true
  for i in $(seq 1 "$scan"); do
    l=$(joblock_slot_path "$i")
    if joblock_live "$l"; then
      live=$((live + 1))
      nm=$(cat "$l.name" 2>/dev/null || echo '?')
      names="${names:+$names, }slot$i=$nm"
      case "$nm" in "$fam":*) flive=$((flive + 1)) ;; esac
      if [ "${nm#*:}" = "${tag#*:}" ]; then
        echo "BLOCKED: a job named '${tag#*:}' is already running (slot$i=$nm)"; flock -u 8; exec 8>&-; return 2
      fi
      while read -r y; do
        [ -n "$y" ] || continue
        for x in "${want[@]}"; do
          if [ "$x" = "$y" ]; then
            echo "BLOCKED: same worktree $x already in use by slot$i=$nm (parallel jobs need their own worktree)"; flock -u 8; exec 8>&-; return 2
          fi
        done
      done < <(joblock_slot_dirs "$l")
    elif [ -z "$free" ] && [ "$i" -le "$max" ]; then
      free=$l
    fi
  done
  if [ "$fam" != other ] && [ "$flive" -ge "$fmax" ]; then
    echo "BLOCKED: all $fmax $fam job slots busy ($names)"; flock -u 8; exec 8>&-; return 2
  fi
  # One live Claude job per profile (Sarge 2026-12-02 8:11 AM PT), any model.
  # Legacy tags (claude:<name> without :p1:/:p2:) count against every profile.
  if [ "$fam" = claude ]; then
    local pfx pmax plive=0 nm2
    pfx=$(joblock_claude_profile "$tag")
    pmax=${JOB_MAX_CLAUDE_PER_PROFILE:-1}
    case "$pmax" in ''|*[!0-9]*) pmax=1 ;; esac
    if [ -n "$pfx" ]; then
      while IFS=$'\t' read -r _ nm2; do
        [ -n "$nm2" ] || continue
        case "$nm2" in
          claude:p1:*|claude:p2:*)
            case "$nm2" in claude:"$pfx":*) plive=$((plive + 1)) ;; esac
            ;;
          claude:*) plive=$((plive + 1)) ;;
        esac
      done < <(joblock_list_live)
      if [ "$plive" -ge "$pmax" ]; then
        echo "BLOCKED: Claude profile ${pfx#p} already has a live job (cap $pmax per profile; $names)"
        flock -u 8; exec 8>&-; return 2
      fi
    fi
  fi
  if [ "$live" -ge "$max" ] || [ -z "$free" ]; then
    echo "BLOCKED: all $max job slots busy ($names)"; flock -u 8; exec 8>&-; return 2
  fi
  echo "$owner" > "$free"
  echo "$tag" > "$free.name"
  printf '%s\n' "${want[@]}" > "$free.dir"
  flock -u 8; exec 8>&-
  echo "$free"
}
# Slot number of a lock path (for the 'started' line).
joblock_slot_no() { case "$1" in *.lock) echo 1 ;; *.lock.s*) echo "${1##*.lock.s}" ;; *) echo '?' ;; esac; }
# After tmux new-window: wait (max ~10s) until the job has replaced <owner-pid> in <lock>.
joblock_wait_handoff() {
  local l=$1 owner=$2 i p
  for i in $(seq 1 50); do
    p=$(joblock_pid "$l") && [ "$p" != "$owner" ] && return 0
    sleep 0.2
  done
  echo "WARNING: job did not take over $l within 10s (slot frees when this launcher exits)" >&2
  return 1
}
# Repo version (fix/tower-twa-major-2, TWA-07): retry, then fail when the flock times out. The live file had lost this.
joblock_release() {
  local lock=$1 owner=$2 current="" tries=${JOBLOCK_RELEASE_TRIES:-3} wait_s=${JOBLOCK_RELEASE_WAIT:-5} attempt=0
  case "$tries" in ''|*[!0-9]*) tries=3 ;; esac
  case "$wait_s" in ''|*[!0-9]*) wait_s=5 ;; esac
  [ "$tries" -lt 1 ] && tries=1
  while [ "$attempt" -lt "$tries" ]; do
    attempt=$((attempt + 1))
    if (
      flock -w "$wait_s" 9 || exit 1
      [ -f "$lock" ] || exit 0
      current=""
      IFS=$' \t\n' read -r current _ < "$lock" 2>/dev/null || true
      if [ "$current" = "$owner" ]; then
        rm -f -- "$lock" "$lock.name" "$lock.dir"
        [ -e "$lock" ] && exit 1
        exit 0
      fi
      echo "joblock_release: $lock owned by $current; kept" >&2
      exit 0
    ) 9>>"$lock.flock"; then
      return 0
    fi
    [ "$attempt" -lt "$tries" ] && sleep 0.2
  done
  if [ -f "$lock" ]; then
    echo "joblock_release: flock failed; $lock kept" >&2
    return 1
  fi
  return 0
}
# ~/claude-jobs/.rtk-job: one "<pid> <tool>" line per job using the RTK flag (read by rtk-job-hook).
joblock_rtk_add() {
  local f; f="$(joblock_jobs_dir)/.rtk-job"
  ( flock -w 10 9 || true; echo "$1 $2" >> "$f" ) 9>>"$f.flock"
}
joblock_rtk_del() {
  local f; f="$(joblock_jobs_dir)/.rtk-job"
  ( flock -w 10 9 || true
    [ -f "$f" ] || exit 0
    grep -vx "$1 $2" "$f" > "$f.tmp" 2>/dev/null
    # drop dead pids too
    : > "$f.tmp2"; while read -r p t _; do [ -n "$p" ] && kill -0 "$p" 2>/dev/null && echo "$p $t" >> "$f.tmp2"; done < "$f.tmp"
    if [ -s "$f.tmp2" ]; then mv "$f.tmp2" "$f"; else rm -f "$f" "$f.tmp2"; fi
    rm -f "$f.tmp" ) 9>>"$f.flock"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  case "${1:-}" in
    rtk-add) joblock_rtk_add "$2" "$3" ;;
    rtk-del) joblock_rtk_del "$2" "$3" ;;
    release) joblock_release "$2" ;;
    status|"")
      echo "max slots: $(joblock_max) (grok=$(joblock_family_max grok) cursor=$(joblock_family_max cursor) claude=$(joblock_family_max claude) codex=$(joblock_family_max codex))"
      joblock_list_live
      ;;
    *) echo "usage: joblock.sh status | rtk-add <pid> <tool> | rtk-del <pid> <tool> | release <lock>"; exit 1 ;;
  esac
fi
