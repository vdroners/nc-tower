#!/bin/bash
# test_rev_done.sh: review-only grokjob runs (names revc1-/revc2-/revc3-/rev-,
# e.g. revc2-grok-wb-b-fix5) write a review file and never a progress
# checklist, so the end-of-run override must not downgrade a finished review
# to status=incomplete for a missing/empty progress file. Build jobs keep the
# old behaviour. Extracts the real progress_unfinished/is_review_job from the
# grokjob copy. Temp dir only.
set -euo pipefail
HERE=$(dirname "$(readlink -f "$0")")
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/rev-done.XXXXXX")
echo "temp $ROOT"
fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; fails=$((fails + 1)); }

# Exercise the real code: extract the two functions from the grokjob copy.
sed -n '/^is_review_job()/,/^}/p' "$HERE/../grokjob" > "$ROOT/fns.sh"
sed -n '/^progress_unfinished()/,/^}/p' "$HERE/../grokjob" >> "$ROOT/fns.sh"
grep -q '^is_review_job()' "$ROOT/fns.sh" || { echo "FAIL: is_review_job not extracted from grokjob"; exit 1; }
grep -q '^progress_unfinished()' "$ROOT/fns.sh" || { echo "FAIL: progress_unfinished not extracted from grokjob"; exit 1; }
# shellcheck disable=SC1090
. "$ROOT/fns.sh"

# The end-of-run override in grokjob (--_run, status=ok branch): downgrade to
# status=incomplete unless the BUILDER_STATUS escape applies.
would_downgrade() {
  local name=$1 progress=$2 log=$3
  progress_unfinished "$progress" \
    && { ! is_review_job "$name" || [ -s "$progress" ]; } \
    && ! grep -qE 'BUILDER_STATUS:[[:space:]]*DONE\b.*\bitems=([0-9]+)/\1\b' "$log"
}

name=revc2-grok-wb-b-fix5
log="$ROOT/${name}.log"
echo "===== grokjob run 1 ended rc=0 status=ok session=none =====" > "$log"

# 1. Review name + missing progress file -> not downgraded.
rm -f "$ROOT/${name}.progress.md"
if would_downgrade "$name" "$ROOT/${name}.progress.md" "$log"; then
  fail "review job with missing progress downgraded to incomplete"
else
  pass "review job with missing progress not downgraded"
fi

# 2. Review name + empty progress file -> not downgraded.
: > "$ROOT/${name}.progress.md"
if would_downgrade "$name" "$ROOT/${name}.progress.md" "$log"; then
  fail "review job with empty progress downgraded to incomplete"
else
  pass "review job with empty progress not downgraded"
fi

# 3. Review name + progress file with an unchecked item -> downgraded.
printf -- '- [ ] x\n' > "$ROOT/${name}.progress.md"
if would_downgrade "$name" "$ROOT/${name}.progress.md" "$log"; then
  pass "review job with unchecked item still downgraded"
else
  fail "review job with unchecked item not downgraded"
fi

# 4. Build name + missing progress file -> downgraded (current behaviour).
bname=ncsim-build-x
rm -f "$ROOT/${bname}.progress.md"
if would_downgrade "$bname" "$ROOT/${bname}.progress.md" "$log"; then
  pass "build job with missing progress still downgraded"
else
  fail "build job with missing progress not downgraded"
fi

# 5. is_review_job name matching: revc2-/rev- in, review-/grok-revc2 out.
if is_review_job revc2-grok-x; then pass "revc2-grok-x is a review job"; else fail "revc2-grok-x not detected as review job"; fi
if is_review_job rev-x; then pass "rev-x is a review job"; else fail "rev-x not detected as review job"; fi
if is_review_job review-x; then fail "review-x wrongly detected as review job"; else pass "review-x is not a review job"; fi
if is_review_job grok-revc2; then fail "grok-revc2 wrongly detected as review job"; else pass "grok-revc2 is not a review job"; fi

if [ "$fails" -gt 0 ]; then
  echo "REV-DONE TESTS FAILED ($fails)"
  exit 1
fi
echo "ALL REV-DONE TESTS PASSED"
