#!/bin/bash
# Install the repo launcher copies over the live scripts.
# Default is --dry-run. --apply refuses unless the slot locks are idle,
# the claw-jobs lock can be taken, no fu-queue/launch-fu process is running,
# and every live file still matches the sha256 in SOURCES.md.
# Test with INSTALL_HOME pointing at a temp directory. Do not point it at
# the real home from a fixture.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
REPO=${INSTALL_REPO:-$(readlink -f "$HERE/../../..")}
ROOT_HOME=${INSTALL_HOME:-$HOME}
PS_BIN=${INSTALL_PS:-ps}
SOURCES=$HERE/SOURCES.md
DATE=$(TZ=America/Los_Angeles date +%Y%m%d)

mode=dry-run
nflag=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) mode=dry-run; nflag=$((nflag + 1)) ;;
    --apply) mode=apply; nflag=$((nflag + 1)) ;;
    --rollback) mode=rollback; nflag=$((nflag + 1)) ;;
    *) echo "usage: install.sh [--dry-run|--apply|--rollback]" >&2; exit 2 ;;
  esac
  shift
done
if [ "$nflag" -gt 1 ]; then
  echo "pass only one of --dry-run, --apply, --rollback" >&2
  exit 2
fi

expand_live() {
  case "$1" in
    '~/'*) printf '%s\n' "$ROOT_HOME/${1#\~/}" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

