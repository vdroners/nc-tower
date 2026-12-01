#!/bin/bash
# Dry-run and temp-HOME apply for the collector installer.
# Never writes the login home and never calls the live user manager.
set -euo pipefail

HERE=$(dirname "$(readlink -f "$0")")
REPO=$(readlink -f "$HERE/../../..")
INSTALL=$REPO/tools/workboard/install-collect.sh
UNIT_SRC=$REPO/tools/workboard/systemd
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/wb-install.XXXXXX")
echo "temp $ROOT"
HOME_A=$ROOT/home-a
HOME_B=$ROOT/home-b
GUARD=$ROOT/bin/systemctl
STUB=$ROOT/fake-systemctl
GUARD_LOG=$ROOT/live-systemctl.log
STUB_LOG=$ROOT/stub-systemctl.log
: > "$GUARD_LOG"
: > "$STUB_LOG"

mkdir -p "$ROOT/bin"
cat > "$GUARD" << 'EOF'
#!/bin/bash
echo "$*" >> "${INSTALL_GUARD_LOG:?}"
echo "live systemctl invoked: $*" >&2
exit 99
EOF
cat > "$STUB" << 'EOF'
#!/bin/bash
set -euo pipefail
echo "$*" >> "${INSTALL_SYSTEMCTL_LOG:?}"
case " $* " in
  *" enable "*|*" start "*|*" --now "*)
    echo "refusing $*" >&2
    exit 99
    ;;
esac
test "$1" = "--user"
test "$2" = "daemon-reload"
test "$#" -eq 2
EOF
chmod 755 "$GUARD" "$STUB"

stamp() {
  local f=$1
  if [ -e "$f" ]; then
    stat -c '%n %s %Y' "$f"
  else
    printf 'ABSENT %s\n' "$f"
  fi
}

REAL_FILES=(
  "$HOME/.local/bin/workboard-collect"
  "$HOME/.config/systemd/user/nc-tower-workboard.service"
  "$HOME/.config/systemd/user/nc-tower-workboard.timer"
  "$HOME/.config/workboard/collect.env"
)
BEFORE=$ROOT/before.txt
AFTER=$ROOT/after.txt
: > "$BEFORE"
: > "$AFTER"
for f in "${REAL_FILES[@]}"; do
  stamp "$f" >> "$BEFORE"
done

# Committed units carry the timer and niceness keys, and do not bake a checkout.
grep -q '^OnBootSec=60$' "$UNIT_SRC/nc-tower-workboard.timer"
grep -q '^OnUnitActiveSec=30s$' "$UNIT_SRC/nc-tower-workboard.timer"
grep -q '^AccuracySec=5s$' "$UNIT_SRC/nc-tower-workboard.timer"
grep -q '^Nice=10$' "$UNIT_SRC/nc-tower-workboard.service"
grep -q '^IOSchedulingClass=idle$' "$UNIT_SRC/nc-tower-workboard.service"
# User unit: User=/Group= fail with 216/GROUP under systemctl --user.
if grep -qE '^(User|Group)=' "$UNIT_SRC/nc-tower-workboard.service"; then
  echo "user unit must not set User=/Group=" >&2
  exit 1
fi
grep -q '^ExecStart=%h/.local/bin/workboard-collect$' "$UNIT_SRC/nc-tower-workboard.service"
if grep -q '/media/4TB/nc-tower' "$UNIT_SRC/nc-tower-workboard.service" "$UNIT_SRC/nc-tower-workboard.timer"; then
  echo "committed unit bakes a checkout path" >&2
  exit 1
fi
if grep -nE 'systemctl.*enable|systemctl.*start|--now' "$INSTALL" "$REPO/Makefile"; then
  echo "installer must not enable the timer" >&2
  exit 1
fi

# Env assignments first, then arguments that start with --.
run_install() {
  local assigns=() args=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --*) args+=("$1"); shift ;;
      *) assigns+=("$1"); shift ;;
    esac
  done
  env \
    -u WORKBOARD_BOARD_PATH \
    -u INSTALL_HOME \
    -u INSTALL_REPO \
    -u INSTALL_SYSTEMCTL \
    INSTALL_GUARD_LOG="$GUARD_LOG" \
    INSTALL_SYSTEMCTL_LOG="$STUB_LOG" \
    PATH="$ROOT/bin:$PATH" \
    "${assigns[@]}" \
    bash "$INSTALL" "${args[@]}"
}

# Default and an explicit dry-run print destinations and write nothing.
out=$(run_install --dry-run)
printf '%s\n' "$out" | grep -q "would install tools/workboard/collect.py -> $HOME/.local/bin/workboard-collect"
printf '%s\n' "$out" | grep -q "would install tools/workboard/systemd/nc-tower-workboard.service -> $HOME/.config/systemd/user/nc-tower-workboard.service"
printf '%s\n' "$out" | grep -q "would install tools/workboard/systemd/nc-tower-workboard.timer -> $HOME/.config/systemd/user/nc-tower-workboard.timer"
printf '%s\n' "$out" | grep -q "would write $HOME/.config/workboard/collect.env"
printf '%s\n' "$out" | grep -q 'would daemon-reload'
printf '%s\n' "$out" | grep -q 'dry-run: no files changed'
[ ! -e "$HOME_A/.local/bin/workboard-collect" ]

