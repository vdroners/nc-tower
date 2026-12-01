#!/usr/bin/env bash
# reset-openclaw-session.sh — archive OpenClaw sessions via the supported CLI.
#
# ALF-29: OpenClaw 2026.10.34 keeps sessions in SQLite
# (agents/<agent>/agent/openclaw-agent.sqlite). Editing that file while the
# gateway runs is unsafe and the old JSON session store is gone, so this helper
# drives `openclaw sessions archive` instead. It never stops, restarts or
# signals the gateway, never opens the SQLite file and never passes
# credentials: the CLI reads its own config.
#
# Usage:
#   reset-openclaw-session.sh [--dry-run] [--agent <id>] <key> [<key> ...]
#   reset-openclaw-session.sh [--dry-run] [--agent <id>] --all-talk-rooms
#
# Default agent: $OPENCLAW_AGENT, else the 2nd field of the key, else "main".
# Binary: $OPENCLAW_BIN (default: openclaw on PATH).

set -euo pipefail

OPENCLAW_BIN="${OPENCLAW_BIN:-openclaw}"
KEY_RE='^agent:[a-z0-9_-]+:[A-Za-z0-9:._-]{1,200}$'
TALK_MARKER=':nextcloud-talk:group:'

usage() {
  printf 'usage: %s [--dry-run] [--agent <id>] <key> [<key> ...]\n' \
    "${0##*/}" >&2
  printf '       %s [--dry-run] [--agent <id>] --all-talk-rooms\n' \
    "${0##*/}" >&2
  exit 2
}

die() {
  printf '%s\n' "$*" >&2
  exit 2
}

DRY_RUN=0
AGENT_OVERRIDE=""
ALL_TALK_ROOMS=0
KEYS=()

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --agent)
      [ "$#" -ge 2 ] || die "RESET_USAGE --agent needs a value"
      AGENT_OVERRIDE="$2"
      shift 2
      ;;
    --agent=*)
      AGENT_OVERRIDE="${1#--agent=}"
      shift
      ;;
    --all-talk-rooms)
      ALL_TALK_ROOMS=1
      shift
      ;;
    -h|--help)
      usage
      ;;
    --*)
      die "RESET_USAGE unknown option: $1"
      ;;
    *)
      KEYS+=("$1")
      shift
      ;;
  esac
done

if [ "$ALL_TALK_ROOMS" -eq 1 ]; then
  [ "${#KEYS[@]}" -eq 0 ] || die "RESET_USAGE --all-talk-rooms takes no keys"
elif [ "${#KEYS[@]}" -eq 0 ]; then
  die "RESET_USAGE no session key given"
fi

agent_for_key() {
  if [ -n "$AGENT_OVERRIDE" ]; then
    printf '%s' "$AGENT_OVERRIDE"
    return 0
  fi
  if [ -n "${OPENCLAW_AGENT:-}" ]; then
    printf '%s' "$OPENCLAW_AGENT"
    return 0
  fi
  local rest key_field
  rest="${1#agent:}"
  key_field="${rest%%:*}"
  if [ -n "$key_field" ]; then
    printf '%s' "$key_field"
  else
    printf 'main'
  fi
}

archive_keys() {
  local agent="$1"
  shift
  local rc=0
  local argv=("$OPENCLAW_BIN" sessions archive --agent "$agent" --json)
  if [ "$DRY_RUN" -eq 1 ]; then
    argv+=(--dry-run)
  fi
  argv+=("$@")
  "${argv[@]}" || rc=$?
  if [ "$rc" -ne 0 ]; then
    local k
    for k in "$@"; do
      printf 'RESET_FAIL %s rc=%s\n' "$k" "$rc" >&2
    done
    exit 1
  fi
  local k
  for k in "$@"; do
    if [ "$DRY_RUN" -eq 1 ]; then
      printf 'RESET_DRY %s\n' "$k"
    else
      printf 'RESET_OK %s\n' "$k"
    fi
  done
}

if [ "$ALL_TALK_ROOMS" -eq 1 ]; then
  agent="$(agent_for_key "")"
  list_rc=0
  list_json="$("$OPENCLAW_BIN" sessions list --agent "$agent" --json --limit all)" || list_rc=$?
  if [ "$list_rc" -ne 0 ]; then
    printf 'RESET_FAIL sessions-list rc=%s\n' "$list_rc" >&2
    exit 1
  fi
  talk_keys="$(printf '%s' "$list_json" | python3 -c '
import json
import sys

marker = ":nextcloud-talk:group:"
try:
    data = json.loads(sys.stdin.read())
except Exception:
    sys.exit(1)

if isinstance(data, dict):
    items = data.get("sessions") or []
elif isinstance(data, list):
    items = data
else:
    items = []

keys = []
for item in items:
    if not isinstance(item, dict):
        continue
    key = item.get("key") or item.get("sessionKey")
    if isinstance(key, str) and marker in key:
        keys.append(key)
sys.stdout.write("\n".join(keys))
')" || {
    printf 'RESET_FAIL sessions-list parse\n' >&2
    exit 1
  }
  talk_list=()
  while IFS= read -r line; do
    [ -n "$line" ] && talk_list+=("$line")
  done <<<"$talk_keys"

  if [ "${#talk_list[@]}" -eq 0 ]; then
    printf 'RESET_NONE\n'
    exit 0
  fi
  archive_keys "$agent" "${talk_list[@]}"
  exit 0
fi

for key in "${KEYS[@]}"; do
  if ! [[ "$key" =~ $KEY_RE ]]; then
    die "RESET_USAGE invalid session key: $key"
  fi
done

for key in "${KEYS[@]}"; do
  archive_keys "$(agent_for_key "$key")" "$key"
done
