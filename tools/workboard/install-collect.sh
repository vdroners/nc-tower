#!/bin/bash
# Install the work board collector and its user systemd units.
# Default is dry-run. --apply writes under INSTALL_HOME (default: $HOME):
#   ~/.local/bin/workboard-collect          (copy of tools/workboard/collect.py)
#   ~/.config/systemd/user/nc-tower-workboard.service
#   ~/.config/systemd/user/nc-tower-workboard.timer
#   ~/.config/workboard/collect.env         (PYTHONPATH for that checkout)
# and reloads the user service manager. It never enables the timer.
#
# INSTALL_HOME            home to write (tests point this at a temp directory)
# INSTALL_REPO            checkout whose collect.py and modules are used
# INSTALL_SYSTEMCTL       absolute path used instead of systemctl (tests)
# WORKBOARD_BOARD_PATH    board file recorded in collect.env
#                         (default: /media/4TB/ops/state/workboard.json)
set -euo pipefail

HERE=$(dirname "$(readlink -f "$0")")
REPO=${INSTALL_REPO:-$(readlink -f "$HERE/../..")}
ROOT_HOME=${INSTALL_HOME:-${HOME:-}}
BOARD=${WORKBOARD_BOARD_PATH:-/media/4TB/ops/state/workboard.json}

mode=dry-run
if [ $# -gt 1 ]; then
  echo "usage: install-collect.sh [--dry-run|--apply]" >&2
  exit 2
fi
if [ $# -eq 1 ]; then
  case "$1" in
    --dry-run) mode=dry-run ;;
    --apply) mode=apply ;;
    *) echo "usage: install-collect.sh [--dry-run|--apply]" >&2; exit 2 ;;
  esac
fi

if [ -z "$ROOT_HOME" ] || [ "$ROOT_HOME" = / ]; then
  echo "refusing empty INSTALL_HOME" >&2
  exit 2
fi

# EnvironmentFile lines are not shell-quoted. A colon would also split PYTHONPATH.
check_env_token() {
  case "$1" in
    ''|*[[:space:]]*|*[\"\']*|*:*)
      echo "unsupported path for collect.env ($2)" >&2
      exit 2
      ;;
  esac
}
check_env_token "$REPO" INSTALL_REPO
check_env_token "$BOARD" WORKBOARD_BOARD_PATH
check_env_token "$ROOT_HOME" INSTALL_HOME

bin_dest=$ROOT_HOME/.local/bin/workboard-collect
unit_dir=$ROOT_HOME/.config/systemd/user
env_dest=$ROOT_HOME/.config/workboard/collect.env
src_unit=$REPO/tools/workboard/systemd

if [ "$mode" = dry-run ]; then
  echo "would install tools/workboard/collect.py -> $bin_dest"
  echo "would install tools/workboard/systemd/nc-tower-workboard.service -> $unit_dir/nc-tower-workboard.service"
  echo "would install tools/workboard/systemd/nc-tower-workboard.timer -> $unit_dir/nc-tower-workboard.timer"
  echo "would write $env_dest"
  echo "would daemon-reload"
  echo "dry-run: no files changed"
  exit 0
fi

reload_user_manager() {
  if [ -n "${INSTALL_SYSTEMCTL:-}" ]; then
    "$INSTALL_SYSTEMCTL" --user daemon-reload
    return
  fi
  if [ "$ROOT_HOME" != "${HOME:-}" ]; then
    echo "skip daemon-reload (INSTALL_HOME is not the login home)"
    return 0
  fi
  command systemctl --user daemon-reload
}

mkdir -p "$ROOT_HOME/.local/bin" "$unit_dir" "$(dirname "$env_dest")"
install -m 0755 "$REPO/tools/workboard/collect.py" "$bin_dest"
install -m 0644 "$src_unit/nc-tower-workboard.service" "$unit_dir/nc-tower-workboard.service"
install -m 0644 "$src_unit/nc-tower-workboard.timer" "$unit_dir/nc-tower-workboard.timer"
umask 022
cat > "$env_dest" << EOF
# Written by tools/workboard/install-collect.sh. Edit this file, or re-run
# the installer with INSTALL_REPO / WORKBOARD_BOARD_PATH, to point at another
# checkout. The systemd unit does not bake the checkout path.
# Lab default board: /media/4TB/ops/state/workboard.json
PYTHONPATH=$REPO/tools/workboard:$REPO
WORKBOARD_BOARD_PATH=$BOARD
EOF
chmod 0644 "$env_dest"
echo "installed $bin_dest"
echo "installed $unit_dir/nc-tower-workboard.service"
echo "installed $unit_dir/nc-tower-workboard.timer"
echo "wrote $env_dest"
reload_user_manager
echo "apply complete"
