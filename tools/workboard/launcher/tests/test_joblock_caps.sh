#!/bin/bash
# Family caps in joblock.sh (grok=20, cursor=5, claude=2, codex=1, 28 physical slots; 2 Dec 2026 8:11 AM PT).
# Uses only a temp dir and env overrides; never touches live slot locks.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/joblock-caps.XXXXXX")
echo "temp $ROOT"
. "$HERE/../joblock.sh"

fail() { echo "FAIL $1" >&2; exit 1; }

# Defaults
[ "$(joblock_family_max grok)" = 20 ] || fail "grok default"
[ "$(joblock_family_max cursor)" = 5 ] || fail "cursor default"
[ "$(joblock_family_max claude)" = 2 ] || fail "claude default"
[ "$(joblock_family_max codex)" = 1 ] || fail "codex default"
[ "$(joblock_max)" = 28 ] || fail "physical slots = 28 (got $(joblock_max))"

# Env overrides
[ "$(JOB_MAX_GROK=7 joblock_family_max grok)" = 7 ] || fail "grok override"
[ "$(JOB_MAX_GROK=x joblock_family_max grok)" = 0 ] || fail "non-numeric cap is 0"
[ "$(JOB_MAX_SLOTS=3 joblock_max)" = 3 ] || fail "JOB_MAX_SLOTS override"

# Family tags
[ "$(joblock_tag_family grok:abc)" = grok ] || fail "tag grok"
[ "$(joblock_tag_family cursor:abc)" = cursor ] || fail "tag cursor"
[ "$(joblock_tag_family claude:abc)" = claude ] || fail "tag claude"
[ "$(joblock_tag_family codex:abc)" = codex ] || fail "tag codex"
[ "$(joblock_claude_profile claude:p1:abc)" = p1 ] || fail "profile p1"
[ "$(joblock_claude_profile claude:p2:abc)" = p2 ] || fail "profile p2"
[ -z "$(joblock_claude_profile claude:abc)" ] || fail "legacy tag has no profile"
[ "$(joblock_tag_family other:abc)" = other ] || fail "tag other"
echo "PASS joblock caps"
