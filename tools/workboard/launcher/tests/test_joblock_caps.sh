#!/bin/bash
# Family caps in joblock.sh (grok=20, cursor=5, claude=0, 25 physical slots).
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
[ "$(joblock_family_max claude)" = 0 ] || fail "claude default"
[ "$(joblock_max)" = 25 ] || fail "physical slots = 25 (got $(joblock_max))"

# Env overrides
[ "$(JOB_MAX_GROK=7 joblock_family_max grok)" = 7 ] || fail "grok override"
[ "$(JOB_MAX_GROK=x joblock_family_max grok)" = 0 ] || fail "non-numeric cap is 0"
[ "$(JOB_MAX_SLOTS=3 joblock_max)" = 3 ] || fail "JOB_MAX_SLOTS override"

# Family tags
[ "$(joblock_tag_family grok:abc)" = grok ] || fail "tag grok"
[ "$(joblock_tag_family cursor:abc)" = cursor ] || fail "tag cursor"
[ "$(joblock_tag_family claude:abc)" = claude ] || fail "tag claude"
[ "$(joblock_tag_family other:abc)" = other ] || fail "tag other"
echo "PASS joblock caps"
