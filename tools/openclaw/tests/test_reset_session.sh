#!/usr/bin/env bash
# Tests for tools/openclaw/reset-openclaw-session.sh
# Temp dir only; a fake `openclaw` records argv and prints canned JSON.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="$SCRIPT_DIR/../reset-openclaw-session.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

ARGV_FILE="$TMP/argv.log"
LIST_JSON_FILE="$TMP/list.json"
FAKE="$TMP/openclaw"

PASS=0
FAIL=0

pass() { printf 'PASS %s\n' "$1"; PASS=$((PASS + 1)); }
fail() { printf 'FAIL %s\n' "$1"; FAIL=$((FAIL + 1)); }

reset_state() {
  : >"$ARGV_FILE"
  printf '[]' >"$LIST_JSON_FILE"
  export FAKE_RC=0
}

# Fake openclaw: logs each argv on its own line, then prints list JSON when
# asked to list. Exits with $FAKE_RC.
cat >"$FAKE" <<'FAKE_EOF'
#!/usr/bin/env bash
{
  for a in "$@"; do printf '%s\n' "$a"; done
  printf -- '--end--\n'
} >>"$FAKE_ARGV_FILE"
if [ "${1:-}" = "sessions" ] && [ "${2:-}" = "list" ]; then
  cat "$FAKE_LIST_JSON"
fi
exit "${FAKE_RC:-0}"
FAKE_EOF
chmod +x "$FAKE"

export FAKE_ARGV_FILE="$ARGV_FILE"
export FAKE_LIST_JSON="$LIST_JSON_FILE"
export OPENCLAW_BIN="$FAKE"
unset OPENCLAW_AGENT || true

run() {
  rc=0
  out="$("$TARGET" "$@" 2>"$TMP/err.log")" || rc=$?
}

# 1. One key -> exact argv, RESET_OK
reset_state
run "agent:main:main"
expected="$(printf 'sessions\narchive\n--agent\nmain\n--json\nagent:main:main\n--end--\n')"
if [ "$rc" -eq 0 ] && [ "$(cat "$ARGV_FILE")" = "$expected" ] &&
  [ "$out" = "RESET_OK agent:main:main" ]; then
  pass "single key exact argv"
else
  fail "single key exact argv (rc=$rc out=$out)"
fi

# 2. --dry-run
reset_state
run --dry-run "agent:main:main"
expected="$(printf 'sessions\narchive\n--agent\nmain\n--json\n--dry-run\nagent:main:main\n--end--\n')"
if [ "$rc" -eq 0 ] && [ "$(cat "$ARGV_FILE")" = "$expected" ] &&
  [ "$out" = "RESET_DRY agent:main:main" ]; then
  pass "--dry-run forwarded"
else
  fail "--dry-run forwarded (rc=$rc out=$out)"
fi

# 3. --agent override and agent defaulted from the key
reset_state
run --agent main "agent:talk:nextcloud-talk:group:abc123"
ok_override=0
if grep -qx 'main' "$ARGV_FILE" && grep -qx 'agent:talk:nextcloud-talk:group:abc123' "$ARGV_FILE"; then
  ok_override=1
fi
# override replaces the key-derived agent: exactly one `--agent` value
agent_count="$(grep -c '^--agent$' "$ARGV_FILE" || true)"
if [ "$rc" -eq 0 ] && [ "$ok_override" -eq 1 ] && [ "$agent_count" = "1" ]; then
  pass "--agent override"
else
  fail "--agent override (rc=$rc agents=$agent_count)"
fi

reset_state
run "agent:talk:nextcloud-talk:group:abc123"
if [ "$rc" -eq 0 ] && grep -A1 -x -- '--agent' "$ARGV_FILE" | grep -qx 'talk'; then
  pass "agent default from key"
else
  fail "agent default from key (rc=$rc)"
fi

# 4. Bad key -> exit 2, fake never called
reset_state
run "not-a-key"
if [ "$rc" -eq 2 ] && [ ! -s "$ARGV_FILE" ]; then
  pass "bad key rejected before running anything"
else
  fail "bad key rejected (rc=$rc argv=$(wc -l <"$ARGV_FILE"))"
fi

reset_state
run "agent:main:bad key"
if [ "$rc" -eq 2 ] && [ ! -s "$ARGV_FILE" ]; then
  pass "key with space rejected"
else
  fail "key with space rejected (rc=$rc)"
fi

# 5. --all-talk-rooms: list shape and {"sessions": [...]} shape; one archive call
run_all_case() {
  local name="$1" json="$2"
  reset_state
  printf '%s' "$json" >"$LIST_JSON_FILE"
  run --all-talk-rooms
  if [ "$rc" -eq 0 ] &&
    grep -qx 'agent:main:nextcloud-talk:group:g1' "$ARGV_FILE" &&
    grep -qx 'agent:main:nextcloud-talk:group:g2' "$ARGV_FILE" &&
    ! grep -q 'other:key' "$ARGV_FILE" &&
    [ "$(grep -c '^archive$' "$ARGV_FILE")" = "1" ] &&
    [ "$(grep -c '^list$' "$ARGV_FILE")" = "1" ]; then
    pass "all-talk-rooms $name"
  else
    fail "all-talk-rooms $name (rc=$rc out=$out)"
  fi
}

run_all_case "list shape" \
  '[{"key":"agent:main:nextcloud-talk:group:g1"},{"key":"agent:main:nextcloud-talk:group:g2"},{"key":"agent:main:other"}]'
run_all_case "sessions object shape" \
  '{"sessions":[{"sessionKey":"agent:main:nextcloud-talk:group:g1"},{"sessionKey":"agent:main:nextcloud-talk:group:g2"},{"sessionKey":"agent:main:other"}]}'

# 6. --all-talk-rooms with no talk rooms -> RESET_NONE, exit 0
reset_state
printf '{"sessions":[{"key":"agent:main:other"}]}' >"$LIST_JSON_FILE"
run --all-talk-rooms
if [ "$rc" -eq 0 ] && [ "$out" = "RESET_NONE" ] && ! grep -q '^archive$' "$ARGV_FILE"; then
  pass "no talk rooms -> RESET_NONE"
else
  fail "no talk rooms -> RESET_NONE (rc=$rc out=$out)"
fi

# 7. Fake exits 3 -> RESET_FAIL and exit 1
reset_state
export FAKE_RC=3
run "agent:main:main"
err="$(cat "$TMP/err.log")"
if [ "$rc" -eq 1 ] && [ "$err" = "RESET_FAIL agent:main:main rc=3" ]; then
  pass "failure surfaces RESET_FAIL rc=3"
else
  fail "failure surfaces RESET_FAIL rc=3 (rc=$rc err=$err)"
fi
export FAKE_RC=0

# 8. Static safety grep: no gateway signalling, no sqlite, no old store, no tokens
bad=""
for pat in systemctl kill sqlite3 sessions.json --token; do
  if grep -q -- "$pat" "$TARGET"; then
    bad="$bad $pat"
  fi
done
if [ -z "$bad" ]; then
  pass "no forbidden constructs in script"
else
  fail "forbidden constructs in script:$bad"
fi

printf '\n%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
