#!/bin/bash
# install.sh against a temp HOME only. The real home is never the target.
# The temp dir is left in place.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
INSTALL=$HERE/../install.sh
REPO=$(readlink -f "$HERE/../../../..")
BASE=efaa7c1
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/a0-install.XXXXXX")
echo "temp $ROOT"
HOME_A=$ROOT/home
mkdir -p "$HOME_A/.local/bin" "$HOME_A/claw/bin" "$HOME_A/claude-jobs/reviews" "$HOME_A/claw-jobs"

plant() {
  local rel dest
  while IFS= read -r rel; do
    case "$rel" in
      grokjob|ccjob|cursorjob|joblock.sh) dest=$HOME_A/.local/bin/$rel ;;
      clawjob) dest=$HOME_A/claw/bin/clawjob ;;
      launch-fu.sh) dest=$HOME_A/claude-jobs/launch-fu.sh ;;
      chain-w3.sh) dest=$HOME_A/claude-jobs/reviews/chain-w3.sh ;;
      *) echo "unknown $rel" >&2; exit 1 ;;
    esac
    git -C "$REPO" show "$BASE:tools/workboard/launcher/$rel" > "$dest"
    chmod --reference="$REPO/tools/workboard/launcher/$rel" "$dest" 2>/dev/null || chmod 755 "$dest"
  done << 'EOF'
grokjob
ccjob
cursorjob
joblock.sh
clawjob
launch-fu.sh
chain-w3.sh
EOF
  ln -s "$HOME_A/claw/bin/clawjob" "$HOME_A/.local/bin/clawjob"
}
plant

cat > "$ROOT/ps-idle" << 'EOF'
#!/bin/bash
echo "1 idle"
EOF
cat > "$ROOT/ps-busy" << 'EOF'
#!/bin/bash
echo "4321 /tmp/fixture/launch-fu.sh"
EOF
chmod 755 "$ROOT/ps-idle" "$ROOT/ps-busy"

run_install() {
  env INSTALL_HOME="$HOME_A" INSTALL_REPO="$REPO" INSTALL_PS="${1:-$ROOT/ps-idle}" \
    bash "$INSTALL" "${@:2}"
}

hash_of() { sha256sum "$1" | awk 'NR==1 { print $1 }'; }
base_hash=$(hash_of "$HOME_A/.local/bin/grokjob")

# Default is dry-run and changes nothing.
out=$(run_install "$ROOT/ps-idle")
printf '%s\n' "$out" | grep -q 'dry-run: no files changed'
printf '%s\n' "$out" | grep -q 'would install tools/workboard/launcher/grokjob -> ~/.local/bin/grokjob'
printf '%s\n' "$out" | grep -q 'would install tools/workboard/launcher/runrecord.py'
[ ! -e "$HOME_A/.local/bin/grokjob.bak-"*"-a0" ]
[ ! -d "$HOME_A/claude-jobs/runs" ]
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$base_hash" ]

# A dead pid does not block.
(sleep 0.2) & dead=$!
wait "$dead" || true
printf '%s\n' "$dead" > "$HOME_A/claude-jobs/.lock"
run_install "$ROOT/ps-idle" --dry-run >/dev/null
rm -f "$HOME_A/claude-jobs/.lock"

# A live slot lock refuses apply and writes nothing.
printf '%s\n' "$$" > "$HOME_A/claude-jobs/.lock"
set +e
run_install "$ROOT/ps-idle" --apply >"$ROOT/lock.out" 2>"$ROOT/lock.err"
rc=$?
set -e
[ "$rc" -ne 0 ]
grep -q 'slot lock holds a live pid' "$ROOT/lock.err"
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$base_hash" ]
[ ! -e "$HOME_A/.local/bin/grokjob.bak-"*"-a0" ]
rm -f "$HOME_A/claude-jobs/.lock"

# A held claw-jobs lock refuses.
touch "$HOME_A/claw-jobs/.lock"
flock "$HOME_A/claw-jobs/.lock" sleep 30 &
holder=$!
sleep 0.2
set +e
run_install "$ROOT/ps-idle" --apply >"$ROOT/flock.out" 2>"$ROOT/flock.err"
rc=$?
set -e
kill "$holder" 2>/dev/null || true
wait "$holder" 2>/dev/null || true
rm -f "$HOME_A/claw-jobs/.lock"
[ "$rc" -ne 0 ]
grep -q 'claw-jobs lock is busy' "$ROOT/flock.err"
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$base_hash" ]

# A launch-fu process refuses.
set +e
run_install "$ROOT/ps-busy" --apply >"$ROOT/ps.out" 2>"$ROOT/ps.err"
rc=$?
set -e
[ "$rc" -ne 0 ]
grep -q 'fu-queue or launch-fu is running' "$ROOT/ps.err"
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$base_hash" ]