# repo-relative path, live path as written in SOURCES, sha256
map_rows() {
  while IFS= read -r line; do
    case "$line" in
      '| `tools/workboard/launcher/'*) ;;
      *) continue ;;
    esac
    line=${line#| \`}
    repo=${line%%\`*}
    rest=${line#*\` | \`}
    live=${rest%%\`*}
    rest=${rest#*\` | \`}
    hash=${rest%%\`*}
    printf '%s\t%s\t%s\n' "$repo" "$live" "$hash"
  done < "$SOURCES"
}

# Files that did not exist at the baseline. They sit beside the launcher
# that execs them. A marker next to a new file tells rollback to remove it.
new_rows() {
  printf '%s\t%s\n' "tools/workboard/launcher/runrecord.py" "$ROOT_HOME/.local/bin/runrecord.py"
  printf '%s\t%s\n' "tools/workboard/launcher/runrecord_hook.sh" "$ROOT_HOME/.local/bin/runrecord_hook.sh"
  # WP-S2: the overage-approval reader cursorjob (and codexjob, ccprofile.py, ccguard.py) runs.
  printf '%s\t%s\n' "tools/workboard/launcher/overage_approval.py" "$ROOT_HOME/.local/bin/overage_approval.py"
  printf '%s\t%s\n' "tools/workboard/launcher/runrecord.py" "$ROOT_HOME/claw/bin/runrecord.py"
  printf '%s\t%s\n' "tools/workboard/launcher/runrecord.py" "$ROOT_HOME/claude-jobs/reviews/runrecord.py"
}

slot_busy() {
  local f base pid
  [ -d "$ROOT_HOME/claude-jobs" ] || return 1
  for f in "$ROOT_HOME/claude-jobs"/.lock "$ROOT_HOME/claude-jobs"/.lock.s[0-9] "$ROOT_HOME/claude-jobs"/.lock.s[0-9][0-9]; do
    [ -f "$f" ] || continue
    base=$(basename "$f")
    case "$base" in
      .lock|.lock.s[0-9]|.lock.s[0-9][0-9]) ;;
      *) continue ;;
    esac
    pid=$(head -n 1 "$f" 2>/dev/null | tr -d '[:space:]' || true)
    case "$pid" in
      ''|*[!0-9]*) continue ;;
    esac
    if kill -0 "$pid" 2>/dev/null; then
      echo "slot lock holds a live pid: $f ($pid)" >&2
      return 0
    fi
  done
  return 1
}

claw_lock_free() {
  local lockf=$ROOT_HOME/claw-jobs/.lock
  if [ ! -e "$lockf" ]; then
    return 0
  fi
  # flock(1) opens the file itself, so the lock dies with that process.
  if flock -n "$lockf" true; then
    return 0
  fi
  echo "claw-jobs lock is busy" >&2
  return 1
}

launcher_running() {
  local hit
  hit=$("$PS_BIN" -eo args 2>/dev/null | awk '
    {
      for (i = 1; i <= NF; i++) {
        b = $i
        sub(/.*\//, "", b)
        if (b == "fu-queue" || b == "launch-fu" || b == "launch-fu.sh") { print b; exit }
      }
    }') || true
  if [ -n "$hit" ]; then
    echo "fu-queue or launch-fu is running" >&2
    return 0
  fi
  return 1
}

guards_ok() {
  local bad=0
  if slot_busy; then bad=1; fi
  if ! claw_lock_free; then bad=1; fi
  if launcher_running; then bad=1; fi
  [ "$bad" -eq 0 ]
}

drift_lines() {
  local repo live hash dest got
  while IFS=$'\t' read -r repo live hash; do
    dest=$(expand_live "$live")
    if [ ! -f "$dest" ]; then
      echo "live file drifted since baseline: $live"
      continue
    fi
    got=$(sha256sum "$dest" | awk 'NR==1 { print $1 }')
    if [ "$got" != "$hash" ]; then
      echo "live file drifted since baseline: $live"
    fi
  done < <(map_rows)
}

latest_bak() {
  local dest=$1 found="" f
  for f in "$dest".bak-*-a0; do
    [ -f "$f" ] || continue
    found=$f
  done
  printf '%s\n' "$found"
}

if [ "$mode" = rollback ]; then
  if ! guards_ok; then
    echo "rollback refused; nothing restored" >&2
    exit 1
  fi
  restored=0
  while IFS=$'\t' read -r repo live hash; do
    dest=$(expand_live "$live")
    bak=$(latest_bak "$dest")
    if [ -z "$bak" ]; then
      echo "no A0 backup for $live" >&2
      exit 1
    fi
    cp -p "$bak" "$dest"
    echo "restored $live from $(basename "$bak")"
    restored=$((restored + 1))
  done < <(map_rows)
  while IFS=$'\t' read -r repo dest; do
    if [ -f "$dest.a0-new" ]; then
      rm -f "$dest" "$dest.a0-new"
      echo "removed new file $dest"
    elif [ -f "$dest" ]; then
      bak=$(latest_bak "$dest")
      if [ -n "$bak" ]; then
        cp -p "$bak" "$dest"
        echo "restored $dest from $(basename "$bak")"
      fi
    fi
  done < <(new_rows)
  echo "rollback restored $restored baseline files"
  exit 0
fi

render_units() {
  # Render the systemd unit templates with install-time paths. The committed
  # copies stay @…@ placeholders; the real paths exist only in the user unit
  # directory. Lab defaults resolve to /media/4TB/nc-tower and
  # /media/4TB/ops/workboard/commands, the same values the units baked in
  # before they were parameterized.
  local unit_dir=$REPO/tools/workboard/launcher/systemd
  local out_dir=$ROOT_HOME/.config/workboard/systemd
  mkdir -p "$out_dir"
  local tmpl rendered
  for tmpl in "$unit_dir"/*.service "$unit_dir"/*.path; do
    [ -f "$tmpl" ] || continue
    rendered=$(sed \
      -e "s|@INSTALL_HOME@|$ROOT_HOME|g" \
      -e "s|@INSTALL_REPO@|$REPO|g" \
      -e "s|@WORKBOARD_COMMANDS_DIR@|${WORKBOARD_COMMANDS_DIR:-/media/4TB/ops/workboard/commands}|g" \
      "$tmpl")
    printf '%s\n' "$rendered" > "$out_dir/$(basename "$tmpl")"
    echo "rendered $(basename "$tmpl") -> $out_dir/$(basename "$tmpl")"
  done
}

if ! guards_ok; then
  echo "$mode refused; no files changed" >&2
  exit 1
fi
drift=$(drift_lines || true)
if [ -n "$drift" ]; then
  printf '%s\n' "$drift" >&2
  echo "$mode refused; no files changed" >&2
  exit 1
fi

if [ "$mode" = dry-run ]; then
  while IFS=$'\t' read -r repo live hash; do
    dest=$(expand_live "$live")
    echo "would install $repo -> $live"
  done < <(map_rows)
  while IFS=$'\t' read -r repo dest; do
    echo "would install $repo -> $dest"
  done < <(new_rows)
  echo "would mkdir $ROOT_HOME/claude-jobs/runs"
  echo "dry-run: no files changed"
  exit 0
fi

# --apply
while IFS=$'\t' read -r repo live hash; do
  dest=$(expand_live "$live")
  mkdir -p "$(dirname "$dest")"
  bak=$dest.bak-$DATE-a0
  if [ ! -e "$bak" ]; then
    cp -p "$dest" "$bak"
  fi
  cp -p "$REPO/$repo" "$dest"
  echo "installed $live (backup $(basename "$bak"))"
done < <(map_rows)
while IFS=$'\t' read -r repo dest; do
  mkdir -p "$(dirname "$dest")"
  if [ -e "$dest" ] && [ ! -f "$dest.a0-new" ]; then
    bak=$dest.bak-$DATE-a0
    if [ ! -e "$bak" ]; then
      cp -p "$dest" "$bak"
    fi
    cp -p "$REPO/$repo" "$dest"
    echo "installed $dest (backup $(basename "$bak"))"
  else
    cp -p "$REPO/$repo" "$dest"
    : > "$dest.a0-new"
    echo "installed $dest (new)"
  fi
done < <(new_rows)
mkdir -p "$ROOT_HOME/claude-jobs/runs"
echo "mkdir $ROOT_HOME/claude-jobs/runs"
render_units
echo "apply complete"