out=$(env -u INSTALL_HOME -u INSTALL_SYSTEMCTL -u WORKBOARD_BOARD_PATH \
  INSTALL_GUARD_LOG="$GUARD_LOG" \
  PATH="$ROOT/bin:$PATH" \
  make -C "$REPO" workboard-install)
printf '%s\n' "$out" | grep -q 'dry-run: no files changed'
printf '%s\n' "$out" | grep -q "would install tools/workboard/collect.py -> $HOME/.local/bin/workboard-collect"

out=$(env -u INSTALL_HOME -u INSTALL_SYSTEMCTL \
  INSTALL_GUARD_LOG="$GUARD_LOG" \
  PATH="$ROOT/bin:$PATH" \
  make -C "$REPO" workboard-install-dry-run)
printf '%s\n' "$out" | grep -q 'dry-run: no files changed'

# Unknown arguments refuse before any copy.
set +e
run_install --apply --dry-run >"$ROOT/bad.out" 2>"$ROOT/bad.err"
rc=$?
set -e
[ "$rc" -eq 2 ]
grep -q 'usage:' "$ROOT/bad.err"

# Apply into a temp home. The login home is not the destination.
# No INSTALL_SYSTEMCTL: a different home must not call systemctl at all.
out=$(run_install INSTALL_HOME="$HOME_A" INSTALL_REPO="$REPO" --apply)
printf '%s\n' "$out" | grep -q "installed $HOME_A/.local/bin/workboard-collect"
printf '%s\n' "$out" | grep -q 'skip daemon-reload'
printf '%s\n' "$out" | grep -q 'apply complete'
[ -x "$HOME_A/.local/bin/workboard-collect" ]
cmp -s "$REPO/tools/workboard/collect.py" "$HOME_A/.local/bin/workboard-collect"
cmp -s "$UNIT_SRC/nc-tower-workboard.service" "$HOME_A/.config/systemd/user/nc-tower-workboard.service"
cmp -s "$UNIT_SRC/nc-tower-workboard.timer" "$HOME_A/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^OnBootSec=60$' "$HOME_A/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^OnUnitActiveSec=30s$' "$HOME_A/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^Nice=10$' "$HOME_A/.config/systemd/user/nc-tower-workboard.service"
grep -q '^IOSchedulingClass=idle$' "$HOME_A/.config/systemd/user/nc-tower-workboard.service"
grep -q -x "PYTHONPATH=$REPO/tools/workboard:$REPO" "$HOME_A/.config/workboard/collect.env"
grep -q -x 'WORKBOARD_BOARD_PATH=/media/4TB/ops/state/workboard.json' "$HOME_A/.config/workboard/collect.env"

# A second dry-run does not rewrite the temp home.
hash_of() { sha256sum "$1" | awk 'NR==1 { print $1 }'; }
before_bin=$(hash_of "$HOME_A/.local/bin/workboard-collect")
before_env=$(hash_of "$HOME_A/.config/workboard/collect.env")
run_install INSTALL_HOME="$HOME_A" --dry-run >/dev/null
[ "$(hash_of "$HOME_A/.local/bin/workboard-collect")" = "$before_bin" ]
[ "$(hash_of "$HOME_A/.config/workboard/collect.env")" = "$before_env" ]

# APPLY=1 reloads through the stub only, and an explicit board path is recorded.
out=$(env \
  INSTALL_HOME="$HOME_B" \
  INSTALL_REPO="$REPO" \
  INSTALL_SYSTEMCTL="$STUB" \
  INSTALL_SYSTEMCTL_LOG="$STUB_LOG" \
  INSTALL_GUARD_LOG="$GUARD_LOG" \
  WORKBOARD_BOARD_PATH="$ROOT/board.json" \
  PATH="$ROOT/bin:$PATH" \
  APPLY=1 \
  make -C "$REPO" workboard-install)
printf '%s\n' "$out" | grep -q "installed $HOME_B/.local/bin/workboard-collect"
printf '%s\n' "$out" | grep -q 'apply complete'
grep -q '^OnBootSec=60$' "$HOME_B/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^OnUnitActiveSec=30s$' "$HOME_B/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^AccuracySec=5s$' "$HOME_B/.config/systemd/user/nc-tower-workboard.timer"
grep -q '^Nice=10$' "$HOME_B/.config/systemd/user/nc-tower-workboard.service"
grep -q -x "WORKBOARD_BOARD_PATH=$ROOT/board.json" "$HOME_B/.config/workboard/collect.env"
[ "$(cat "$STUB_LOG")" = "--user daemon-reload" ]
[ ! -s "$GUARD_LOG" ]

for f in "${REAL_FILES[@]}"; do
  stamp "$f" >> "$AFTER"
done
cmp -s "$BEFORE" "$AFTER"
rm -rf "$ROOT"
echo "ok"
