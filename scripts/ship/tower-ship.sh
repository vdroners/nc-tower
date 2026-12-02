#!/usr/bin/env bash
# App-only deploy for nc_tower.
#
# Default is dry-run: print one plan line and do not bump, commit, push,
# or deploy. Pass --apply to run the real steps. Tests point --repo at a
# temp checkout. This script calls `make deploy` only. The ship Make
# target also starts the lab sidecar, so it is not a step here.
#
# There is no automatic rollback and no gateway restart.
set -euo pipefail

SHIP_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY=${PYTHON:-python3}

REPO=""
SAW_DRY=0
SAW_APPLY=0
SUMMARY=""
DATE=""
BACKUP_DIR=""
SAFE_CHECK=""
LEAKS_BASE="origin/main"
TAGS=()
FILES=()

usage() {
  echo "usage: tower-ship.sh --repo R --tags LIST [--dry-run|--apply] [--date YYYY-MM-DD] [--summary FILE] [--backup-dir D] [--safe-check FILE] [--leaks-base REF] [--files REL]..." >&2
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) REPO=${2:-}; shift 2 ;;
    --tags) TAGS+=("${2:-}"); shift 2 ;;
    --summary) SUMMARY=${2:-}; shift 2 ;;
    --date) DATE=${2:-}; shift 2 ;;
    --backup-dir) BACKUP_DIR=${2:-}; shift 2 ;;
    --safe-check) SAFE_CHECK=${2:-}; shift 2 ;;
    --leaks-base) LEAKS_BASE=${2:-}; shift 2 ;;
    --files) FILES+=("${2:-}"); shift 2 ;;
    --dry-run) SAW_DRY=1; shift ;;
    --apply) SAW_APPLY=1; shift ;;
    -h|--help) usage ;;
    *) echo "arg unknown: $1" >&2; usage ;;
  esac
done

if [[ -z "$REPO" ]]; then
  usage
fi
if [[ "$SAW_DRY" -eq 1 && "$SAW_APPLY" -eq 1 ]]; then
  echo "arg unknown: both --apply and --dry-run" >&2
  usage
fi
if [[ "$SAW_APPLY" -eq 1 ]]; then
  DRY=0
else
  DRY=1
fi

SUMMARY=${SUMMARY:-$HOME/claude-jobs/ship/tower-ship-last.txt}

