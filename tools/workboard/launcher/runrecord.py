#!/usr/bin/env python3
"""Run records for the work-board launchers. Python 3 stdlib only.

`start` publishes a new file with a temp write, fsync, and os.link.
link fails if the final name exists, so a record is never overwritten.
`end` rewrites only that run, via temp file plus rename.
`donecheck` fail-closes: a done row is verified only when its hash is an
ancestor of the branch. A missing file, a missing hash, or a git error
is never verified.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")

BUILDERS = ("grok", "claude", "cursor", "openclaw", "codex")
KINDS = ("build", "gate", "verify", "merge_test", "deploy", "chore")
REASONS = {
    "provider": ("rate_limit", "timeout", "empty_reply", "bad_tool_call", "quota"),
    "code": ("tests_failed", "gate_fix_needed", "no_commits"),
    "harness": ("launcher", "worktree", "denied_execs", "max_turns"),
    "stopped": ("by_user", "by_guard"),
}
ORDER = (
    "run_id", "item", "attempt", "kind", "builder", "model", "provider",
    "effort", "family", "plan_pct", "tier_id",
    "branch", "base", "worktree", "log", "started_at", "ended_at", "status",
    "reason", "turns", "cost_usd", "tokens", "commits_on_branch", "checklist",
    "title", "why", "grade",
)
TOKEN_KEYS = ("in", "out", "cache_read", "cache_write", "reasoning", "calls", "partial")
COMMIT_FIELDS = {"commit", "base"}
HASH_RE = re.compile(r"(?<![0-9a-f])([0-9a-f]{7,40})(?![0-9a-f])")
CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX]|done|DONE|complete)\]\s*(.*?)\s*$")
SECRET_RES = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"xai-[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{8,}"),
    re.compile(r"gho_[A-Za-z0-9]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{8,}"),
    re.compile(r"nvapi-[A-Za-z0-9_-]{8,}"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^\s/@]+(?::[^\s/@]*)?@"),
)
HEX_RE = re.compile(r"[0-9a-fA-F]{32,}")
B64_RE = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}")


def die(msg):
    print(f"runrecord: {msg}", file=sys.stderr)
    return 2


def now_iso():
    return datetime.now(PT).isoformat(timespec="seconds")


def runs_dir():
    return os.environ.get("RUNS_DIR") or os.path.expanduser("~/claude-jobs/runs")


def _fsync_dir(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_create(final, data):
    """Write a new file. Raise FileExistsError if final already exists."""
    directory = os.path.dirname(final)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".rr-", suffix=".tmp", dir=directory)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o640)
    try:
        os.link(tmp, final)
    except FileExistsError:
        os.unlink(tmp)
        raise
    except Exception:
        os.unlink(tmp)
        raise
    os.unlink(tmp)
    os.chmod(final, 0o640)
    _fsync_dir(directory)


def atomic_replace(final, data):
    """Replace one existing run file. Never used for a different run id."""
    directory = os.path.dirname(final)
    fd, tmp = tempfile.mkstemp(prefix=".rr-", suffix=".tmp", dir=directory)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o640)
    os.replace(tmp, final)
    os.chmod(final, 0o640)
    _fsync_dir(directory)


def dump(obj):
    ordered = {key: obj[key] for key in ORDER if key in obj}
    return (json.dumps(ordered, indent=2, ensure_ascii=False) + "\n").encode()


def _keep_hash(token, field):
    return field in COMMIT_FIELDS and re.fullmatch(r"[0-9a-fA-F]{7,40}", token)


def scrub(value, field=None):
    """Mask secrets in a string and cap it at 300 characters."""
    if not isinstance(value, str):
        return value
    if _keep_hash(value, field):
        return value
    text = value
    for pattern in SECRET_RES:
        if pattern.groups:
            text = pattern.sub(r"\1***@", text)
        else:
            text = pattern.sub("***", text)
    def hex_sub(match):
        token = match.group(0)
        if _keep_hash(token, field):
            return token
        return "***"
    text = HEX_RE.sub(hex_sub, text)
    def b64_sub(match):
        token = match.group(0)
        if _keep_hash(token, field):
            return token
        return "***"
    text = B64_RE.sub(b64_sub, text)
    if len(text) > 300:
        text = text[:300]
    return text


def scrub_obj(obj, field=None):
    if isinstance(obj, str):
        return scrub(obj, field)
    if isinstance(obj, list):
        return [scrub_obj(item, field) for item in obj]
    if isinstance(obj, dict):
        return {key: scrub_obj(val, key) for key, val in obj.items()}
    return obj


def safe_item(item):
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "-", item)
    while ".." in cleaned:
        cleaned = cleaned.replace("..", "-")
    cleaned = cleaned.strip(".-")[:120]
    return cleaned or "item"


def new_run_id(builder, item):
    stamp = datetime.now(PT).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{builder}-{safe_item(item)}-{secrets.token_hex(2)}"


def run_path(run_id):
    if not ID_RE.fullmatch(run_id) or ".." in run_id:
        raise ValueError("bad run id")
    return os.path.join(runs_dir(), run_id + ".json")


def project_tokens(raw):
    if not isinstance(raw, dict):
        raise ValueError("bad tokens-json")
    out = {}
    for provider, info in raw.items():
        if not isinstance(info, dict):
            continue
        cleaned = {}
        for key in TOKEN_KEYS:
            if key not in info:
                continue
            val = info[key]
            if key == "partial":
                if isinstance(val, bool):
                    cleaned[key] = val
                continue
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                continue
            cleaned[key] = int(val) if isinstance(val, float) and val.is_integer() else val
        if cleaned:
            out[scrub(str(provider), "provider")] = cleaned
    return out


def project_checklist(raw):
    if not isinstance(raw, dict):
        raise ValueError("bad checklist-json")
    out = {}
    for key in ("total", "verified", "claimed_unverified"):
        val = raw.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            out[key] = val
    rows = []
    for row in raw.get("rows") or []:
        if not isinstance(row, dict):
            continue
        rows.append({
            "label": scrub(str(row.get("label", "")), "label"),
            "state": scrub(str(row.get("state", "")), "state"),
            "commit": scrub(str(row.get("commit", "")), "commit"),
        })
    out["rows"] = rows
    return out


def project_reason(category, detail, note=None):
    allowed = REASONS.get(category or "")
    if not allowed or detail not in allowed:
        raise ValueError("bad reason")
    out = {"category": category, "detail": detail}
    if note:
        out["note"] = scrub(note, "detail")
    return out


def load_run(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"unreadable run: {exc.__class__.__name__}") from exc
    if not isinstance(data, dict):
        raise ValueError("bad run file")
    return {key: data[key] for key in ORDER if key in data}


def cmd_start(args):
    if args.builder not in BUILDERS:
        return die("bad builder")
    if args.kind not in KINDS:
        return die("bad kind")
    if not args.item or not str(args.item).strip():
        return die("bad item")
    record = {
        "run_id": "",
        "item": scrub(args.item, "item"),
        "kind": args.kind,
        "builder": args.builder,
        "started_at": now_iso(),
    }
    optional = {
        "model": args.model,
        "provider": args.provider,
        "effort": getattr(args, "effort", None),
        "family": getattr(args, "family", None),
        "plan_pct": getattr(args, "plan_pct", None),
        "tier_id": getattr(args, "tier_id", None),
        "branch": args.branch,
        "base": args.base,
        "worktree": args.worktree,
        "log": args.log,
        "title": args.title,
        "why": args.why,
    }
    for key, val in optional.items():
        if val is not None:
            record[key] = scrub(val, key)
    if args.attempt is not None:
        record["attempt"] = args.attempt
    directory = runs_dir()
    os.makedirs(directory, exist_ok=True)
    for _ in range(8):
        run_id = new_run_id(args.builder, args.item)
        record["run_id"] = run_id
        path = os.path.join(directory, run_id + ".json")
        try:
            atomic_create(path, dump(scrub_obj(record)))
        except FileExistsError:
            continue
        print(run_id)
        return 0
    return die("could not allocate a new run id")


def cmd_end(args):
    try:
        path = run_path(args.run_id)
    except ValueError as exc:
        return die(str(exc))
    if not os.path.isfile(path):
        return die("unknown run id")
    try:
        record = load_run(path)
    except ValueError as exc:
        return die(str(exc))
    record["status"] = scrub(args.status, "status")
    record["ended_at"] = now_iso()
    if args.reason_category is not None or args.reason_detail is not None:
        try:
            record["reason"] = project_reason(args.reason_category, args.reason_detail, args.reason_note)
        except ValueError as exc:
            return die(str(exc))
    if args.turns is not None:
        record["turns"] = args.turns
    if args.cost_usd is not None:
        record["cost_usd"] = args.cost_usd
    for _k in ("effort", "family", "plan_pct", "tier_id"):
        _v = getattr(args, _k, None)
        if _v is not None:
            record[_k] = scrub(_v, _k)
    if args.commits_on_branch is not None:
        record["commits_on_branch"] = args.commits_on_branch
    if args.grade is not None:
        record["grade"] = scrub(args.grade, "grade")
    if args.tokens_json is not None:
        try:
            record["tokens"] = project_tokens(json.loads(args.tokens_json))
        except (json.JSONDecodeError, ValueError) as exc:
            return die("bad tokens-json" if isinstance(exc, json.JSONDecodeError) else str(exc))
    if args.checklist_json is not None:
        try:
            record["checklist"] = project_checklist(json.loads(args.checklist_json))
        except (json.JSONDecodeError, ValueError) as exc:
            return die("bad checklist-json" if isinstance(exc, json.JSONDecodeError) else str(exc))
    atomic_replace(path, dump(scrub_obj(record)))
    return 0


def _git_env():
    env = os.environ.copy()
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


def hash_on_branch(worktree, rev, branch, cache):
    if rev in cache:
        return cache[rev]
    if branch.startswith("-") or rev.startswith("-") or worktree.startswith("-"):
        cache[rev] = False
        return False
    try:
        proc = subprocess.run(
            ["git", "-C", worktree, "merge-base", "--is-ancestor", rev, branch],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            env=_git_env(),
            check=False,
        )
        ok = proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    cache[rev] = ok
    return ok


def _split_table(line):
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    body = stripped[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def _is_sep(cells):
    marked = False
    for cell in cells:
        if cell == "":
            continue
        if re.fullmatch(r":?-{3,}:?", cell):
            marked = True
            continue
        return False
    return marked


def _is_header(cells):
    return any(cell.casefold() == "status" for cell in cells)


def _col(cells, name):
    for index, cell in enumerate(cells):
        if cell.casefold() == name:
            return index
    return None


def _is_done_status(cell):
    raw = cell.strip()
    if any(mark in raw for mark in ("✅", "✔", "✓")):
        return True
    text = re.sub(r"[*_`]", "", raw).strip().lower().strip(".")
    return text in {"done", "ok"}


def _hashes(text):
    return HASH_RE.findall(text or "")


def _row_from_done(label, hashes, worktree, branch, cache):
    label = scrub(label, "label")
    if not hashes:
        return {"label": label, "state": "claimed_unverified", "commit": ""}
    commit = scrub(",".join(hashes), "commit")
    # Every hash on the row has to be on the branch. One miss fail-closes.
    good = True
    for rev in hashes:
        if not hash_on_branch(worktree, rev, branch, cache):
            good = False
            break
    state = "verified" if good else "claimed_unverified"
    return {"label": label, "state": state, "commit": commit}


def donecheck(text, worktree, branch):
    rows = []
    cache = {}
    header = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        box = CHECKBOX_RE.match(line)
        if box is not None:
            header = None
            mark, label = box.group(1), box.group(2)
            if mark != " ":
                rows.append(_row_from_done(label, _hashes(label), worktree, branch, cache))
            else:
                rows.append({
                    "label": scrub(label, "label"),
                    "state": "open",
                    "commit": scrub(",".join(_hashes(label)), "commit"),
                })
            continue
        cells = _split_table(line)
        if cells is None:
            header = None
            continue
        if _is_sep(cells) or all(cell == "" for cell in cells):
            continue
        if _is_header(cells):
            header = cells
            continue
        if header is None:
            continue
        status_at = _col(header, "status")
        if status_at is None or status_at >= len(cells):
            continue
        commit_at = _col(header, "commit")
        item_at = None
        for name in ("item", "task", "label", "step"):
            item_at = _col(header, name)
            if item_at is not None:
                break
        if item_at is None:
            for index, name in enumerate(header):
                if name.casefold() not in {"status", "commit", "note", "#", "n"}:
                    item_at = index
                    break
        label = cells[item_at] if item_at is not None and item_at < len(cells) else " ".join(cells)
        if commit_at is not None and commit_at < len(cells):
            hashed = _hashes(cells[commit_at])
        else:
            hashed = _hashes(" ".join(cells))
        if _is_done_status(cells[status_at]):
            rows.append(_row_from_done(label, hashed, worktree, branch, cache))
        else:
            rows.append({
                "label": scrub(label, "label"),
                "state": "open",
                "commit": scrub(",".join(hashed), "commit"),
            })
    verified = sum(1 for row in rows if row["state"] == "verified")
    claimed = sum(1 for row in rows if row["state"] == "claimed_unverified")
    return {
        "total": len(rows),
        "verified": verified,
        "claimed_unverified": claimed,
        "rows": rows,
    }


def cmd_donecheck(args):
    try:
        with open(args.progress, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        empty = {"total": 0, "verified": 0, "claimed_unverified": 0, "rows": []}
        sys.stdout.write(json.dumps(empty) + "\n")
        return die("unreadable progress")
    report = donecheck(text, args.worktree, args.branch)
    sys.stdout.write(json.dumps(report, ensure_ascii=False) + "\n")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="runrecord")
    sub = parser.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start")
    start.add_argument("--builder", required=True)
    start.add_argument("--item", required=True)
    start.add_argument("--kind", required=True)
    start.add_argument("--model")
    start.add_argument("--provider")
    start.add_argument("--effort")
    start.add_argument("--family")
    start.add_argument("--plan-pct", dest="plan_pct")
    start.add_argument("--tier-id", dest="tier_id")
    start.add_argument("--branch")
    start.add_argument("--base")
    start.add_argument("--worktree")
    start.add_argument("--log")
    start.add_argument("--attempt", type=int)
    start.add_argument("--title")
    start.add_argument("--why")
    end = sub.add_parser("end")
    end.add_argument("run_id")
    end.add_argument("--status", required=True)
    end.add_argument("--reason-category")
    end.add_argument("--reason-detail")
    end.add_argument("--reason-note")
    end.add_argument("--turns", type=int)
    end.add_argument("--cost-usd", type=float)
    end.add_argument("--effort")
    end.add_argument("--family")
    end.add_argument("--plan-pct", dest="plan_pct")
    end.add_argument("--tier-id", dest="tier_id")
    end.add_argument("--tokens-json")
    end.add_argument("--commits-on-branch", type=int)
    end.add_argument("--checklist-json")
    end.add_argument("--grade")
    done = sub.add_parser("donecheck")
    done.add_argument("--progress", required=True)
    done.add_argument("--worktree", required=True)
    done.add_argument("--branch", required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "start":
        return cmd_start(args)
    if args.cmd == "end":
        return cmd_end(args)
    if args.cmd == "donecheck":
        return cmd_donecheck(args)
    return die("unknown command")


if __name__ == "__main__":
    sys.exit(main())