# Drift refuses and leaves the drifted bytes in place.
printf 'x\n' >> "$HOME_A/.local/bin/grokjob"
drifted=$(hash_of "$HOME_A/.local/bin/grokjob")
set +e
run_install "$ROOT/ps-idle" --apply >"$ROOT/drift.out" 2>"$ROOT/drift.err"
rc=$?
set -e
[ "$rc" -ne 0 ]
grep -q 'live file drifted since baseline: ~/.local/bin/grokjob' "$ROOT/drift.err"
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$drifted" ]
[ ! -e "$HOME_A/.local/bin/runrecord.py" ]
git -C "$REPO" show "$BASE:tools/workboard/launcher/grokjob" > "$HOME_A/.local/bin/grokjob"
chmod 755 "$HOME_A/.local/bin/grokjob"

# Apply installs, keeps the clawjob symlink, and writes backups.
run_install "$ROOT/ps-idle" --apply >"$ROOT/apply.out"
grep -q 'installed ~/.local/bin/grokjob' "$ROOT/apply.out"
grep -q 'installed '"$HOME_A"'/.local/bin/runrecord.py (new)' "$ROOT/apply.out"
grep -q 'mkdir '"$HOME_A"'/claude-jobs/runs' "$ROOT/apply.out"
[ -d "$HOME_A/claude-jobs/runs" ]
[ -L "$HOME_A/.local/bin/clawjob" ]
[ "$(readlink "$HOME_A/.local/bin/clawjob")" = "$HOME_A/claw/bin/clawjob" ]
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$(hash_of "$REPO/tools/workboard/launcher/grokjob")" ]
[ "$(hash_of "$HOME_A/claw/bin/clawjob")" = "$(hash_of "$REPO/tools/workboard/launcher/clawjob")" ]
[ "$(hash_of "$HOME_A/claude-jobs/launch-fu.sh")" = "$(hash_of "$REPO/tools/workboard/launcher/launch-fu.sh")" ]
[ "$(hash_of "$HOME_A/claude-jobs/reviews/chain-w3.sh")" = "$(hash_of "$REPO/tools/workboard/launcher/chain-w3.sh")" ]
[ "$(hash_of "$HOME_A/.local/bin/runrecord_hook.sh")" = "$(hash_of "$REPO/tools/workboard/launcher/runrecord_hook.sh")" ]
[ "$(hash_of "$HOME_A/claw/bin/runrecord.py")" = "$(hash_of "$REPO/tools/workboard/launcher/runrecord.py")" ]
[ "$(hash_of "$HOME_A/.local/bin/grokjob.bak-"*"-a0")" = "$base_hash" ]

# Apply renders the unit templates into the user config dir with real paths.
UNITS=$HOME_A/.config/workboard/systemd
[ -f "$UNITS/workboard-runner.service" ]
[ -f "$UNITS/workboard-runner.path" ]
grep -q "ExecStart=/usr/bin/python3 $REPO/tools/workboard/runner.py" "$UNITS/workboard-runner.service"
grep -q "WorkingDirectory=$HOME_A" "$UNITS/workboard-runner.service"
grep -q 'PathExistsGlob=/media/4TB/ops/workboard/commands/pending/\*.json' "$UNITS/workboard-runner.path"
grep -q 'Type=oneshot' "$UNITS/workboard-runner.service"
grep -q 'WantedBy=default.target' "$UNITS/workboard-runner.path"
! grep -q '@INSTALL_HOME@\|@INSTALL_REPO@\|@WORKBOARD_COMMANDS_DIR@' "$UNITS/workboard-runner.service" "$UNITS/workboard-runner.path"
[ -f "$UNITS/workboard-audit-ingest.service" ]
grep -q "ExecStart=/usr/bin/python3 $REPO/tools/workboard/runner.py --ingest-only" "$UNITS/workboard-audit-ingest.service"
grep -q "WorkingDirectory=$HOME_A" "$UNITS/workboard-audit-ingest.service"
grep -q 'Type=oneshot' "$UNITS/workboard-audit-ingest.service"
! grep -q '@INSTALL_HOME@\|@INSTALL_REPO@\|@WORKBOARD_COMMANDS_DIR@' "$UNITS/workboard-audit-ingest.service"
# A second apply is refused because the live file no longer matches the baseline.
set +e
run_install "$ROOT/ps-idle" --apply >"$ROOT/again.out" 2>"$ROOT/again.err"
rc=$?
set -e
[ "$rc" -ne 0 ]
grep -q 'live file drifted since baseline:' "$ROOT/again.err"
[ "$(hash_of "$HOME_A/.local/bin/grokjob.bak-"*"-a0")" = "$base_hash" ]

# Rollback restores the baseline bytes and removes the new files.
run_install "$ROOT/ps-idle" --rollback >"$ROOT/roll.out"
grep -q 'restored ~/.local/bin/grokjob' "$ROOT/roll.out"
[ "$(hash_of "$HOME_A/.local/bin/grokjob")" = "$base_hash" ]
[ "$(hash_of "$HOME_A/claw/bin/clawjob")" = "$(git -C "$REPO" show "$BASE:tools/workboard/launcher/clawjob" | sha256sum | awk 'NR==1 { print $1 }')" ]
[ ! -e "$HOME_A/.local/bin/runrecord.py" ]
[ ! -e "$HOME_A/.local/bin/runrecord_hook.sh" ]
[ ! -e "$HOME_A/claw/bin/runrecord.py" ]
[ -L "$HOME_A/.local/bin/clawjob" ]

echo "install.sh temp-home tests passed"