write_summary() {
  local line=$1
  line=${line//$'\n'/ }
  line=${line//$'\r'/ }
  # shellcheck disable=SC2086
  line=${line#"${line%%[![:space:]]*}"}
  line=${line%"${line##*[![:space:]]}"}
  if [[ -z "$line" ]]; then
    line="summary unknown: empty"
  fi
  mkdir -p -- "$(dirname -- "$SUMMARY")"
  printf '%s\n' "$line" >"$SUMMARY"
  printf '%s\n' "$line" >&2
}

die() {
  local code=$1
  shift
  write_summary "$*"
  exit "$code"
}

if [[ ! -d "$REPO" ]]; then
  die 2 "repo unknown: unreadable"
fi
REPO=$(cd "$REPO" && pwd -P)
if [[ ! -d "$REPO/.git" && ! -f "$REPO/.git" ]]; then
  die 2 "repo unknown: not a git checkout"
fi

if [[ -z "$DATE" ]]; then
  DATE=$(TZ=America/Los_Angeles date +%F)
  echo "tower-ship changelog date ${DATE} PT" >&2
else
  echo "tower-ship changelog date ${DATE} PT" >&2
fi

set +e
date_line=$("$PY" - "$DATE" <<'PY'
import sys
from datetime import date
raw = sys.argv[1]
parts = raw.split("-")
if len(parts) != 3 or len(parts[0]) != 4 or not all(p.isdigit() and p != "" for p in parts):
    print("date unknown: %r (want YYYY-MM-DD)" % raw)
    sys.exit(1)
year, month, day = (int(p) for p in parts)
try:
    date(year, month, day)
except ValueError as exc:
    print("date unknown: %s (%s)" % (raw, exc))
    sys.exit(1)
print(raw)
PY
)
date_rc=$?
set -e
if [[ $date_rc -ne 0 ]]; then
  die 2 "${date_line:-date unknown}"
fi
DATE=$date_line

# Tag refusal runs before bump, commit, push, or deploy.
tag_blob=""
if [[ ${#TAGS[@]} -eq 0 ]]; then
  die 2 "tags unknown: pass --tags"
fi
tag_blob=$(IFS=,; printf '%s' "${TAGS[*]}")
set +e
tag_line=$("$PY" - "$tag_blob" <<'PY'
import re, sys
raw = sys.argv[1]
forbidden = ("safety", "seat", "auth", "gateway", "migration", "arm", "flight")
parts = [p for p in re.split(r"[^A-Za-z0-9]+", raw.lower()) if p]
if not parts:
    print("EMPTY")
    sys.exit(0)
hits = []
seen = set()
for token in parts:
    if token in forbidden and token not in seen:
        seen.add(token)
        hits.append(token)
if hits:
    print("HIT " + ",".join(hits))
else:
    print("CLEAR")
PY
)
tag_rc=$?
set -e
if [[ $tag_rc -ne 0 || -z "$tag_line" ]]; then
  die 2 "tags unknown: checker failed"
fi
if [[ "$tag_line" == "EMPTY" ]]; then
  die 2 "tags unknown: empty"
fi
if [[ "$tag_line" == HIT* ]]; then
  tokens=${tag_line#HIT }
  die 3 "needs Alfred: tags include ${tokens}"
fi
if [[ "$tag_line" != "CLEAR" ]]; then
  die 2 "tags unknown: ${tag_line}"
fi

read_version() {
  local root=$1
  local f="$root/appinfo/info.xml"
  if [[ ! -f "$f" ]]; then
    return 1
  fi
  "$PY" - "$f" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
match = re.search(r"<version>(\d+\.\d+\.\d+)</version>", text)
if not match:
    sys.exit(1)
print(match.group(1))
PY
}

version_files_match() {
  local root=$1 ver=$2
  "$PY" - "$root" "$ver" <<'PY'
import json, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
ver = sys.argv[2]
info = (root / "appinfo" / "info.xml").read_text(encoding="utf-8")
if f"<version>{ver}</version>" not in info:
    print("version unknown: appinfo")
    sys.exit(1)
pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
if pkg.get("version") != ver:
    print("version unknown: package.json")
    sys.exit(1)
readme = (root / "README.md").read_text(encoding="utf-8")
if f"**Version {ver}**" not in readme:
    print("version unknown: README")
    sys.exit(1)
change = (root / "CHANGELOG.md").read_text(encoding="utf-8")
needle = f"## [{ver}]"
count = sum(1 for line in change.splitlines() if line.startswith(needle))
if count != 1:
    print("changelog heading %s for %s" % ("missing" if count == 0 else "duplicated", ver))
    sys.exit(1)
PY
}

branch_name() {
  local name
  name=$(git -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null) || return 1
  if [[ -z "$name" || "$name" == "HEAD" ]]; then
    return 1
  fi
  printf '%s\n' "$name"
}

# Paths the bump commit may stage. Anything else the operator names
# with --files is checked here and refused when it is a secret or a
# compose file. The script never stages the whole tree.
refuse_ship_path() {
  local p=$1 base
  base=${p##*/}
  case "$base" in
    .env|.env.*|auth.json|config.php|events.jsonl|sim.env|Dockerfile)
      return 0 ;;
    docker-compose*)
      return 0 ;;
  esac
  case "$p" in
    *lua-disabled*|*sidecar/.env*)
      return 0 ;;
  esac
  return 1
}

check_rel_path() {
  local p=$1 part
  if [[ -z "$p" || "$p" == /* || "$p" == -* ]]; then
    die 2 "path unknown: ${p:-empty}"
  fi
  local IFS=/
  # shellcheck disable=SC2086
  read -ra parts <<<"$p"
  for part in "${parts[@]}"; do
    if [[ -z "$part" || "$part" == "." || "$part" == ".." ]]; then
      die 2 "path unknown: $p"
    fi
  done
  if refuse_ship_path "$p"; then
    die 2 "refusing secret path: $p"
  fi
}

safe_check_path() {
  if [[ -n "$SAFE_CHECK" ]]; then
    if [[ ! -f "$SAFE_CHECK" ]]; then
      die 9 "safe check unknown: unreadable"
    fi
    printf '%s\n' "$SAFE_CHECK"
    return 0
  fi
  if [[ -f "$REPO/scripts/assert-safe-to-rebuild.sh" ]]; then
    printf '%s\n' "$REPO/scripts/assert-safe-to-rebuild.sh"
    return 0
  fi
  return 1
}

if [[ "$DRY" -eq 1 ]]; then
  ver=$(read_version "$REPO") || die 2 "version unknown: appinfo/info.xml unreadable"
  branch=$(branch_name) || die 2 "branch unknown: detached"
  line="DRY-RUN nc_tower ${ver} bump not applied, tests not run, push not run, deploy not run"
  write_summary "$line"
  printf '%s\n' "$line"
  echo "plan: make bump-patch DATE=${DATE} (not applied)" >&2
  echo "plan: branch ${branch} push not run" >&2
  echo "plan: make test not run" >&2
  echo "plan: leaks base ${LEAKS_BASE} not scanned" >&2
  if safe_check_path >/dev/null; then
    echo "plan: safe check present (not run)" >&2
  else
    echo "plan: safe check missing (apply would refuse)" >&2
  fi
  echo "plan: backup and make deploy not run" >&2
  echo "plan: container ids not inspected" >&2
  exit 0
fi

# Apply. A missing safe check is knowable now, so refuse before the bump.
if ! safe_check_path >/dev/null; then
  die 9 "safe check missing: pass --safe-check (not deployed)"
fi

MAKE=$(command -v make || true)
if [[ -z "$MAKE" ]]; then
  die 6 "make unknown: not on PATH"
fi

# Refuse secret paths and missing paths before the bump writes anything.
if [[ ${#FILES[@]} -gt 0 ]]; then
  for extra in "${FILES[@]}"; do
    check_rel_path "$extra"
    if [[ ! -f "$REPO/$extra" ]]; then
      die 2 "path unknown: $extra"
    fi
  done
fi

old_ver=$(read_version "$REPO") || die 6 "version unknown before bump"
set +e
(cd "$REPO" && "$MAKE" bump-patch "DATE=$DATE")
bump_rc=$?
set -e
if [[ $bump_rc -ne 0 ]]; then
  die 6 "bump-patch failed: exit $bump_rc"
fi
new_ver=$(read_version "$REPO") || die 6 "version unknown after bump"
if [[ -z "$new_ver" || "$new_ver" == "$old_ver" ]]; then
  die 6 "version unchanged after bump"
fi
set +e
ver_msg=$(version_files_match "$REPO" "$new_ver" 2>&1)
ver_rc=$?
set -e
if [[ $ver_rc -ne 0 ]]; then
  # The Makefile owns the changelog heading. Do not insert another one.
  die 6 "${ver_msg:-version unknown after bump}"
fi

stage_paths=(
  appinfo/info.xml
  package.json
  README.md
  CHANGELOG.md
)
if [[ ${#FILES[@]} -gt 0 ]]; then
  for extra in "${FILES[@]}"; do
    stage_paths+=("$extra")
  done
fi
for path in "${stage_paths[@]}"; do
  check_rel_path "$path"
  if [[ ! -e "$REPO/$path" ]]; then
    die 6 "path unknown: $path"
  fi
done

git -C "$REPO" add -- "${stage_paths[@]}"
if git -C "$REPO" diff --cached --quiet; then
  die 6 "bump staged nothing"
fi

git -C "$REPO" commit -m "chore(nc_tower): bump patch version to $new_ver"

gitleaks_bin=${GITLEAKS:-}
if [[ -z "$gitleaks_bin" ]]; then
  if [[ -x /home/vdroners/claw/tools/bin/gitleaks ]]; then
    gitleaks_bin=/home/vdroners/claw/tools/bin/gitleaks
  else
    gitleaks_bin=$(command -v gitleaks || true)
  fi
fi
if [[ -z "$gitleaks_bin" || ! -x "$gitleaks_bin" ]]; then
  die 7 "gitleaks unknown: not executable"
fi
if ! git -C "$REPO" rev-parse --verify --quiet "${LEAKS_BASE}^{commit}" >/dev/null; then
  die 7 "leaks base unknown: ${LEAKS_BASE}"
fi

report=$(mktemp "${TMPDIR:-/tmp}/tower-ship-gitleaks.XXXXXX.json")
capture=$(mktemp "${TMPDIR:-/tmp}/tower-ship-gitleaks.XXXXXX.txt")
set +e
"$gitleaks_bin" git "$REPO" \
  --log-opts="${LEAKS_BASE}..HEAD" \
  --redact=100 \
  --no-banner \
  --exit-code 7 \
  --log-level error \
  --no-color \
  --report-format json \
  --report-path "$report" \
  >"$capture" 2>&1
leak_rc=$?
set -e
rm -f -- "$capture"
if [[ $leak_rc -ne 0 ]]; then
  rm -f -- "$report"
  die 7 "gitleaks failed: exit $leak_rc (finding withheld)"
fi
rm -f -- "$report"

set +e
(cd "$REPO" && "$MAKE" test)
test_rc=$?
set -e
if [[ $test_rc -ne 0 ]]; then
  die 6 "tests failed: not pushed"
fi

branch=$(branch_name) || die 8 "branch unknown: detached"
set +e
git -C "$REPO" push origin "HEAD:${branch}"
push_rc=$?
set -e
if [[ $push_rc -ne 0 ]]; then
  die 8 "git push failed: exit $push_rc"
fi

check=$(safe_check_path) || die 9 "safe check missing: pass --safe-check (not deployed)"
set +e
safe_out=$(bash "$check" 2>&1)
safe_rc=$?
set -e
if [[ $safe_rc -ne 0 ]]; then
  set +e
  detail=$("$PY" - "$SHIP_DIR/../../tools/workboard" "$safe_out" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
try:
    from scrub import scrub_line
except Exception:
    sys.exit(2)
text = sys.argv[2].splitlines()[0] if sys.argv[2].strip() else ""
if not text:
    sys.exit(2)
out = scrub_line(text, cap=160)
if not out:
    sys.exit(2)
print(out)
PY
)
  detail_rc=$?
  set -e
  if [[ $detail_rc -ne 0 || -z "$detail" ]]; then
    die 9 "armed: not deployed"
  fi
  die 9 "armed: not deployed (${detail})"
fi

DOCKER=$(command -v docker || true)
if [[ -z "$DOCKER" ]]; then
  die 6 "docker unknown: not on PATH"
fi
if [[ -z "$BACKUP_DIR" ]]; then
  BACKUP_DIR=$HOME/claude-jobs/ship/backups
fi
case "$BACKUP_DIR" in
  *queue.json*|*done.log*|*lanes.json*|*workboard.json*)
    die 2 "backup dir unknown: live state path" ;;
esac
ts=$(TZ=America/Los_Angeles date +%Y%m%d_%H%M%S)
bk=$BACKUP_DIR/${ts}_${new_ver}
mkdir -p -- "$bk"
echo "backup ${bk} timestamp ${ts} PT" >&2
set +e
"$DOCKER" cp "cloud_app:/var/www/html/custom_apps/nc_tower" "$bk/nc_tower_live"
cp_rc=$?
set -e
if [[ $cp_rc -ne 0 ]]; then
  die 6 "backup failed: docker cp exit $cp_rc"
fi

# Snapshot immediately before deploy. Absent is a real read. Any other
# inspect failure is unknown and blocks deploy. Do not claim unchanged.
classify_container() {
  local name=$1 errfile out rc
  errfile=$(mktemp "${TMPDIR:-/tmp}/tower-ship-inspect.XXXXXX")
  set +e
  out=$("$DOCKER" inspect -f '{{.Id}} {{.State.StartedAt}}' "$name" 2>"$errfile")
  rc=$?
  set -e
  if [[ $rc -eq 0 && -n "${out// /}" ]]; then
    rm -f -- "$errfile"
    printf 'present %s\n' "$out"
    return 0
  fi
  if [[ $rc -ne 0 ]] && grep -qi 'no such' "$errfile"; then
    rm -f -- "$errfile"
    printf 'absent\n'
    return 0
  fi
  rm -f -- "$errfile"
  return 1
}

gw_before=$(classify_container mavlink_gateway) || die 6 "mavlink_gateway id unknown: not deployed"
sitl_before=$(classify_container gcs_sitl) || die 6 "gcs_sitl id unknown: not deployed"

set +e
(cd "$REPO" && "$MAKE" deploy)
deploy_rc=$?
set -e
if [[ $deploy_rc -ne 0 ]]; then
  die 6 "deploy failed: exit $deploy_rc"
fi

set +e
xml=$("$DOCKER" exec cloud_app grep -o '<version>[^<]*' /var/www/html/custom_apps/nc_tower/appinfo/info.xml 2>/dev/null)
xml_rc=$?
occ_json=$("$DOCKER" exec -u www-data cloud_app php occ app:list --output=json 2>/dev/null)
occ_rc=$?
set -e
if [[ $xml_rc -ne 0 || -z "$xml" ]]; then
  die 6 "container version unknown"
fi
container_ver=${xml#<version>}
if [[ ! "$container_ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  die 6 "container version unknown"
fi
if [[ "$container_ver" != "$new_ver" ]]; then
  die 6 "container version mismatch: got ${container_ver} want ${new_ver}"
fi
if [[ $occ_rc -ne 0 || -z "$occ_json" ]]; then
  die 6 "occ version unknown"
fi
set +e
occ_ver=$("$PY" - "$occ_json" <<'PY'
import json, sys
raw = sys.argv[1]
try:
    data = json.loads(raw)
except json.JSONDecodeError:
    print("unknown")
    sys.exit(0)
value = (data.get("enabled") or {}).get("nc_tower")
if isinstance(value, str) and value.strip():
    print(value.strip())
else:
    print("unknown")
PY
)
set -e
if [[ -z "$occ_ver" || "$occ_ver" == "unknown" || "$occ_ver" != "$new_ver" ]]; then
  die 6 "occ version mismatch: got ${occ_ver:-unknown} want ${new_ver}"
fi

gw_after=$(classify_container mavlink_gateway) || die 6 "mavlink_gateway id unknown after deploy"
sitl_after=$(classify_container gcs_sitl) || die 6 "gcs_sitl id unknown after deploy"

container_phrase() {
  local label=$1 before=$2 after=$3
  if [[ "$before" == "absent" && "$after" == "absent" ]]; then
    printf '%s absent' "$label"
    return 0
  fi
  if [[ "$before" == present\ * && "$before" == "$after" ]]; then
    printf '%s unchanged' "$label"
    return 0
  fi
  printf '%s changed' "$label"
  return 1
}

changed=0
gw_phrase=$(container_phrase gateway "$gw_before" "$gw_after") || changed=1
sitl_phrase=$(container_phrase sitl "$sitl_before" "$sitl_after") || changed=1
if [[ "$gw_phrase" == "gateway unchanged" && "$sitl_phrase" == "sitl unchanged" ]]; then
  id_state="gateway+SITL unchanged"
else
  id_state="${gw_phrase}, ${sitl_phrase}"
fi
prefix=""
if [[ "$changed" -eq 1 ]]; then
  prefix="!!! "
fi
line="${prefix}SHIPPED nc_tower ${new_ver} ${id_state}, occ ${occ_ver}"
write_summary "$line"
printf '%s\n' "$line"
if [[ "$changed" -eq 1 ]]; then
  exit 11
fi
exit 0
