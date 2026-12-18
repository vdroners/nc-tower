#!/usr/bin/env python3
"""Assemble the Work Board from existing collector helpers.

One invocation performs one collection.  ``--stdout`` is a read-only debug
mode: it neither creates nor requires the ops output directory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for entry in (str(HERE), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import accounts
import cost_rollup
import donelog
import eta
import ledger
import locks
import nowdoing
import percent
import pipeline
import dispatch_history
import dispatch_snapshot
import progress
import provider_health
import queuestate
import readat
import scrub
import stage
from sidecar.workboard import sanitize_workboard

VERSION = "1.0.0"
DAY_S = 86400
PT = ZoneInfo("America/Los_Angeles")
CLAUDE_STALE_S = readat.AMBER_AFTER_S
CLAUDE_WINDOWS = ("five_hour", "seven_day")
TAIL_BYTES = 256 * 1024
_BACKOFF = re.compile(r"waited (\d+) of (\d+) s", re.IGNORECASE)
_SEMVER = re.compile(r"\d+\.\d+\.\d+")
_HOUSEKEEPING_PREFIXES = ("digest-", "catalog-", "daily-report-", "nightly-report-",
                          "weekly-report-", "monthly-report-")
_REVIEW_RUN_ID = re.compile(r"^\d{8}-\d{6}-[^-]+-rev-")
_DEPLOY_MARKER = re.compile(r"deployed\s+(\d+\.\d+\.\d+)\b")
_ARMED_PID = re.compile(r"\bpid\s+(\d+)\b")
_SAFE_JOB = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
_TERMINAL_STATUS = frozenset({
    "ok", "failed", "error", "maxturns", "throttled", "cancelled", "merged",
    "aborted_denied_execs", "import_failed", "blocked-secret-scan",
})
# Free-tier inputs stay bounded. queue.json is the large one; grades are small.
_FT_MAX_BYTES = 2 * 1024 * 1024
_FT_QUEUE_MAX_BYTES = 16 * 1024 * 1024
_FT_DIGEST_TAIL = 64 * 1024
_FT_FORBIDDEN = frozenset({".secrets", ".openclaw", ".grok"})
# Notify files are finish notes. Cap the read so a huge file cannot stall collect.
_NOTIFY_BYTES = 32 * 1024
_NOTIFY_MAX_FILES = 400
_NOTIFY_LOOKBACK_S = 8 * DAY_S
_REASON_CAP = 500
_HOLD_CAP = 2000
_DATE_KEY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GRADE_OK = frozenset({"", "ok", "built", "pass", "success", "skipped"})
_FT_REASON_STATES = frozenset({"paid_wait", "needs_alfred", "blocked_input", "needs_rebase"})
_HOLD_FIELDS = ("id", "state", "title", "branch", "repo", "gate_verdict", "gate_by", "area", "updated")
# cost_cli route name -> routes.py cli_cost key. The lumped "free" total is not copied.
_COST_TO_ROUTE = (("rescue", "supergrok"), ("gate", "cursor"), ("claude", "claude"))
_SNAPSHOT_NAMES = ("grok-snapshot.json", "provider-snapshot.json", "route-snapshot.json")
_HOLD_MANIFEST_NAMES = ("held-batches.json", "holds-manifest.json", "p4-manifest.json")
_ONE_LINE_HEADING = re.compile(
    r"^##\s+One-line for Sarge\b(?:\s*\([^)]*\))?\s*:?\s*(.*)$",
    re.IGNORECASE,
)
_STATUS_DIGEST = re.compile(r"\bstatus=digest\b\s*(.*)$")
_DIGEST_STAMP = re.compile(r"^digest-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})")
_DIGEST_SUMMARY_KEYS = (
    "merged", "built", "failed", "gate_pass", "gate_fix", "escalated",
    "hold", "blocked", "running", "lanes_active",
)


_BUILDER_IDS = {
    "cc": "cc",
    "ccjob": "cc",
    "claude": "cc",
    "grok": "grok",
    "grokjob": "grok",
    "grokbot": "grokbot",
    "codex": "codex",
    "codexjob": "codex",
    "supergrok": "grok",
    "cursor": "cursor",
    "cursorjob": "cursor",
    "openclaw": "openclaw",
    "claw": "openclaw",
    "clawjob": "openclaw",
}


def _builder_id(value):
    """Normalize a lock prefix, launcher tool, or progress Builder line."""
    if not isinstance(value, str):
        return None
    parts = value.strip().lower().split()
    if not parts:
        return None
    return _BUILDER_IDS.get(parts[0])


def _terminal_status(status):
    """A missing status is finished. cc and cursor done lines usually have none."""
    if status is None or status == "":
        return True
    if not isinstance(status, str):
        return False
    if status in _TERMINAL_STATUS or status.startswith("incomplete"):
        return True
    return False


def _requeue_loop_alive(config, job):
    """True when this job's launch-fu loop pid is still alive."""
    if not isinstance(job, str) or not _SAFE_JOB.fullmatch(job):
        return False
    path = config.jobs_dir / ("launch-" + job + ".log")
    if _blocked(path) or not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            text = handle.read(8192).decode("utf-8", errors="replace")
    except OSError:
        return False
    pid = None
    for match in _ARMED_PID.finditer(text):
        try:
            pid = int(match.group(1))
        except ValueError:
            pid = None
    if not pid:
        return False
    try:
        return bool(locks.pid_alive(pid))
    except Exception:
        return False


def _blocked(path):
    """Secret, env, prompt, and home-agent paths the collector must not open."""
    try:
        path = Path(path).expanduser()
    except (TypeError, ValueError):
        return True
    name = path.name
    if name in ("askpass.sh", ".env") or name.startswith(".env.") or name.endswith(".env"):
        return True
    if name.startswith((".clawtask-", "PROMPT_", "BRIEF_")):
        return True
    if name.startswith(".mcp-") and name.endswith(".json"):
        return True
    return any(part in (".secrets", ".grok") for part in path.parts)


@dataclass(frozen=True)
class Config:
    home: Path
    ops_root: Path
    jobs_dir: Path
    claw_jobs_dir: Path
    output: Path
    cache: Path
    done_log: Path
    max_slots: int = 3

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        home = Path(env.get("HOME") or Path.home())
        ops = Path(env.get("WORKBOARD_OPS_ROOT") or env.get("OPS_ROOT") or "/media/4TB/ops")
        jobs = Path(env.get("WORKBOARD_JOBS_DIR") or home / "claude-jobs")
        return cls(
            home=home,
            ops_root=ops,
            jobs_dir=jobs,
            claw_jobs_dir=Path(env.get("WORKBOARD_CLAW_JOBS_DIR") or home / "claw-jobs"),
            output=Path(env.get("WORKBOARD_BOARD_PATH") or ops / "state" / "workboard.json"),
            cache=Path(env.get("WORKBOARD_CACHE") or home / ".cache" / "workboard" / "state.json"),
            done_log=Path(env.get("WORKBOARD_DONE_LOG") or jobs / "done.log"),
            max_slots=int(env.get("WORKBOARD_MAX_SLOTS", "3")),
        )


class FileCache:
    """Small, best-effort (inode, size, mtime) parsed-file cache."""

    def __init__(self, path):
        self.path = Path(path)
        self.entries = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("files"), dict):
                self.entries = raw["files"]
        except (OSError, ValueError, UnicodeError):
            pass

    def get(self, path, loader, namespace=None):
        path = Path(path)
        key = str(path.absolute())
        if namespace:
            key = f"{namespace}:{key}"
        try:
            stat = path.stat()
        except OSError:
            return None
        signature = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
        old = self.entries.get(key)
        if isinstance(old, dict) and old.get("signature") == signature:
            return old.get("value")
        value = loader(path)
        self.entries[key] = {"signature": signature, "value": value}
        if len(self.entries) > 4000:
            self.entries = dict(list(self.entries.items())[-3000:])
        return value

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".state-", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"version": 1, "files": self.entries}, handle, separators=(",", ":"))
                os.chmod(tmp, 0o600)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        except (OSError, TypeError, ValueError):
            pass


def _epoch(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _iso(epoch):
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def _done_epoch(record):
    if not record:
        return None
    try:
        local = datetime.now().astimezone().tzinfo
        return datetime.strptime(record["ts"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=local).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _read_json(path, cache, tail=False, max_bytes=TAIL_BYTES):
    path = Path(path)
    if _blocked(path):
        return None

    def load(target):
        try:
            with target.open("rb") as handle:
                if tail:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    handle.seek(max(0, size - TAIL_BYTES))
                    data = handle.read(TAIL_BYTES)
                    if size > TAIL_BYTES:
                        data = data.partition(b"\n")[2]
                else:
                    data = handle.read(max_bytes + 1)
                    if len(data) > max_bytes:
                        return None
            value = json.loads(data.decode("utf-8", errors="replace"))
            return value if isinstance(value, (dict, list)) else None
        except (OSError, ValueError, UnicodeError):
            return None
    return cache.get(path, load)


def _tail_text(path, cache):
    path = Path(path)
    if _blocked(path):
        return ""

    def load(target):
        try:
            with target.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - TAIL_BYTES))
                data = handle.read(TAIL_BYTES)
            if size > TAIL_BYTES:
                data = data.partition(b"\n")[2]
            return data.decode("utf-8", errors="replace")
        except OSError:
            return ""
    return cache.get(path, load) or ""


def _job_name(row):
    if not isinstance(row, dict):
        return None
    for key in ("id", "job", "item", "name"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def _queue_display_row(row):
    """id, title, and state only. STARTED stays STARTED so the UI cannot move it."""
    name = _job_name(row)
    if not name:
        return None
    raw_state = row.get("state")
    if isinstance(raw_state, str) and raw_state.strip():
        state = raw_state.strip()[:40]
    else:
        state = "queued"
    if state.upper() == "STARTED":
        state = "STARTED"
    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        title = row.get("label")
    if not isinstance(title, str) or not title.strip():
        title = name
    return {"id": name, "title": title.strip()[:200], "state": state}


def _queue_first(waiting):
    """Title or id of the first waiting row. None when nothing is waiting."""
    for row in waiting:
        view = _queue_display_row(row)
        if view and view["state"] != "STARTED":
            title = view.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
            return view["id"]
    return None


def _queue_rows_payload(rows, waiting):
    """Waiting rows plus STARTED rows marked immovable. No other manifest keys."""
    started = []
    for row in rows:
        if str(row.get("state", "")).upper() != "STARTED":
            continue
        view = _queue_display_row(row)
        if view:
            started.append(view)
    waiting_out = []
    for row in waiting:
        view = _queue_display_row(row)
        if view and view["state"] != "STARTED":
            waiting_out.append(view)
    return started + waiting_out


def _launcher_queue_state(row):
    state = row.get("state") or row.get("status") or "queued"
    return "STARTED" if str(state).lower() in ("launched", "started") else state


def _manifests(config, cache, state):
    paths = sorted(config.jobs_dir.glob("queue/*.state.json"))
    launcher = config.jobs_dir / "queue" / "queue.json"
    paths += [launcher, config.jobs_dir / "queue.json", config.ops_root / "queue.json"]
    for path in paths:
        if not path.is_file():
            continue
        data = _read_json(path, cache, max_bytes=(2 * 1024 * 1024 if path == launcher else TAIL_BYTES))
        rows = data.get("rows", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            continue
        rows = [row for row in rows if isinstance(row, dict)]
        if path == launcher:
            rows = [dict(row, id=_job_name(row), state=_launcher_queue_state(row)) for row in rows]
        queue_id = str(data.get("id") or path.name.removesuffix(".state.json").removesuffix(".json")) if isinstance(data, dict) else path.stem
        started = {_job_name(row) for row in rows if str(row.get("state", "")).upper() == "STARTED"}
        waiting = [row for row in queuestate.waiting_rows(rows, started)
                   if str(row.get("state", "queued")).lower() in ("queued", "held", "paid_wait", "")]
        current = next((_job_name(row) for row in rows if str(row.get("state", "")).upper() == "STARTED"), None)
        yield data if isinstance(data, dict) else {}, rows, waiting, {
            "id": queue_id,
            "paused": state["state"] == "paused",
            "current": current,
            "remaining": len(waiting),
            "runner_alive": state["state"] == "running",
            "rows": _queue_rows_payload(rows, waiting),
            "first": _queue_first(waiting),
        }


def _pool_summaries(config, cache, now):
    directory = config.jobs_dir / "queue"
    pools = []
    cursor = _read_json(directory / "cursor-pool.json", cache)
    if isinstance(cursor, dict):
        stamp = _epoch(cursor.get("as_of_epoch")) or _pt_epoch(cursor.get("as_of"))
        pct = cursor.get("pct")
        known = isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 <= pct <= 100
        stale = stamp is not None and now - stamp >= DAY_S
        pools.append({"id": "cursor-pool", "pct": pct if known and stamp is not None and not stale else None,
                      "resets": cursor.get("resets"), "stale": stale})

    trial = _read_json(directory / "composer-trial.json", cache)
    if isinstance(trial, dict):
        pools.append({"id": "composer-trial", "count": trial.get("count"), "limit": trial.get("limit")})

    grok = _read_json(directory / "grok-paid-wait.json", cache)
    if isinstance(grok, dict):
        stamp = _pt_epoch(grok.get("since") or grok.get("first_at")) or _pt_epoch(grok.get("at"))
        pools.append({"id": "grok-paid-wait", "reason": grok.get("reason"), "since": _usage_iso(stamp)})
    return pools


def _run_records(config, cache, names, now):
    directory = config.jobs_dir / "runs"
    try:
        candidates = []
        for path in directory.glob("*.json"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            recent = now - mtime <= DAY_S or any(name in path.name for name in names)
            if recent or now - mtime <= 8 * DAY_S:
                candidates.append((mtime, path, recent))
    except OSError:
        return [], []
    records = []
    cost_records = []
    for _, path, recent in sorted(candidates, reverse=True)[:1000]:
        record = _read_json(path, cache)
        if isinstance(record, dict):
            cost_records.append(record)
            if recent:
                records.append(record)
    return records, cost_records


def _log_candidates(record, builder, worktree, cache, log_path=None):
    path = log_path if isinstance(log_path, str) and log_path else record.get("log")
    if not isinstance(path, str) or not path or not _freetier_allowed(path) or not Path(path).is_file():
        return []
    text = _tail_text(Path(path), cache)
    found = []
    for line in reversed(text.splitlines()[-200:]):
        candidate = None
        if builder == "openclaw":
            candidate = nowdoing.from_openclaw(line)
        elif builder == "grok":
            candidate = nowdoing.from_grok_marker(line)
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            event = None
        if isinstance(event, dict):
            if builder in ("cc", "claude", "cursor") and event.get("type") == "assistant":
                message = event.get("message", {})
                content = message.get("content", []) if isinstance(message, dict) else []
                for part in reversed(content if isinstance(content, list) else []):
                    if isinstance(part, dict) and part.get("type") == "tool_use":
                        candidate = nowdoing.from_claude_tool(part.get("name"), part.get("input"), worktree)
                        break
            elif builder == "grok" and event.get("type") == "tool_call":
                candidate = nowdoing.from_grok(event.get("title"), event.get("path"), event.get("command"), worktree)
        if candidate:
            found.append(candidate)
        if len(found) == 3:
            break
    return found


def _progress_for(record, name, cache):
    checklist = record.get("checklist")
    if isinstance(checklist, dict) and isinstance(checklist.get("rows"), list):
        return checklist
    path = record.get("progress")
    worktree = record.get("worktree")
    candidates = [Path(path)] if isinstance(path, str) and path else []
    if isinstance(worktree, str) and worktree:
        candidates += [Path(worktree) / "docs" / "plans" / (name + ".progress.md"),
                       Path(worktree) / "docs" / "plans" / (cost_rollup.item_id(name) + ".progress.md")]
    for candidate in candidates:
        if candidate.is_file():
            return cache.get(candidate, progress.read_progress) or {}
    return {}


def _scrub_text(value):
    return scrub.scrub_line(value) if isinstance(value, str) else None


def _git_branch(worktree):
    """Current branch of an active worktree. None when git cannot answer."""
    if _blocked(worktree):
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "--abbrev-ref", "HEAD"],
            timeout=2,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    name = (result.stdout or "").strip()
    if not name or name == "HEAD" or any(ch.isspace() for ch in name):
        return None
    return name[:200]


def _has_merged_marker(config, item, branch):
    """True when merged/ has this item or branch. A slash in the name is __."""
    directory = config.jobs_dir / "merged"
    if not directory.is_dir():
        return False
    wanted = []
    for value in (item, branch):
        filename = stage.merged_filename(value) if isinstance(value, str) else None
        if filename and filename not in wanted:
            wanted.append(filename)
    if not wanted:
        return False
    try:
        found = {path.name for path in directory.iterdir() if path.is_file()}
    except OSError:
        return False
    return any(filename in found for filename in wanted)


def _branch_merged(worktree, branch):
    if not isinstance(worktree, str) or not worktree or _blocked(worktree):
        return False
    if not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", branch):
        return False
    ref = branch if branch.startswith(("refs/heads/", "refs/remotes/")) else "refs/heads/" + branch
    main_refs = ("refs/heads/main", "refs/remotes/origin/main")
    if ref in main_refs or branch in ("main", "origin/main") or not Path(worktree).is_dir():
        return False
    for main in main_refs:
        try:
            result = subprocess.run(["git", "-C", worktree, "merge-base", "--is-ancestor", ref, main],
                                    timeout=2, capture_output=True, check=False)
            if result.returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            return False
    return False


def _claw_branch(config, cache, name):
    """fix/<job> only when a launch-fu / FU queue tail actually names it."""
    if not isinstance(name, str) or not name or "/" in name:
        return None
    needle = "fix/" + name
    for rel in ("fu-queue.log", "queue/fu-queue.log", "launch-fu.log"):
        path = config.jobs_dir / rel
        if not path.is_file() or _blocked(path):
            continue
        if needle in (_tail_text(path, cache) or ""):
            return needle[:200]
    return None


def _backoff_from(text):
    if not isinstance(text, str) or not text:
        return None
    found = None
    for found in _BACKOFF.finditer(text):
        pass
    if found is None:
        return None
    return {"waited": int(found.group(1)), "total": int(found.group(2))}


def _reason_text(value):
    if isinstance(value, dict):
        detail = value.get("detail") or value.get("category")
        return detail if isinstance(detail, str) and detail else None
    if isinstance(value, str) and value and value != "no evidence":
        return value
    return None


_PROBLEM_STAGES = frozenset({"failed", "fix_needed", "stalled", "orphaned"})


def _attempt_token(item):
    """Identity of the latest attempt. A new run_id or start time is a new attempt."""
    if not isinstance(item, dict):
        return ""
    attempts = item.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        return ""
    last = attempts[-1]
    if not isinstance(last, dict):
        return ""
    run_id = last.get("run_id")
    if isinstance(run_id, str) and run_id.strip():
        return run_id.strip()[:200]
    n = last.get("n")
    started = last.get("started_at") if isinstance(last.get("started_at"), str) else ""
    n_text = "" if n is None else str(n)
    return (n_text + "@" + started)[:200]


def _is_problem_item(item):
    if item.get("stage") in _PROBLEM_STAGES:
        return True
    if item.get("problem"):
        return True
    claimed = item.get("claimed_unverified") or 0
    try:
        return int(claimed) > 0
    except (TypeError, ValueError):
        return False


def _attempt_newer_than(item, at):
    ack_epoch = _epoch(at)
    if ack_epoch is None:
        return False
    attempts = item.get("attempts") if isinstance(item.get("attempts"), list) else []
    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        started = _epoch(attempt.get("started_at"))
        if started is not None and started > ack_epoch:
            return True
    return False


def _ack_covers(item, ack):
    """True while this ack still matches the problem the operator saw."""
    if not isinstance(ack, dict):
        return False
    if any(key in ack for key in ("stage", "attempt", "problem")):
        stage = ack.get("stage")
        if isinstance(stage, str) and stage and item.get("stage") != stage:
            return False
        if "attempt" in ack:
            expected = ack.get("attempt") if isinstance(ack.get("attempt"), str) else ""
            if _attempt_token(item) != expected:
                return False
        return True
    return not _attempt_newer_than(item, ack.get("at"))


def _read_acks(config):
    path = config.jobs_dir / "workboard-acks.json"
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    acks = loaded.get("acks")
    if not isinstance(acks, dict):
        return {}
    return {key: value for key, value in acks.items() if isinstance(key, str) and isinstance(value, dict)}


def _semver_text(value):
    """N.N.N only. Anything else is not a deploy version."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if _SEMVER.fullmatch(text):
        return text
    return None


def _item_version(stage_info, facts):
    """Version from a deployed stage or a deploy marker. None when none exists."""
    if stage_info.get("stage") == "deployed":
        found = _semver_text(stage_info.get("detail")) or _semver_text(facts.get("deployed_version"))
        if found:
            return found
    found = _semver_text(facts.get("deployed_version"))
    if found:
        return found
    marker = facts.get("stage_marker")
    if isinstance(marker, str):
        match = _DEPLOY_MARKER.search(marker.strip())
        if match:
            return match.group(1)
    return None


def _commit_epoch(worktree, commit):
    """Committer epoch for one verified checklist hash. None when git cannot say."""
    if not isinstance(commit, str) or not progress.FULL_COMMIT_RE.fullmatch(commit):
        return None
    if not isinstance(worktree, str) or not worktree or _blocked(worktree):
        return None
    if not Path(worktree).is_dir():
        return None
    try:
        result = subprocess.run(
            ["git", "-C", worktree, "log", "-1", "--format=%ct", commit],
            timeout=2,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        epoch = int(text)
    except ValueError:
        return None
    if epoch < 0:
        return None
    return float(epoch)


def _verified_commit_times(rows, worktree, is_ancestor):
    """Epochs for done checklist rows whose commit is on the branch."""
    times = []
    if not isinstance(rows, list) or not isinstance(worktree, str):
        return times
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("state") not in ("done", "verified") and row.get("done") is not True:
            continue
        commit = row.get("commit")
        if not isinstance(commit, str) or not commit:
            continue
        try:
            on_branch = bool(is_ancestor(commit)) if is_ancestor is not None else False
        except Exception:
            on_branch = False
        if not on_branch:
            continue
        epoch = _commit_epoch(worktree, commit)
        if epoch is not None:
            times.append(epoch)
    return times


def _eta_history(config, cache, now):
    """Gate and merge-test durations from run records in the last 30 days."""
    directory = config.jobs_dir / "runs"
    try:
        paths = []
        for path in directory.glob("*.json"):
            try:
                if now - path.stat().st_mtime <= 30 * DAY_S:
                    paths.append(path)
            except OSError:
                continue
    except OSError:
        return []
    history = []
    for path in sorted(paths, key=lambda item: item.name)[:1000]:
        record = _read_json(path, cache)
        if not isinstance(record, dict):
            continue
        kind = record.get("kind")
        if kind not in ("gate", "merge_test"):
            continue
        started = _epoch(record.get("started_at"))
        ended = _epoch(record.get("ended_at"))
        builder = _builder_id(record.get("builder"))
        if started is None or ended is None or not builder:
            continue
        if ended <= started or ended > now or ended < now - 30 * DAY_S:
            continue
        history.append({
            "builder": builder,
            "stage": kind,
            "started_at": started,
            "ended_at": ended,
        })
    return history


def _log_mtime(path):
    """mtime of one log. None when the path is missing, blocked, or unreadable."""
    if not isinstance(path, str) or not path or _blocked(path):
        return None
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return None


def _launcher_log(jobs_dir, job, started_at):
    if started_at is None or not re.fullmatch(r"[A-Za-z0-9._+-]+", job):
        return None
    # The launcher computes the filename before the inner process writes its lock.
    for offset in (0, 60):
        minute = datetime.fromtimestamp(started_at - offset, PT).strftime("%Y%m%d-%H%M")
        path = jobs_dir / f"{minute}-{job}.log"
        if _freetier_allowed(path) and path.is_file():
            return str(path)
    return None


_REVIEW_VERDICT = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:[-*]\s+)?\**VERDICT\**\s*:\s*\**\s*(.*)$", re.IGNORECASE,
)


def _review_verdict(path):
    try:
        with path.open("rb") as handle:
            data = handle.read(TAIL_BYTES + 1)
        text = data[:TAIL_BYTES].decode("utf-8", errors="replace")
        if path.name.endswith("findings.json"):
            if len(data) > TAIL_BYTES:
                return None
            findings = json.loads(text)
            if isinstance(findings, dict):
                verdict = findings.get("verdict")
                return verdict if verdict in ("PASS", "FIX NEEDED", "pending") else None
            if isinstance(findings, list) and all(isinstance(row, dict) and row.get("id") for row in findings):
                return "FIX NEEDED" if findings else "PASS"
        else:
            for line in text.splitlines():
                match = _REVIEW_VERDICT.match(line)
                if match:
                    value = re.match(r"(PASS|FIX NEEDED)\b", match[1], re.IGNORECASE)
                    return value[1].upper() if value else "pending"
    except (OSError, ValueError):
        pass
    return None


def _latest_review(directory, item_id, cache, now):
    if not re.fullmatch(r"[A-Za-z0-9._:+-]+", item_id):
        return "pending", None
    prefix = "rev-" + item_id
    candidates = []
    for path in directory.glob(prefix + "*"):
        suffix = path.name[len(prefix):]
        if not suffix.startswith((".", "-", "_")) or not suffix.endswith((".md", "findings.json")):
            continue
        if path.is_symlink() or not _freetier_allowed(path) or not path.is_file():
            continue
        stamp = _log_mtime(str(path))
        if stamp is not None and stamp <= now:
            candidates.append((stamp, path.suffix == ".md", path))
    if not candidates:
        return "pending", None
    stamp, _, path = max(candidates)
    verdict = cache.get(path, _review_verdict, namespace="review-verdict")
    return verdict or "pending", int(now - stamp)


def _token_count(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}", value):
        return int(value)
    if type(value) is int and value >= 0:
        return value
    return None


def _item_tokens(record, usage):
    tokens = record.get("tokens")
    if not isinstance(tokens, dict):
        tokens = usage.get("tokens") or {}
    if "in" in tokens or "out" in tokens:
        return {key: _token_count(tokens.get(key)) for key in ("in", "out")}
    blocks = [block for block in tokens.values() if isinstance(block, dict)]
    result = {}
    for key in ("in", "out"):
        values = [_token_count(block.get(key)) for block in blocks]
        result[key] = sum(values) if values and None not in values else None
    return result


def _item_account(builder, profile):
    if builder == "cc":
        return f"claude {profile}" if profile else None
    return {"grok": "supergrok", "grokbot": "supergrok", "codex": "codex", "cursor": "cursor",
            "openclaw": "free lane"}.get(builder)


def _is_review_run(record):
    if record.get("kind") in ("gate", "review"):
        return True
    run_id = record.get("run_id")
    # Older launchers recorded review jobs with kind=build.
    return isinstance(run_id, str) and _REVIEW_RUN_ID.match(run_id) is not None


def _make_item(name, facts, records, config, cache, now, history=None):
    done = facts.get("done") or {}
    slot = facts.get("slot") or {}
    queue_row = facts.get("queue_row") or {}
    ordered = sorted(records, key=lambda row: _epoch(row.get("started_at")) or _epoch(row.get("ended_at")) or 0)
    record = ordered[-1] if ordered else {}
    running = bool(facts.get("running"))
    queued = facts.get("queue_state") in ("queued", "held")
    worktree = record.get("worktree") or slot.get("worktree")
    parsed_progress = _progress_for(record, name, cache)
    if not isinstance(parsed_progress, dict):
        parsed_progress = {}
    slot_builder = _builder_id(slot.get("builder"))
    family = record.get("family")
    record_builder = _builder_id(record.get("builder")) or _builder_id(record.get("tool"))
    if record_builder is None and isinstance(family, str):
        record_builder = "codex" if family.lower() == "openai" else _builder_id(family)
    builder = (
        (slot_builder if slot.get("alive") else None)
        or ("openclaw" if facts.get("claw_running") else None)
        or record_builder
        or _builder_id(done.get("tool"))
        or slot_builder
        or _builder_id(queue_row.get("builder"))
        or _builder_id(parsed_progress.get("builder"))
    )
    done_extra = done.get("extra") or {}
    usage_row = (facts.get("claude_usage") or {}) if builder in (None, "cc") else {}
    profile = None
    if builder == "cc":
        raw_profile = slot.get("profile") or record.get("profile") or done_extra.get("profile")
        if str(raw_profile) in {"1", "2", "p1", "p2"}:
            profile = "p" + str(raw_profile)[-1]
    rows = parsed_progress.get("rows")
    rows = rows if isinstance(rows, list) else []
    done_status = done.get("status")
    job_name = name if isinstance(name, str) else ""
    job_kind = locks.slot_kind({"job": job_name})
    recorded_kind = record.get("kind") if not slot.get("alive") else None
    review_run = _is_review_run(record)
    gate_name = job_kind == "reviews" or (not slot.get("alive") and review_run)
    chain_name = job_kind == "merge_tests" or recorded_kind == "merge_test"
    build_record = next((row for row in reversed(ordered)
                         if row.get("kind") == "build" and not _is_review_run(row)), {})
    build_ok = build_record.get("status") == "ok" or (
        not build_record and not gate_name and not chain_name and done_status == "ok")
    item_id = cost_rollup.item_id(name)
    verdict, review_age = _latest_review(config.jobs_dir / "reviews", item_id, cache, now)
    started = _epoch(record.get("started_at")) or _epoch(parsed_progress.get("started"))
    if started is None:
        started = slot.get("started_at") if running else _done_epoch(done)
    ended = _epoch(record.get("ended_at")) or (_done_epoch(done) if not running and not queued else None)
    completed_stage = (gate_name or chain_name) and (
        done_status == "ok" or (ended is not None and record.get("status") == "ok"))
    stage_facts = {
        "done_status": done_status,
        "claw_status": record.get("status") if record.get("ended_at") else None,
        "build_ok": build_ok,
        "commits_not_on_main": build_record.get("commits_on_branch") if build_record else record.get("commits_on_branch"),
        "non_build_completed": completed_stage,
        "review_completed": review_run and not running and completed_stage,
        "non_build": (gate_name or chain_name) and not build_record,
        "running": running,
        "builder": builder,
        "holds_build_slot": running and not gate_name and not chain_name,
        "lock_pid_dead": bool(slot.get("orphaned")),
        "queue_state": facts.get("queue_state"),
        "gate_running": running and gate_name,
        "merge_test_running": running and chain_name,
        "requeue_loop_alive": bool(facts.get("requeue_loop_alive")),
        "log_idle_s": None,
        "turns": record.get("turns"),
    }
    for key in ("newest_review_verdict", "build_started_after_review", "gate_running",
                "review_without_verdict", "merge_test_running", "merge_test_rc",
                "merge_test_new_failures", "stage_marker", "deployed_version", "live_version"):
        if key in record:
            stage_facts[key] = record[key]
    # A live revc*/chain-* job is a gate or merge test even when the newest record says otherwise.
    if running and gate_name:
        stage_facts["holds_build_slot"] = False
        stage_facts["gate_running"] = True
        stage_facts["merge_test_running"] = False
    elif running and chain_name:
        stage_facts["holds_build_slot"] = False
        stage_facts["merge_test_running"] = True
        stage_facts["gate_running"] = False
    recent = any((_epoch(rec.get("ended_at")) or now) >= now - DAY_S for rec in ordered)
    branch = build_record.get("branch") or record.get("branch") or queue_row.get("branch") or parsed_progress.get("branch")
    if not branch and (running or recent) and isinstance(worktree, str) and worktree and Path(worktree).is_dir():
        branch = _git_branch(worktree)
    if not branch and builder == "openclaw":
        branch = _claw_branch(config, cache, job_name)
    stage_facts["merged_marker"] = _has_merged_marker(config, item_id, branch)
    marker = stage_facts.get("stage_marker")
    verifying = isinstance(marker, str) and marker.startswith("verifying")
    if not stage_facts["merged_marker"] and (build_ok or (not running and verifying)):
        stage_facts["branch_merged"] = _branch_merged(build_record.get("worktree") or worktree, branch)
    if review_age is not None and verdict != "pending":
        stage_facts["newest_review_verdict"] = verdict
        build_started = _epoch(build_record.get("started_at")) or (started if not gate_name and not chain_name else None)
        stage_facts["build_started_after_review"] = build_started is not None and build_started > now - review_age
    launcher_log = _launcher_log(config.jobs_dir, job_name, slot.get("started_at")) if slot.get("alive") else None
    paths = [path for path in (record.get("log"), done.get("log"), launcher_log)
             if isinstance(path, str) and path and _freetier_allowed(path) and Path(path).is_file()]
    log_path = max(paths, key=lambda path: _log_mtime(path) or 0, default=None)
    # Stall only when all known logs are old.
    log_mtime = _log_mtime(log_path)
    if running and log_mtime is not None:
        stage_facts["log_idle_s"] = max(0, now - log_mtime)
    if running and log_path:
        backoff = _backoff_from(_tail_text(Path(log_path), cache))
        if backoff:
            stage_facts["backoff"] = backoff
    activity_times = [value for value in (log_mtime, ended, started, now - review_age if review_age is not None else None)
                      if value is not None and value <= now]
    last_activity = int(now - max(activity_times)) if activity_times else None
    verifying_since = ended or (started if not running else None)
    stage_facts["verifying_age_s"] = now - verifying_since if verifying_since is not None else None
    stage_info = stage.stage_for(stage_facts)
    version = _item_version(stage_info, stage_facts)

    pct_rows = [{"done": row.get("state") in ("done", "verified") or row.get("done") is True,
                 "text": str(row.get("label", row.get("text", ""))) + " " + str(row.get("commit", ""))}
                for row in rows if isinstance(row, dict)]
    can_git = (running or recent) and isinstance(worktree, str) and worktree and Path(worktree).is_dir() and any(row["done"] for row in pct_rows) and not _blocked(worktree)
    ancestor = progress.git_is_ancestor(worktree, branch or "HEAD") if can_git else lambda _commit: False
    pct = percent.percent_for(stage_info["stage"], rows=pct_rows, is_ancestor=ancestor,
                              turns=record.get("turns"), max_turns=parsed_progress.get("cap"))
    checklist_label = next((row.get("label") for row in rows if isinstance(row, dict)
                            and row.get("state") not in ("done", "verified")), None)
    current_detail = record.get("now") or queue_row.get("now")
    now_label = _scrub_text(current_detail)
    if running:
        now_label = nowdoing.now_doing(
            _log_candidates(record, builder, worktree, cache, log_path), checklist_label,
            _tail_text(Path(log_path), cache) if log_path else None, current_detail)
    detail = _reason_text(stage_info.get("detail"))
    reason = _scrub_text(detail if detail == "waiting for merge/gate" else (
        _reason_text(done.get("reason")) or _reason_text(record.get("reason"))
        or _reason_text(queue_row.get("reason")) or detail))
    position = facts.get("queue_position")
    remaining_rows = sum(not row["done"] for row in pct_rows) if pct_rows else None
    verified_times = _verified_commit_times(rows, worktree if can_git else None, ancestor if can_git else None)
    eta_line = eta.eta_text({"state": stage_info["stage"], "builder": builder,
                             "stalled": stage_info["stage"] == "stalled",
                             "backoff": stage_info.get("detail") == "waiting (rate limit)",
                             "jobs_ahead": max(0, (position or 1) - 1),
                             "verified_times": verified_times,
                             "remaining_rows": remaining_rows,
                             "attempt_started_at": started}, history or [], now)
    if position:
        queue_text = "#%d" % position
    else:
        queue_text = None
    if isinstance(eta_line, str) and eta_line and stage_info["stage"] in ("queued", "building"):
        queue_text = "%s · %s" % (queue_text, eta_line) if queue_text else eta_line
    attempts = []
    for rec in ordered:
        attempts.append({"kind": rec.get("kind"), "n": rec.get("attempt"), "status": rec.get("status"),
                         "reason": _reason_text(rec.get("reason")), "run_id": rec.get("run_id"),
                         "started_at": rec.get("started_at"), "ended_at": rec.get("ended_at")})
    if not attempts and done:
        attempts.append({"kind": "build", "n": done.get("attempts"), "status": done_status,
                         "reason": done.get("reason"), "started_at": _iso(started), "ended_at": _iso(ended)})
    checklist = [{"label": _scrub_text(row.get("label")), "state": row.get("state"),
                  "commit": row.get("commit")} for row in rows if isinstance(row, dict)]
    completed_usage = usage_row if not record and not running else {}
    cost = _usd(record.get("cost_usd"))
    if cost is None:
        cost = _usd(done_extra.get("cost_usd")) if not running else None
    if cost is None:
        cost = _usd(completed_usage.get("cost_usd"))
    tokens = _item_tokens(record, completed_usage)
    item = {
        "id": item_id, "builder": builder,
        "builder_label": donelog.BUILDER_LABELS.get(builder, builder) if builder else None,
        "model": record.get("model") or queue_row.get("model") or done_extra.get("model") or usage_row.get("model"),
        "profile": profile,
        "family": _scrub_text(record.get("family") or done_extra.get("family")),
        "effort": _scrub_text(record.get("effort") or done_extra.get("effort")),
        "account": _item_account(builder, profile),
        "cost_usd": cost, "tokens": tokens,
        "provider": record.get("provider") or queue_row.get("provider"), "branch": branch, "stage": stage_info["stage"],
        "problem": stage_info.get("problem"),
        "reason": reason,
        "percent": pct.get("percent"), "percent_kind": pct.get("kind"),
        "claimed_unverified": pct.get("claimed_unverified", 0), "now": now_label,
        "started_at": _iso(started), "elapsed_s": max(0, int((ended or now) - started)) if started is not None else None,
        "last_activity_s": last_activity,
        "queue": queue_text, "verdict": verdict, "review_age_s": review_age,
        "title": _scrub_text(record.get("title") or queue_row.get("title") or parsed_progress.get("title")),
        "why": _scrub_text(record.get("why") or queue_row.get("why") or _reason_text(done.get("reason"))),
        "run_id": record.get("run_id"), "usage": f"${cost:.2f}" if cost is not None else None,
        "attempts": attempts, "checklist": checklist,
        "_ended": ended, "_active": running or queued,
    }
    if item_id.startswith(_HOUSEKEEPING_PREFIXES):
        item["housekeeping"] = True
    if version:
        item["version"] = version
    return item


def _usage_fraction(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
        return value
    return None


def _usage_iso(value):
    try:
        return _iso(_epoch(value))
    except (ValueError, OverflowError, OSError):
        return None


def _probe_result(path, cache):
    fallback = {}
    for line in reversed(_tail_text(path, cache).splitlines()):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") not in ("result", "rate_limit_event"):
            continue
        candidates = (row, row.get("rate_limit_info"), row.get("result"))
        for candidate in candidates:
            if not isinstance(candidate, dict) or not isinstance(candidate.get("unifiedWindows"), dict):
                continue
            info = {**row, **candidate}
            if row["type"] == "result":
                return info
            if not fallback:
                fallback = info
    return fallback


def _claude_profile(path, cache, now):
    info = _probe_result(path, cache)
    try:
        stamp = path.stat().st_mtime if info else None
    except OSError:
        stamp = None
    age = max(0, int(now - stamp)) if stamp is not None else None
    stale = stamp is not None and now - stamp > CLAUDE_STALE_S
    windows = info.get("unifiedWindows", {})
    profile = {"resets": {}, "age_s": age, "read_at": _iso(stamp), "stale": stale}
    statuses = ("allowed", "allowed_warning", "rejected")
    status = info.get("status")
    if status not in statuses:
        status = "unknown"
    for key in CLAUDE_WINDOWS:
        window = windows.get(key)
        if not isinstance(window, dict):
            window = {}
        profile[key] = _usage_fraction(window.get("utilization"))
        reset = _usage_iso(window.get("resetsAt"))
        if reset:
            profile["resets"][key] = reset
        window_status = window.get("status")
        if window_status in statuses and (status == "unknown" or statuses.index(window_status) > statuses.index(status)):
            status = window_status
    overage = [info[key] for key in ("isUsingOverage", "overageInUse") if isinstance(info.get(key), bool)]
    profile["overage"] = any(overage) if overage else None
    profile["status"] = "stale" if stale else status
    return profile


def _pt_epoch(value):
    if not isinstance(value, str):
        return _epoch(value)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=PT)).timestamp()


def _profile1_hold(config, cache):
    value = _tail_text(config.jobs_dir / ".cc-profile1-hold-until", cache).strip()
    return _pt_epoch(value)


def _usage(config, cache, now):
    profiles = {
        name: _claude_profile(config.jobs_dir / "queue" / f"usage-probe-{name}.log", cache, now)
        for name in ("p1", "p2")
    }
    hold_until = _profile1_hold(config, cache)
    profiles["p1"]["hold_until"] = _iso(hold_until)
    profiles["p1"]["on_hold"] = hold_until is not None and hold_until > now

    aggregate = {"profiles": profiles, "resets": {}, "source": "usage-probe",
                 "age_s": None, "read_at": None}
    stale_override = False
    for path in (config.jobs_dir / "claude-usage.json", config.ops_root / "state" / "claude-usage.json"):
        raw = _read_json(path, cache)
        if not isinstance(raw, dict):
            continue
        values = {key: _usage_fraction(raw.get(key)) for key in CLAUDE_WINDOWS}
        stamp = _epoch(raw.get("read_at"))
        if not any(value is not None for value in values.values()) or not _usage_iso(stamp):
            continue
        if now - stamp <= CLAUDE_STALE_S:
            resets = raw.get("resets")
            aggregate.update(values, read_at=_iso(stamp), age_s=max(0, int(now - stamp)),
                             source="claude-usage.json", stale=False)
            if isinstance(resets, dict):
                aggregate["resets"] = {key: reset for key in CLAUDE_WINDOWS
                                       if (reset := _usage_iso(resets.get(key)))}
            return aggregate
        stale_override = True
        break

    selected = []
    for key in CLAUDE_WINDOWS:
        fresh = [profile for profile in profiles.values()
                 if not profile["stale"] and profile[key] is not None]
        worst = max(fresh, key=lambda profile: (profile[key], profile["resets"].get(key, "")), default=None)
        aggregate[key] = worst[key] if worst else None
        if worst:
            selected.append(worst)
            if key in worst["resets"]:
                aggregate["resets"][key] = worst["resets"][key]
    readings = selected or [profile for profile in profiles.values() if profile["age_s"] is not None]
    if readings:
        oldest = max(readings, key=lambda profile: profile["age_s"])
        aggregate.update(age_s=oldest["age_s"], read_at=oldest["read_at"])
    aggregate["stale"] = not selected and (stale_override or any(profile["stale"] for profile in profiles.values()))
    return aggregate


def _usd(value):
    if isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _csv_costs(path):
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as handle:
            rows = []
            for fields in csv.reader(handle):
                if len(fields) < 2 or not fields[1].strip() or fields[:2] == ["time", "job"]:
                    continue
                rows.append({"item": fields[1].strip(), "builder": "claude", "kind": "build",
                             "ended": fields[0], "cost_kind": "estimate",
                             "model": (fields[2].strip() or None) if len(fields) > 2 else None,
                             "tokens": {"in": _token_count(fields[4]), "out": _token_count(fields[5])}
                             if len(fields) > 5 else None,
                             "cost_usd": _usd(fields[7]) if len(fields) > 7 else None})
            return rows
    except (OSError, csv.Error):
        return None


def _ledger_stamp(row):
    stamp = _pt_epoch(row.get("ended") or row.get("started"))
    return stamp if _usage_iso(stamp) else None


def _cost_rows(records, csv_rows):
    rows = []
    by_job = {}
    seen = set()
    for record in records:
        key = ledger.ledger_key(record)
        if key in seen:
            continue
        row = ledger.ledger_row(record)
        if row is None:
            continue
        seen.add(key)
        row["item"] = _job_name(record)
        row["cost_usd"] = _usd(row["cost_usd"])
        rows.append(row)
        if row["item"] and _builder_id(row["builder"]) == "cc":
            by_job.setdefault(row["item"], []).append((_ledger_stamp(row), row))

    # Claude writes usage.csv to minute precision. Match each CSV completion to
    # at most one nearby run record and keep distinct retries of the same job.
    for csv_row in sorted(csv_rows, key=lambda row: _ledger_stamp(row) or 0):
        stamp = _ledger_stamp(csv_row)
        candidates = by_job.get(csv_row["item"], [])
        nearby = [(abs(stamp - ended), index) for index, (ended, _) in enumerate(candidates)
                  if stamp is not None and ended is not None and abs(stamp - ended) <= 300]
        if nearby:
            _, index = min(nearby)
        elif len(candidates) == 1 and (stamp is None or candidates[0][0] is None):
            index = 0
        else:
            rows.append(csv_row)
            continue
        _, match = candidates.pop(index)
        if match["cost_usd"] is None:
            match["cost_usd"] = csv_row["cost_usd"]
            match["cost_kind"] = csv_row["cost_kind"]
        if _ledger_stamp(match) is None:
            match["ended"] = csv_row["ended"]
    return rows


def _ledger(now, records, csv_rows):
    rows = _cost_rows(records, csv_rows)
    today = datetime.fromtimestamp(now, PT).date()
    week_start = today.toordinal() - today.weekday()
    today_amounts = []
    week_amounts = []
    partial = not rows
    for row in rows:
        amount = row["cost_usd"]
        stamp = _ledger_stamp(row)
        partial |= amount is None or stamp is None
        if stamp is None or stamp > now:
            continue
        date = datetime.fromtimestamp(stamp, PT).date()
        if date == today and amount is not None:
            today_amounts.append(amount)
        if date.toordinal() >= week_start and amount is not None:
            week_amounts.append(amount)
    return {"today_usd": math.fsum(today_amounts) if today_amounts else None,
                   "week_usd": math.fsum(week_amounts) if week_amounts else None,
                   "saved_usd": None, "saved_basis": "unknown", "partial": partial}


def _provider_log_path(value, root):
    if not isinstance(value, str):
        return None
    try:
        path = Path(value).resolve()
        return path if path.is_relative_to(root.resolve()) and not _blocked(path) else None
    except (OSError, ValueError, RuntimeError):
        return None


def _claude_log_profile(path):
    try:
        with path.open("rb") as handle:
            match = re.match(rb"===== ccjob profile=([12])\b", handle.read(128))
            return f"p{match[1].decode('ascii')}" if match else None
    except OSError:
        return None


def _chain_log_provider(path):
    # Legacy chain records can omit the provider saved in OpenClaw's agent metadata.
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - TAIL_BYTES))
            text = handle.read(TAIL_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None
    decoder = json.JSONDecoder()
    provider = None
    for match in re.finditer(r'"agentMeta"\s*:\s*(?=\{)', text):
        try:
            meta, _ = decoder.raw_decode(text, match.end())
        except ValueError:
            continue
        value = meta.get("provider")
        if isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", value):
            provider = value
    return provider


def _provider_records(config, cache, records, done_records):
    done_profiles = {
        row["log"]: profile
        for row in done_records
        if _builder_id(row.get("tool")) == "cc"
        and (profile := provider_health.claude_profile(row.get("extra", {}).get("profile")))
    }
    for record in records:
        log = record.get("log")
        if record.get("builder") in provider_health.CLAUDE_BUILDERS:
            profile = provider_health.claude_profile(record.get("profile") or record.get("cc_profile"))
            if not profile and isinstance(log, str):
                profile = done_profiles.get(log)
            if not profile and (path := _provider_log_path(log, config.jobs_dir)):
                profile = cache.get(path, _claude_log_profile, namespace="claude-profile")
            if profile:
                record = dict(record, profile=profile)
        elif record.get("builder") == "openclaw" and record.get("provider") == "chain":
            if not record.get("tokens") and not record.get("resolved_provider"):
                if path := _provider_log_path(log, config.claw_jobs_dir):
                    record = dict(record, resolved_provider=cache.get(path, _chain_log_provider, namespace="chain-provider"))
        yield record


def _claude_provider_hint(profile, now):
    resets = {key: when for key, value in profile["resets"].items()
              if (when := _epoch(value)) is not None and when > now}
    if profile.get("on_hold"):
        return "amber", profile["hold_until"], "Claude profile is on hold."
    if profile["stale"]:
        return "stale", None, None

    short = profile["five_hour"]
    weekly = profile["seven_day"]
    limits = []
    if short is not None and short >= 0.85:
        limits.append("five_hour")
    if weekly is not None and weekly >= 0.98:
        limits.append("seven_day")
    if limits or profile["status"] == "rejected" or profile["overage"]:
        reset = max((resets[key] for key in limits if key in resets), default=None)
        if not limits and not profile["overage"]:
            reset = resets.get("five_hour") or resets.get("seven_day")
        return "amber", _iso(reset), "Claude usage gate is active."
    if profile["status"] == "allowed_warning":
        return "amber", _iso(resets.get("five_hour") or resets.get("seven_day")), None
    if short is not None or weekly is not None:
        return None, _iso(resets.get("five_hour") or resets.get("seven_day")), None
    return None, None, None


def _provider_summaries(config, cache, now, records, done_records, claude, pools):
    records = _provider_records(config, cache, records, done_records)
    health = provider_health.provider_health(records, now=datetime.fromtimestamp(now, timezone.utc))
    hints = {f"claude-{name}": _claude_provider_hint(profile, now)
             for name, profile in claude["profiles"].items()}
    if _file_stamp(config.jobs_dir / "queue" / "grok-paid-wait.json") is not None:
        grok = next((pool for pool in pools if pool["id"] == "grok-paid-wait"), {})
        reason = grok.get("reason")
        hints["grok"] = ("amber", None, reason if isinstance(reason, str) and reason.strip()
                         else "Grok is waiting for paid usage.")

    rows = []
    for key in sorted(set(health) | set(provider_health.PAID_PROVIDERS)):
        stats = health.get(key, {})
        state, reset, blocked = hints.get(key, (None, None, None))
        backoff = bool(blocked or stats.get("backoff_now"))
        seconds = math.ceil(_epoch(reset) - now) if reset and backoff else None
        rows.append({"id": key, "runs": stats.get("runs"), "ok": stats.get("ok"),
                     "rate_limits": stats.get("rate_limits"), "timeouts": stats.get("timeouts"),
                     "backoff_now": backoff, "backoff_s": seconds if seconds and seconds > 0 else None,
                     "last_success": stats.get("last_success"), "state": state or stats.get("state", "unknown"),
                     "reset_at": reset, "blocked_reason": blocked})
    return rows


def _running_accounts(slots, claw_jobs):
    """Live lock counts per account id (p1, p2, codex, cursor, supergrok, free)."""
    counts = {}
    free_jobs = set(claw_jobs)
    for slot in slots:
        if not slot.get("alive"):
            continue
        builder = _builder_id(slot.get("builder"))
        if slot.get("job") in free_jobs or builder == "openclaw":
            key = "free"
        elif builder == "cc":
            raw = str(slot.get("profile") or "")
            key = "p" + raw[-1] if raw[-1:] in ("1", "2") else None
        else:
            key = {"grok": "supergrok", "grokbot": "supergrok", "codex": "codex",
                   "cursor": "cursor"}.get(builder)
        if key:
            counts[key] = counts.get(key, 0) + 1
            free_jobs.discard(slot.get("job"))
    counts["free"] = counts.get("free", 0) + len(free_jobs)
    return counts


def _file_stamp(path):
    try:
        return _iso(path.stat().st_mtime)
    except OSError:
        return None


def _needs_sarge(config, cache, claude, pools, slots, daemon):
    rows = []

    def add(id_, severity, text, since):
        rows.append({"id": id_, "severity": severity, "text": text, "since": since})

    grok_path = config.jobs_dir / "queue" / "grok-paid-wait.json"
    if (grok_stamp := _file_stamp(grok_path)) is not None:
        paid_wait = next((pool for pool in pools if pool["id"] == "grok-paid-wait"), {})
        add("grok-paid-wait", "warn", "Grok is waiting for paid usage.", paid_wait.get("since") or grok_stamp)

    profiles = claude["profiles"]
    p1 = profiles["p1"]
    if p1["on_hold"]:
        add("claude-p1-hold", "warn", "Claude profile 1 is on hold.",
            _file_stamp(config.jobs_dir / ".cc-profile1-hold-until"))
    if not p1["stale"] and p1["seven_day"] is not None and p1["seven_day"] >= 0.95:
        add("claude-p1-weekly", "warn", "Claude profile 1 weekly usage has reached 95%.", p1["read_at"])
    for name, profile in profiles.items():
        usage = profile["five_hour"]
        if not profile["stale"] and usage is not None and usage >= 0.90:
            add(f"claude-{name}-five-hour", "warn",
                f"Claude profile {name[-1]} five-hour usage has reached 90%.", profile["read_at"])

    for slot in slots:
        if slot["orphaned"]:
            number = slot["slot"]
            path = config.jobs_dir / (".lock" if number == 1 else f".lock.s{number}")
            add(f"orphaned-slot-{number}", "error", f"Builder slot {number} has an orphaned lock.", _file_stamp(path))

    if daemon["pid_alive"] is False:
        add("ftq-daemon-dead", "error", "The free-tier queue daemon is down.", daemon["since"])
    # The retired FU queue no longer raises a Needs Sarge item (WP-D2, Sarge r2 ruling).

    for line in _tail_text(config.jobs_dir / "needs-sarge.jsonl", cache).splitlines()[-100:]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            rows.append(event)
    return rows


def _freetier_allowed(path):
    """True when path is not a secret, env, prompt, or home-agent file.

    Symlinks are resolved before the check so a free-tier name cannot point
    at ~/.secrets, ~/.openclaw, or an env file.
    """
    try:
        path = Path(path).expanduser()
    except (TypeError, ValueError):
        return False
    if _blocked(path) or any(part in _FT_FORBIDDEN for part in path.parts):
        return False
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return False
    if _blocked(resolved) or any(part in _FT_FORBIDDEN for part in resolved.parts):
        return False
    return True


def _freetier_paths(config):
    claw = config.home / "claw" / "freetier"
    state = claw / "state"
    return {
        "lanes": claw / "lanes.json",
        "pause": claw / "PAUSE",
        "queue": claw / "queue.json",
        "cooldown": state / "cooldown.json",
        "or_quota": state / "or-quota.json",
        "lane_day": state / "lane-day.json",
        "grades": config.jobs_dir / "freetier-grades.csv",
        "catalog": state / "catalog.json",
        "test_queue": state / "test-queue.json",
        "probation": state / "probation.json",
        "timeouts": state / "model-timeouts.json",
        "resets": state / "reset-cache.json",
        "cascade": state / "cascade-decisions.jsonl",
        "digest_state": state / "digest.json",
        "daemon": claw / "daemon.pid",
        "digests": config.jobs_dir / "digests",
        "legacy_digests": config.jobs_dir / "freetier" / "digests",
    }


def _load_ft_json(path, cache):
    """Load one free-tier JSON object. Missing or unreadable returns None."""
    path = Path(path)
    if not _freetier_allowed(path) or not path.is_file():
        return None

    def load(target):
        try:
            if target.stat().st_size > _FT_MAX_BYTES or not _freetier_allowed(target):
                return None
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        return data if isinstance(data, dict) else None

    value = cache.get(path, load)
    return value if isinstance(value, dict) else None


def _load_ft_queue(path, cache):
    """The ftq queue is about 3 MB, over _FT_MAX_BYTES. Load it with its own cap and
    keep a slim copy. (F6: the generic loader returned None for it, so every lane
    showed idle with no job.) Missing or unreadable returns None."""
    path = Path(path)
    if not _freetier_allowed(path) or not path.is_file():
        return None

    def load(target):
        try:
            if target.stat().st_size > _FT_QUEUE_MAX_BYTES or not _freetier_allowed(target):
                return None
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        if not isinstance(data, dict):
            return None
        import tools.workboard.freetier_testing as freetier_testing
        return freetier_testing.slim_queue(data)

    value = cache.get(path, load, namespace="ftq-slim")
    return value if isinstance(value, dict) else None


def _load_ft_jsonl_tail(path, lines=20):
    """Last ``lines`` JSON objects of a small jsonl file. Missing returns None."""
    path = Path(path)
    if not _freetier_allowed(path) or not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - _FT_DIGEST_TAIL))
            data = handle.read(_FT_DIGEST_TAIL)
    except OSError:
        return None
    rows = []
    for raw in data.decode("utf-8", errors="replace").splitlines()[-(lines + 1):]:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows[-lines:]


def _load_grades(path, cache):
    """CSV grade rows. A missing file is an empty list, not a collect failure."""
    path = Path(path)
    if not _freetier_allowed(path) or not path.is_file():
        return []

    def load(target):
        try:
            if target.stat().st_size > _FT_MAX_BYTES or not _freetier_allowed(target):
                return []
            with target.open(newline="", encoding="utf-8", errors="replace") as handle:
                rows = []
                for row in csv.DictReader(handle):
                    if not isinstance(row, dict):
                        continue
                    rows.append({key: value for key, value in row.items() if isinstance(key, str)})
                    if len(rows) >= 20000:
                        break
            return rows
        except (OSError, UnicodeError, csv.Error):
            return []

    value = cache.get(path, load)
    return value if isinstance(value, list) else []


def _newest_digest(directory, pattern):
    directory = Path(directory)
    if not _freetier_allowed(directory) or not directory.is_dir():
        return None
    candidates = []
    try:
        for path in directory.glob(pattern):
            if path.is_symlink() or not _freetier_allowed(path) or not path.is_file():
                continue
            stamp = _log_mtime(str(path))
            if stamp is not None:
                candidates.append((stamp, path))
    except OSError:
        pass
    return max(candidates, default=(None, None))[1]



def _read_digest_tail(path):
    """Tail of the digest file. Callers keep one summary line and drop the rest."""
    if not _freetier_allowed(path) or not path.is_file():
        return ""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - _FT_DIGEST_TAIL))
            data = handle.read(_FT_DIGEST_TAIL)
        if size > _FT_DIGEST_TAIL:
            data = data.partition(b"\n")[2]
        return data.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _one_line_for_sarge(text):
    if not isinstance(text, str) or not text:
        return None
    lines = text.splitlines()
    for index, raw in enumerate(lines):
        match = _ONE_LINE_HEADING.match(raw.strip())
        if not match:
            continue
        inline = match.group(1).strip()
        if inline:
            return inline
        for follow in lines[index + 1:]:
            follow = follow.strip()
            if not follow:
                continue
            if follow.startswith("#"):
                return None
            return follow
        return None
    return None


def _status_digest_summary(text):
    """key=value tail of a status=digest line. Prose around it is not kept."""
    if not isinstance(text, str) or not text:
        return None
    for raw in text.splitlines():
        match = _STATUS_DIGEST.search(raw.strip())
        if not match:
            continue
        tokens = []
        for token in match.group(1).split():
            if "=" not in token or token.lower().startswith("status="):
                continue
            tokens.append(token)
        if tokens:
            return " ".join(tokens)
    return None


def _digest_stamp(path):
    match = _DIGEST_STAMP.match(path.name)
    if not match:
        return ""
    year, month, day, hour, minute = match.groups()
    return "%s-%s-%s %s:%s" % (year, month, day, hour, minute)


def _same_digest(log, path):
    if not isinstance(log, str) or not log:
        return False
    try:
        other = Path(log).expanduser()
    except (TypeError, ValueError):
        return False
    if str(other) == str(path):
        return True
    try:
        return other.resolve() == path.resolve()
    except OSError:
        return False


def _summary_from_done(records, path):
    """status=digest summary already parsed from done.log. Does not open the log."""
    if not isinstance(records, list):
        return None, None
    found = None
    for record in records:
        if not isinstance(record, dict) or record.get("status") != "digest":
            continue
        if _same_digest(record.get("log"), path):
            found = record
    if found is None:
        return None, None
    extra = found.get("extra") if isinstance(found.get("extra"), dict) else {}
    parts = []
    seen = set()
    for key in _DIGEST_SUMMARY_KEYS:
        value = extra.get(key)
        if isinstance(key, str) and isinstance(value, str) and value:
            parts.append("%s=%s" % (key, value))
            seen.add(key)
    for key in sorted(extra):
        if key in seen or not isinstance(key, str):
            continue
        value = extra.get(key)
        if isinstance(value, str) and value and "=" not in key:
            parts.append("%s=%s" % (key, value))
    if not parts:
        return None, None
    stamp = found.get("ts") if isinstance(found.get("ts"), str) else None
    return " ".join(parts), stamp


def _digest_input(paths, cache, done_records):
    """Use the newest report or daemon digest state by modification time."""
    report = _newest_digest(paths["digests"], "*.md")
    legacy_report = _newest_digest(paths["legacy_digests"], "digest-*.md")
    candidates = [(stamp, path) for path in (report, legacy_report) if path is not None
                  if (stamp := _log_mtime(str(path))) is not None]
    report_mtime, path = max(candidates, default=(None, None))

    state_path = paths["digest_state"]
    state = _load_ft_json(state_path, cache)
    if state is not None:
        mtime = _log_mtime(str(state_path))
        if mtime is not None and (report_mtime is None or mtime > report_mtime):
            stamp = _epoch(state.get("at") or state.get("last"))
            line = state.get("line") or state.get("summary")
            return {"at": _usage_iso(stamp) or _iso(mtime),
                    "line": line.strip() if isinstance(line, str) and line.strip() else None}

    if path is None:
        return None
    text = _read_digest_tail(path)
    line = _one_line_for_sarge(text) or _status_digest_summary(text)
    at = _digest_stamp(path) or _iso(report_mtime)
    if line is None:
        line, stamp = _summary_from_done(done_records, path)
        at = stamp or at
    return {"at": at, "line": line.strip() if isinstance(line, str) and line.strip() else None}


def _freetier_daemon(path, cache):
    pid = queuestate.parse_lock_pid(_tail_text(path, cache)) if _freetier_allowed(path) and path.is_file() else None
    pid_alive = locks.pid_alive(pid) if pid is not None and pid <= 2**31 - 1 else None
    return {"alive": pid_alive, "pid_alive": pid_alive,
            "since": _file_stamp(path) if pid_alive is not None else None}


def _jobtools(home, now):
    tools = {}
    for name in ("wakegate", "pregate", "poll_precheck"):
        path = home / ".local" / "bin" / (name + ".py")
        present, age = None, None
        if _freetier_allowed(path):
            try:
                info = path.stat()
                present = stat.S_ISREG(info.st_mode)
                if present and info.st_mtime <= now:
                    age = int(now - info.st_mtime)
            except FileNotFoundError:
                present = False
            except OSError:
                pass
        tools[name] = {"present": present, "age_s": age}
    return tools


def _attach_freetier(board, config, paths, cache, now, done_records, daemon):
    """Add board['freetier']. A failure here leaves the key off and collect continues.

    Files that are missing become empty defaults so the key is still written.
    Secret, env, prompt, and ~/.openclaw paths are not opened.
    """
    try:
        import tools.workboard.freetier as freetier

        lanes = _load_ft_json(paths["lanes"], cache)
        queue = _load_ft_queue(paths["queue"], cache)
        cooldown = _load_ft_json(paths["cooldown"], cache)
        or_quota = _load_ft_json(paths["or_quota"], cache)
        lane_day = _load_ft_json(paths["lane_day"], cache)
        catalog = _load_ft_json(paths["catalog"], cache)
        payload = freetier.build_freetier(
            lanes if isinstance(lanes, dict) else {},
            queue if isinstance(queue, dict) else {},
            cooldown if isinstance(cooldown, dict) else {},
            or_quota if isinstance(or_quota, dict) else {},
            lane_day if isinstance(lane_day, dict) else None,
            _load_grades(paths["grades"], cache),
            catalog if isinstance(catalog, dict) else {},
            _digest_input(paths, cache, done_records),
            now=now,
            paid_slots=board["slots"]["paid_slots_used"],
            paid_max=board["slots"]["builders_max"],
            pause_flag=_freetier_allowed(paths["pause"]) and _file_stamp(paths["pause"]) is not None,
        )
        if isinstance(payload, dict):
            if queue is not None and isinstance(queue.get("jobs"), list):
                queue_lanes = freetier.running_lane_count(queue)
                board["slots"]["free_lanes_running"] = max(board["slots"]["free_lanes_running"], queue_lanes)
            import tools.workboard.freetier_testing as freetier_testing
            payload.update(freetier_testing.build_blocks(
                _load_ft_json(paths["test_queue"], cache),
                _load_ft_json(paths["probation"], cache),
                _load_ft_json(paths["timeouts"], cache),
                _load_ft_json(paths["resets"], cache),
                _load_ft_jsonl_tail(paths["cascade"]),
                queue,
                payload.get("lanes") or [],
                now=now,
            ))
            payload["daemon"] = daemon
            payload["jobtools"] = _jobtools(config.home, now)
            board["freetier"] = payload
    except Exception as exc:
        print("workboard-collect: freetier skipped (%s)" % type(exc).__name__, file=sys.stderr)


def _attach_pushdeploy(board, config, now):
    """Add board['pushdeploy']. A failure leaves the key off and collect continues."""
    try:
        import pushdeploy_state

        board["pushdeploy"] = pushdeploy_state.build_pushdeploy(
            config.home / ".local" / "state" / "pushdeploy" / "state.json",
            config.jobs_dir / "pushdeploy.log",
            config.home / ".config" / "pushdeploy" / "ENABLED",
            now=now,
        )
    except Exception as exc:
        print("workboard-collect: pushdeploy skipped (%s)" % type(exc).__name__, file=sys.stderr)


def _pipeline_json(path, cache):
    """Size-capped JSON read under its own cache namespace (queue.json is also read with the tail cap)."""
    if _blocked(path):
        return None

    def load(target):
        try:
            with target.open("rb") as handle:
                data = handle.read(pipeline.JSON_MAX_BYTES + 1)
            if len(data) > pipeline.JSON_MAX_BYTES:
                return None
            value = json.loads(data.decode("utf-8", errors="replace"))
            return value if isinstance(value, dict) else None
        except (OSError, ValueError):
            return None
    return cache.get(Path(path), load, namespace="pipeline-json")


def _attach_dispatch(board, config):
    """board.dispatch (TFS-13/14): read-only pipeline snapshot plus needs/landed/alerts lists; absent when queue.json is unreadable."""
    try:
        block = dispatch_snapshot.build_dispatch(config.jobs_dir)
    except Exception:
        block = None
    if block is not None:
        try:  # TFS-14: needs_sarge / landed / alerts; a failed read is "no reading", never zeros
            block.update(dispatch_history.build_history(config.jobs_dir))
        except Exception:
            block.update({k: {"read": False, "items": None} for k in ("needs_sarge", "landed", "alerts")})
        board["dispatch"] = block
    else:
        board.pop("dispatch", None)


def _attach_pipeline(board, config, cache, now):
    """Add the optional pipeline/triage blocks; a failure leaves them absent (WT-2)."""
    try:
        block = pipeline.build_pipeline(config.jobs_dir, lambda path: _pipeline_json(path, cache), now)
        if block is not None:
            board["pipeline"] = block
        triage = pipeline.build_triage(config.jobs_dir)
        if triage is not None:
            board["triage"] = triage
    except Exception:  # a bad optional block must not drop the whole board
        board.pop("pipeline", None)
        board.pop("triage", None)


def _omit_on_error(label, fn):
    """Run one TU hook. A missing module or a later error omits that key only."""
    try:
        return fn()
    except ImportError:
        print("workboard-collect: %s skipped (ImportError)" % label, file=sys.stderr)
    except Exception as exc:
        # Type name only. The exception text can echo a path or a secret.
        print("workboard-collect: %s skipped (%s)" % (label, type(exc).__name__), file=sys.stderr)
    return None


def _notice_epoch(value):
    """POSIX seconds from a number, Z/offset ISO, or naive PT wall. None if unreadable.

    Naive strings are America/Los_Angeles. A trailing " PT" label is stripped.
    Failure is None, never epoch 0. This does not read the clock.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return float(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(" PT"):
        text = text[:-3].strip()
    if not text:
        return None
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", text):
        try:
            number = float(text)
        except ValueError:
            return None
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    parsed = None
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                parsed = None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=PT)
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def _pt_windows(now):
    """(day_start, week_start) as PT midnights of ``now``. (None, None) if ``now`` is bad."""
    try:
        moment = datetime.fromtimestamp(float(now), PT)
        day = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        week = day - timedelta(days=day.weekday())
        return day.timestamp(), week.timestamp()
    except (OverflowError, OSError, ValueError, TypeError):
        return None, None


def _pt_stamp(now):
    """``YYYY-MM-DD HH:MM:SS PT`` for the passed epoch, or None when it cannot be shown."""
    try:
        return datetime.fromtimestamp(float(now), PT).strftime("%Y-%m-%d %H:%M:%S PT")
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def _shown(value):
    """Scrub a display string. A dropped non-empty string stays visible as redacted."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    cleaned = scrub.scrub_line(text)
    if cleaned is None:
        return "redacted"
    return cleaned


def _scrub_hold_value(value):
    """Scrub one hold field. A dropped string is omitted, not replaced."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    return scrub.scrub_line(text)


def _notify_dir(config):
    path = config.jobs_dir / "notify"
    if not _freetier_allowed(path):
        return None
    try:
        if path.is_symlink() or not path.is_dir():
            return None
    except OSError:
        return None
    return path


def _notify_files(directory, now):
    """Newest finish notes within the lookback. None when the directory cannot be listed."""
    try:
        entries = list(directory.iterdir())
    except OSError:
        return None
    found = []
    for entry in entries:
        name = entry.name
        if not name.endswith(".md") or ".stale-" in name:
            continue
        if not _freetier_allowed(entry):
            continue
        try:
            if entry.is_symlink() or not entry.is_file():
                continue
            stamp = entry.stat().st_mtime
        except OSError:
            continue
        # The When line decides the cost window. mtime only bounds the read,
        # including a file written after the injected clock (tests, skew).
        if now - stamp > _NOTIFY_LOOKBACK_S:
            continue
        found.append((stamp, entry))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return found[:_NOTIFY_MAX_FILES]


def _scrubbed_notice(path):
    """Notice text with each line scrubbed before parse. A dropped line is not $0."""
    try:
        with path.open("rb") as handle:
            data = handle.read(_NOTIFY_BYTES + 1)
    except OSError:
        return ""
    text = data[:_NOTIFY_BYTES].decode("utf-8", errors="replace")
    kept = []
    for line in text.splitlines():
        cleaned = scrub.scrub_line(line)
        if cleaned is None:
            continue
        kept.append(cleaned)
    return "\n".join(kept)


def _route_cost_map(rollup):
    """Map rescue/gate/claude onto the route-strip cost keys.

    Copy a figure only when that route reported a cost (costed_runs > 0).
    A wall-only bucket is not shown as $0.00. A reported 0.00 with costed
    runs is a real zero and is kept. The lumped free total is not assigned
    to one free provider.
    """
    routes = rollup.get("routes") if isinstance(rollup, dict) else None
    if not isinstance(routes, dict):
        return None
    mapped = {}
    for source, dest in _COST_TO_ROUTE:
        block = routes.get(source)
        if not isinstance(block, dict):
            continue
        today = block.get("today") if isinstance(block.get("today"), dict) else {}
        week = block.get("week") if isinstance(block.get("week"), dict) else {}
        costed = today.get("costed_runs")
        if isinstance(costed, bool) or not isinstance(costed, int) or costed <= 0:
            continue
        entry = {}
        for label, bucket in (("today", today), ("week", week)):
            amount = bucket.get("cost")
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                continue
            if amount != amount or amount in (float("inf"), float("-inf")):
                continue
            entry[label] = amount
        runs = today.get("runs")
        if type(runs) is int:
            entry["runs_today"] = runs
        if entry:
            mapped[dest] = entry
    return mapped or None


def _collect_cli_cost(config, now, grade_rows):
    import tools.workboard.cost_cli as cost_cli

    directory = _notify_dir(config)
    if directory is None:
        return None
    files = _notify_files(directory, now)
    if files is None:
        return None
    records = []
    for _stamp, path in files:
        text = _scrubbed_notice(path)
        if not text:
            continue
        record = cost_cli.parse_notify(path.stem, text)
        if isinstance(record, dict):
            records.append(record)
    day_start, week_start = _pt_windows(now)
    rolled = cost_cli.rollup(records, grade_rows, day_start, week_start, _notice_epoch)
    return rolled if isinstance(rolled, dict) else None


def _route_slots(running):
    """Measured live locks. A missing key was read and none were alive: used 0, no cap."""
    running = running if isinstance(running, dict) else {}

    def used(key):
        value = running.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return 0
        return value

    return {
        "grok": {"used": used("supergrok")},
        "cursor": {"used": used("cursor")},
        "claude": {"used": used("p1") + used("p2")},
    }


def _cursor_pool_input(config, cache):
    """Raw cursor-pool.json. The pool summary nulls a stale pct and would hide the age."""
    path = config.jobs_dir / "queue" / "cursor-pool.json"
    if not _freetier_allowed(path):
        return None
    raw = _read_json(path, cache)
    if not isinstance(raw, dict):
        return None
    pool = {}
    if "pct" in raw:
        pool["pct"] = raw.get("pct")
    if "cap_pct" in raw:
        pool["cap_pct"] = raw.get("cap_pct")
    if "as_of_epoch" in raw:
        pool["as_of_epoch"] = raw.get("as_of_epoch")
    elif "as_of" in raw:
        pool["as_of_epoch"] = raw.get("as_of")
    return pool or None


def _today_lane_day(lane_day, now):
    """Today's {lane: count} map. A dated file with no today bucket is {}, not a sum."""
    if not isinstance(lane_day, dict):
        return None
    dated = False
    for key, value in lane_day.items():
        if isinstance(key, str) and _DATE_KEY.fullmatch(key) and isinstance(value, dict):
            dated = True
            break
    if not dated:
        return lane_day
    try:
        today = datetime.fromtimestamp(float(now), PT).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError, TypeError):
        return {}
    bucket = lane_day.get(today)
    return bucket if isinstance(bucket, dict) else {}


def _cooldown_seconds(cooldown, now):
    """Remaining seconds from until-epochs. Expired and non-numeric stamps are skipped."""
    remaining = {}
    if not isinstance(cooldown, dict):
        return remaining
    for provider, stamp in cooldown.items():
        if not isinstance(provider, str) or not provider:
            continue
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
            continue
        if stamp != stamp or stamp in (float("inf"), float("-inf")):
            continue
        left = int(stamp - now)
        if left <= 0:
            continue
        remaining[provider] = left
    return remaining


def _or_quota_input(raw, path):
    if not isinstance(raw, dict):
        return None
    out = {}
    if "remaining" in raw:
        out["remaining"] = raw.get("remaining")
    if "limit" in raw:
        out["limit"] = raw.get("limit")
    if raw.get("at") is not None:
        out["at"] = raw.get("at")
    elif raw.get("read_at") is not None:
        out["at"] = raw.get("read_at")
    else:
        # File mtime is a real stamp. Do not fill a missing stamp with ``now``.
        stamp = _file_stamp(path)
        if stamp:
            out["at"] = stamp
    return out or None


def _claude_paused_text(config, cache):
    """Hold-file text, or None when the file is missing or empty (not paused).

    Unreadable non-empty text is passed through so the route stays unknown.
    """
    path = config.jobs_dir / ".cc-profile1-hold-until"
    if not _freetier_allowed(path):
        return None
    try:
        if not path.is_file():
            return None
    except OSError:
        return None
    text = _tail_text(path, cache).strip()
    if not text:
        return None
    return text


def _snapshot_input(config, cache):
    """Percent snapshot when one of the conventional files exists. Otherwise omit."""
    directory = config.jobs_dir / "queue"
    for name in _SNAPSHOT_NAMES:
        path = directory / name
        if not _freetier_allowed(path):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
        except OSError:
            continue
        raw = _read_json(path, cache)
        if not isinstance(raw, dict):
            continue
        if not any(key in raw for key in ("supergrok_pct", "cursor_pct", "as_of_epoch", "as_of")):
            continue
        snap = {}
        for key in ("supergrok_pct", "cursor_pct"):
            if key in raw:
                snap[key] = raw.get(key)
        if "as_of_epoch" in raw:
            snap["as_of_epoch"] = raw.get("as_of_epoch")
        elif "as_of" in raw:
            snap["as_of_epoch"] = raw.get("as_of")
        return snap
    return None


def _collect_routes(config, paths, cache, now, slots, claw_jobs, cli_cost):
    import tools.workboard.routes as routes_mod

    inp = {"slots": _route_slots(_running_accounts(slots, claw_jobs))}
    pool = _cursor_pool_input(config, cache)
    if pool is not None:
        inp["cursor_pool"] = pool
    lanes_doc = _load_ft_json(paths["lanes"], cache) if _freetier_allowed(paths["lanes"]) else None
    if isinstance(lanes_doc, dict):
        lanes = lanes_doc.get("lanes")
        providers = lanes_doc.get("providers")
        if isinstance(lanes, list):
            inp["lanes"] = lanes
        if isinstance(providers, dict):
            inp["providers"] = providers
    if _freetier_allowed(paths["lane_day"]):
        day_doc = _load_ft_json(paths["lane_day"], cache)
        if isinstance(day_doc, dict):
            bucket = _today_lane_day(day_doc, now)
            if bucket is not None:
                inp["lane_day"] = bucket
    if _freetier_allowed(paths["cooldown"]):
        cooldown = _load_ft_json(paths["cooldown"], cache)
        if isinstance(cooldown, dict):
            inp["cooldowns"] = _cooldown_seconds(cooldown, now)
    quota_path = paths["or_quota"]
    if _freetier_allowed(quota_path):
        quota = _or_quota_input(_load_ft_json(quota_path, cache), quota_path)
        if quota is not None:
            inp["or_quota"] = quota
    paused = _claude_paused_text(config, cache)
    if paused is not None:
        inp["claude_paused_until"] = paused
    snapshot = _snapshot_input(config, cache)
    if snapshot is not None:
        inp["snapshot"] = snapshot
    if cli_cost:
        inp["cli_cost"] = cli_cost
    built = routes_mod.build_routes(inp, now)
    return built if isinstance(built, list) else None


def _collect_grades(paths, cache, now):
    import tools.workboard.grades as grades_mod

    path = paths["lanes"]
    if not _freetier_allowed(path):
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
    except OSError:
        return None
    doc = _load_ft_json(path, cache)
    if not isinstance(doc, dict) or not isinstance(doc.get("lanes"), list):
        return None
    probation = _load_ft_json(paths["probation"], cache)
    if not isinstance(probation, dict):
        probation = {}
    built = grades_mod.build_grades(_load_grades(paths["grades"], cache), doc["lanes"], probation, now)
    return built if isinstance(built, list) else None


def _reduce_job(row, launcher):
    """Hold/reason fields only. A scrubbed-away id drops the job."""
    if not isinstance(row, dict):
        return None
    raw_state = row.get("state")
    if not isinstance(raw_state, str) or not raw_state.strip():
        raw_state = row.get("status") if isinstance(row.get("status"), str) else ""
    if launcher and str(raw_state).lower() in ("launched", "started"):
        raw_state = "STARTED"
    kept = {}
    job_id = _job_name(row)
    if isinstance(job_id, str):
        cleaned_id = scrub.scrub_line(job_id.strip())
        if cleaned_id:
            kept["id"] = cleaned_id
    cleaned_state = _scrub_hold_value(raw_state)
    if cleaned_state:
        kept["state"] = cleaned_state
    for key in ("title", "branch", "repo", "gate_verdict", "gate_by", "area", "updated", "reason"):
        if key not in row:
            continue
        cleaned = _scrub_hold_value(row.get(key))
        if cleaned:
            kept[key] = cleaned
    if "id" not in kept:
        return None
    return kept


def _load_reduced_jobs(path, cache, namespace, max_bytes, launcher):
    """Capped job rows for holds and reasons. None when the file was not read."""
    path = Path(path)
    if not _freetier_allowed(path):
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
    except OSError:
        return None

    def load(target):
        try:
            if target.stat().st_size > max_bytes or not _freetier_allowed(target):
                return None
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        if isinstance(data, dict):
            rows = data.get("jobs", data.get("rows", []))
        elif isinstance(data, list):
            rows = data
        else:
            return None
        if not isinstance(rows, list):
            return None
        kept = []
        for row in rows:
            reduced = _reduce_job(row, launcher)
            if reduced:
                kept.append(reduced)
            if len(kept) >= _HOLD_CAP:
                break
        return kept

    value = cache.get(path, load, namespace=namespace)
    return value if isinstance(value, list) else None


def _hold_totals(raw):
    totals = raw.get("totals") if isinstance(raw, dict) else None
    if not isinstance(totals, dict):
        return None
    out = {}
    for key, value in totals.items():
        if not isinstance(key, str):
            continue
        cleaned = scrub.scrub_line(key)
        if not cleaned or cleaned != key:
            continue
        if isinstance(value, bool) or type(value) is not int or value < 0:
            continue
        out[cleaned] = value
    return out or None


def _scrub_manifest(raw):
    if not isinstance(raw, dict):
        return None
    batches = []
    for batch in raw.get("batches") or []:
        if not isinstance(batch, dict):
            continue
        bid = batch.get("id")
        if not isinstance(bid, str) or not bid.strip():
            continue
        cleaned_id = scrub.scrub_line(bid.strip())
        if not cleaned_id:
            continue
        jobs = []
        for row in batch.get("jobs") or []:
            reduced = _reduce_job(row, launcher=False)
            if not reduced:
                continue
            job = {key: reduced[key] for key in _HOLD_FIELDS if key in reduced}
            if job.get("id"):
                jobs.append(job)
        entry = {"id": cleaned_id, "jobs": jobs}
        if isinstance(batch.get("ready"), bool):
            entry["ready"] = batch["ready"]
        batches.append(entry)
    out = {"batches": batches}
    if isinstance(raw.get("updated"), str):
        updated = scrub.scrub_line(raw["updated"])
        if updated:
            out["updated"] = updated
    totals = _hold_totals(raw)
    if totals:
        out["totals"] = totals
    return out


def _load_hold_manifest(config, cache):
    roots = (config.jobs_dir, config.ops_root / "state", config.jobs_dir / "queue")
    for root in roots:
        for name in _HOLD_MANIFEST_NAMES:
            path = root / name
            if not _freetier_allowed(path):
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError:
                continue
            raw = _read_json(path, cache, max_bytes=_FT_MAX_BYTES)
            if isinstance(raw, dict):
                return _scrub_manifest(raw)
    return None


def _hold_job(row):
    if not isinstance(row, dict) or row.get("state") != "hold_ready":
        return None
    job = {key: row[key] for key in _HOLD_FIELDS if isinstance(row.get(key), str) and row.get(key)}
    if not job.get("id"):
        return None
    return job


def _dedupe_jobs(jobs):
    seen = set()
    out = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        job_id = job.get("id")
        if not job_id or job_id in seen:
            continue
        seen.add(job_id)
        out.append(job)
    return out


def _collect_holds(config, paths, cache, now):
    import tools.workboard.holds as holds_mod

    jobs = []
    read_any = False
    sources = (
        (paths["queue"], "hold-ftq", _FT_QUEUE_MAX_BYTES, False),
        (config.jobs_dir / "queue" / "queue.json", "hold-launcher", _FT_QUEUE_MAX_BYTES, True),
    )
    for path, namespace, max_bytes, launcher in sources:
        rows = _load_reduced_jobs(path, cache, namespace, max_bytes, launcher)
        if rows is None:
            continue
        read_any = True
        for row in rows:
            job = _hold_job(row)
            if job:
                jobs.append(job)
    manifest = _load_hold_manifest(config, cache)
    if manifest is not None:
        read_any = True
    if not read_any:
        return None
    totals = manifest.get("totals") if isinstance(manifest, dict) else None
    grouped = holds_mod.group_holds(_dedupe_jobs(jobs), manifest, _pt_stamp(now), totals)
    if not isinstance(grouped, dict):
        return None
    if not grouped.get("batches") and not grouped.get("ungrouped"):
        return None
    return grouped


def _item_epoch(item):
    for key in ("started_at", "ended_at"):
        stamp = _notice_epoch(item.get(key))
        if stamp is not None:
            return stamp
    attempts = item.get("attempts")
    if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict):
        for key in ("ended_at", "started_at"):
            stamp = _notice_epoch(attempts[-1].get(key))
            if stamp is not None:
                return stamp
    return None


def _reason_review_path(directory, item_id, now):
    """Newest review path for this id. The file is not opened."""
    if not isinstance(item_id, str) or not re.fullmatch(r"[A-Za-z0-9._:+-]+", item_id):
        return None
    prefix = "rev-" + item_id
    try:
        paths = list(directory.glob(prefix + "*"))
    except OSError:
        return None
    candidates = []
    for path in paths:
        suffix = path.name[len(prefix):]
        if not suffix.startswith((".", "-", "_")) or not suffix.endswith((".md", "findings.json")):
            continue
        try:
            if path.is_symlink() or not _freetier_allowed(path) or not path.is_file():
                continue
            stamp = path.stat().st_mtime
        except OSError:
            continue
        if stamp <= now:
            candidates.append((stamp, path.suffix == ".md", str(path)))
    if not candidates:
        return None
    _stamp, _md, chosen = max(candidates)
    if scrub.scrub_line(chosen) is None:
        return None
    return chosen


def _reason_from_item(config, item, now):
    if not isinstance(item, dict):
        return None
    stage = item.get("stage") if isinstance(item.get("stage"), str) else ""
    problem = item.get("problem")
    if stage not in _PROBLEM_STAGES and problem is None:
        return None
    job = item.get("id")
    if not isinstance(job, str) or not job.strip() or scrub.scrub_line(job) is None:
        return None
    row = {}
    if isinstance(item.get("reason"), str) and item.get("reason").strip():
        row["reason"] = _shown(item["reason"]) or "redacted"
    if stage:
        row["status"] = _shown(stage) or "redacted"
    if isinstance(problem, str) and problem.strip():
        row["outcome"] = _shown(problem) or "redacted"
    verdict = item.get("verdict")
    if isinstance(verdict, str) and verdict.strip() and verdict != "pending":
        row["gate_verdict"] = _shown(verdict) or "redacted"
    entry = {"job": job, "row": row}
    stamp = _item_epoch(item)
    if stamp is not None:
        entry["ts_epoch"] = stamp
    review = _reason_review_path(config.jobs_dir / "reviews", job, now)
    if review:
        entry["review_path"] = review
    return entry


def _reason_from_grade(row):
    if not isinstance(row, dict):
        return None
    outcome = row.get("outcome") if isinstance(row.get("outcome"), str) else ""
    if outcome.strip().lower() in _GRADE_OK:
        return None
    shown = {}
    for key in ("outcome", "reason", "status", "note", "gate_verdict", "step"):
        if not isinstance(row.get(key), str):
            continue
        text = _shown(row.get(key))
        if text:
            shown[key] = text
    if not shown and outcome.strip():
        shown["outcome"] = "redacted"
    if not shown:
        return None
    job = row.get("job") or row.get("lane") or row.get("id")
    if not isinstance(job, str) or scrub.scrub_line(job) is None:
        return None
    entry = {"job": job.strip(), "row": shown}
    stamp = _notice_epoch(row.get("ts"))
    if stamp is not None:
        entry["ts_epoch"] = stamp
    return entry


def _reason_from_ft(row):
    if not isinstance(row, dict):
        return None
    state = row.get("state") if isinstance(row.get("state"), str) else ""
    if state.strip().lower() not in _FT_REASON_STATES:
        return None
    if not isinstance(row.get("reason"), str) or not row.get("reason").strip():
        return None
    job = row.get("id")
    if not isinstance(job, str) or scrub.scrub_line(job) is None:
        return None
    entry = {
        "job": job,
        "row": {
            "status": _shown(state) or "redacted",
            "reason": _shown(row.get("reason")) or "redacted",
        },
    }
    stamp = _notice_epoch(row.get("updated"))
    if stamp is not None:
        entry["ts_epoch"] = stamp
    return entry


def _collect_reasons(config, paths, cache, now, items, grade_rows):
    import tools.workboard.reasons as reasons_mod

    packed = []
    for item in items or []:
        entry = _reason_from_item(config, item, now)
        if entry:
            packed.append(entry)
        if len(packed) >= _REASON_CAP:
            break
    if len(packed) < _REASON_CAP:
        for row in grade_rows or []:
            entry = _reason_from_grade(row)
            if entry:
                packed.append(entry)
            if len(packed) >= _REASON_CAP:
                break
    if len(packed) < _REASON_CAP:
        rows = _load_reduced_jobs(paths["queue"], cache, "reason-ftq", _FT_QUEUE_MAX_BYTES, False)
        for row in rows or []:
            entry = _reason_from_ft(row)
            if entry:
                packed.append(entry)
            if len(packed) >= _REASON_CAP:
                break
    grouped = reasons_mod.group(packed, now)
    return grouped if isinstance(grouped, list) else None


def _attach_tu_hooks(board, config, paths, cache, now, slots, claw_jobs, items):
    """Add route, grade, hold, reason, and CLI-cost blocks.

    Each module is imported inside its own hook. A missing module or a later
    error omits that key and collect still returns schema 1. Blocks are
    attached after sanitize_workboard, which drops unknown keys.
    """
    grade_rows = _load_grades(paths["grades"], cache)
    cost = _omit_on_error("cli_cost", lambda: _collect_cli_cost(config, now, grade_rows))
    if isinstance(cost, dict):
        board["cli_cost"] = cost
    mapped = _route_cost_map(cost) if isinstance(cost, dict) else None
    routes = _omit_on_error("routes", lambda: _collect_routes(
        config, paths, cache, now, slots, claw_jobs, mapped))
    if isinstance(routes, list):
        board["routes"] = routes
    grades = _omit_on_error("grades", lambda: _collect_grades(paths, cache, now))
    if isinstance(grades, list):
        board["grades"] = grades
    holds = _omit_on_error("holds", lambda: _collect_holds(config, paths, cache, now))
    if isinstance(holds, dict) and (holds.get("batches") or holds.get("ungrouped")):
        board["held_batches"] = holds
    groups = _omit_on_error("reasons", lambda: _collect_reasons(
        config, paths, cache, now, items, grade_rows))
    if isinstance(groups, list) and groups:
        board["reason_groups"] = groups


def _attach_free_health(board, config, cache):
    """Add board['free_health'] from quota-health.json. Absent or non-object leaves the key off."""
    def build():
        import tools.workboard.free_health as free_health
        path = config.home / "claw" / "freetier" / "reports" / "quota-health.json"
        data = _load_ft_json(path, cache)
        return free_health.build_free_health(data) if data is not None else None
    block = _omit_on_error("free_health", build)
    if isinstance(block, dict):
        board["free_health"] = block
        _attach_free_reports(block, config, cache)


def _report_names(reports):
    """File names in the free-tier reports dir. Missing or blocked dir is an empty list."""
    if not _freetier_allowed(reports) or not reports.is_dir():
        return []
    try:
        return [p.name for p in reports.iterdir()]
    except OSError:
        return []


def _attach_free_reports(block, config, cache):
    """TFS-4: builder_order, bench and catalog inside free_health. Read only.

    A missing bench or catalog file is None (UI: "no reading"), never a zeroed report.
    """
    def build():
        import tools.workboard.free_reports as free_reports
        ft = config.home / "claw" / "freetier"
        reports = ft / "reports"
        names = _report_names(reports)
        out = {"builder_order": free_reports.build_builder_order(_load_ft_json(ft / "lanes.json", cache))}
        for key, pattern, builder in (("bench", free_reports.BENCH_NAME, free_reports.build_bench),
                                      ("catalog", free_reports.CATALOG_NAME, free_reports.build_catalog)):
            name = free_reports.newest_report(names, pattern)
            out[key] = builder(_load_ft_json(reports / name, cache), name) if name else None
        return out
    extra = _omit_on_error("free_reports", build)
    if isinstance(extra, dict):
        block.update(extra)


def _file_sha256(path):
    """SHA-256 hex digest of a file, or None when it cannot be read."""
    if not path:
        return None
    try:
        target = Path(path)
        if not target.is_file():
            return None
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _repo_collect_path(env=None):
    """Locate the repo tools/workboard/collect.py that helper modules come from."""
    env = os.environ if env is None else env
    py_path = env.get("PYTHONPATH") or ""
    for entry in py_path.split(os.pathsep):
        if not entry:
            continue
        base = Path(entry)
        for candidate in (base / "collect.py", base / "tools" / "workboard" / "collect.py"):
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    mod_file = getattr(dispatch_snapshot, "__file__", None)
    if mod_file:
        return Path(mod_file).resolve().parent / "collect.py"
    return None


def _collector_info(running_path=None, repo_path=None, env=None):
    """Collector version, file hashes, and staleness against the repo copy.

    stale is True when running and repo hashes differ, False when identical,
    and None ("no reading") when either file cannot be read.
    """
    run_file = Path(__file__) if running_path is None else running_path
    repo_file = _repo_collect_path(env) if repo_path is None else repo_path
    running_sha = _file_sha256(run_file)
    repo_sha = _file_sha256(repo_file)
    if running_sha is None or repo_sha is None:
        stale = None
    else:
        stale = running_sha != repo_sha
    return {
        "version": VERSION,
        "running_sha256": running_sha,
        "repo_sha256": repo_sha,
        "stale": stale,
    }


def collect_board(config=None, now=None):
    config = config or Config.from_env()
    now = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    cache = FileCache(config.cache)
    done_records = cache.get(config.done_log, lambda path: donelog.read_tail(str(path), max_lines=1000, max_bytes=TAIL_BYTES)) or []
    latest_done = donelog.latest_by_job(done_records)
    slots = locks.read_slots(str(config.jobs_dir), alive=locks.pid_alive)
    try:
        claw_jobs = locks.running_claw_jobs()
    except OSError:
        # A restricted /proc must not discard lock, queue, and done evidence.
        claw_jobs = []
    facts = {}
    for row in latest_done.values():
        facts.setdefault(row["job"], {})["done"] = row
    for slot in slots:
        if slot.get("job"):
            facts.setdefault(slot["job"], {})["slot"] = slot
            if slot.get("alive"):
                facts[slot["job"]]["running"] = True
    for name in claw_jobs:
        facts.setdefault(name, {}).update(running=True, claw_running=True)
    queues = []
    stopped_at = _file_stamp(config.jobs_dir / ".fu-queue.stop")
    queue_pid = queuestate.parse_lock_pid(_tail_text(config.jobs_dir / ".fu-queue.lock", cache))
    queue_state = queuestate.queue_state(queue_pid, locks.pid_alive, stopped_at is not None)
    for _, rows, waiting, summary in _manifests(config, cache, queue_state):
        queues.append(summary)
        for position, row in enumerate(waiting, 1):
            name = _job_name(row)
            if not name:
                continue
            entry = facts.setdefault(name, {})
            entry.update(queue_row=row, queue_state=str(row.get("state") or "queued").lower(), queue_position=position)
        for row in rows:
            started_name = _job_name(row)
            if str(row.get("state", "")).upper() != "STARTED" or not started_name:
                continue
            entry = facts.setdefault(started_name, {})
            entry["queue_row"] = row
            slot = entry.get("slot") or {}
            done_row = entry.get("done") or {}
            # Running only while a slot pid or this job's requeue loop is alive.
            # A missing cc/cursor status, a terminal status, and a done line that
            # fell out of the tail are finished.
            requeue_alive = _requeue_loop_alive(config, started_name)
            if requeue_alive:
                entry["requeue_loop_alive"] = True
                entry["running"] = True
                continue
            if slot.get("alive"):
                entry["running"] = True
                continue
            # Missing, terminal, or scrolled-away status: leave running unset.
            if not done_row or _terminal_status(done_row.get("status")):
                continue
    records, cost_records = _run_records(config, cache, set(facts), now)
    for record in records:
        name = _job_name(record)
        if name:
            facts.setdefault(name, {}).setdefault("records", []).append(record)
    usage_path = config.jobs_dir / "usage.csv"
    usage_rows = (cache.get(usage_path, _csv_costs, namespace="item-usage-v2") or []) if not _blocked(usage_path) else []
    ledger_summary = _ledger(now, cost_records, usage_rows)
    claude_usage = {}
    for row in sorted(usage_rows, key=lambda entry: _ledger_stamp(entry) or 0):
        stamp = _ledger_stamp(row)
        if stamp is not None and stamp <= now:
            claude_usage[cost_rollup.item_id(row["item"])] = row
    history = _eta_history(config, cache, now)
    acks = _read_acks(config)
    grouped = {}
    for name, fact in facts.items():
        item_id = cost_rollup.item_id(name)
        if not re.fullmatch(r"ccjob-p[12]-overage(?:-.*)?", item_id):
            grouped.setdefault(item_id, []).append((name, fact))
    items = []
    stage_counts = {}
    for group in grouped.values():
        name, fact = max(group, key=lambda pair: (bool(pair[1].get("running")), bool(pair[1].get("queue_state")),
                                                  _done_epoch(pair[1].get("done")) or 0))
        group_records = [rec for _, entry in group for rec in entry.get("records", [])]
        fact["claude_usage"] = claude_usage.get(cost_rollup.item_id(name))
        item = _make_item(name, fact, group_records, config, cache, now, history)
        if item["_active"] or item["problem"] or item["_ended"] is None or item["_ended"] >= now - DAY_S:
            item.pop("_ended", None)
            item.pop("_active", None)
            ack = acks.get(item["id"])
            if _is_problem_item(item) and _ack_covers(item, ack):
                continue
            items.append(item)
            counts = stage_counts.setdefault(item["stage"], {"real": 0, "housekeeping": 0})
            counts["housekeeping" if item.get("housekeeping") else "real"] += 1
    items.sort(key=lambda item: item["id"])
    claude = _usage(config, cache, now)
    pools = _pool_summaries(config, cache, now)
    providers = _provider_summaries(config, cache, now, records, done_records, claude, pools)
    ft_paths = _freetier_paths(config)
    daemon = _freetier_daemon(ft_paths["daemon"], cache)
    needs = _needs_sarge(config, cache, claude, pools, slots, daemon)
    board = {"schema": 1, "generated_at": _iso(now), "collector": VERSION,
             "claude": claude,
             "slots": locks.slot_summary(slots, claw_jobs, config.max_slots),
             "queues": queues, "pools": pools, "items": items, "providers": providers,
             "needs_sarge": needs, "ledger": ledger_summary}
    _attach_freetier(board, config, ft_paths, cache, now, done_records, daemon)
    _attach_pipeline(board, config, cache, now)
    _attach_pushdeploy(board, config, now)
    cache.save()
    cleaned = sanitize_workboard(board)
    # These fields are computed locally and contain only booleans and counts.
    cleaned["stage_counts"] = stage_counts
    for item in cleaned["items"]:
        if item["id"].startswith(_HOUSEKEEPING_PREFIXES):
            item["housekeeping"] = True
    # WP-D5 adds the sidecar sanitizer; until then sanitize_workboard drops
    # unknown keys (WT-1), so the block is attached after it. It carries only
    # fixed labels, numbers and ISO times (no free text).
    try:
        cleaned["accounts"] = accounts.build_accounts(
            now, claude=claude, providers=providers, pools=pools, items=cleaned.get("items", items),
            running=_running_accounts(slots, claw_jobs),
            approvals_dir=config.jobs_dir / "approvals")
    except Exception as exc:
        print("workboard-collect: accounts skipped (%s)" % type(exc).__name__, file=sys.stderr)
    # Same constraint as accounts: sanitize_workboard drops unknown keys, so
    # these blocks are attached after it. The sidecar allowlist keeps them on GET.
    _attach_tu_hooks(cleaned, config, ft_paths, cache, now, slots, claw_jobs, items)
    _attach_free_health(cleaned, config, cache)
    _attach_dispatch(cleaned, config)
    cleaned["collector"] = _collector_info()
    return cleaned


def write_board(board, path):
    """Atomically replace *path* with a mode-0640 schema-v1 JSON document."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(board, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".workboard-", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, 0o640)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o640)
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="workboard-collect", description=__doc__)
    parser.add_argument("--once", action="store_true", help="perform one collection and exit")
    parser.add_argument("--stdout", action="store_true", help="print JSON without writing the ops directory")
    args = parser.parse_args(argv)
    try:
        config = Config.from_env()
        board = collect_board(config)
        if args.stdout:
            print(json.dumps(board, indent=2, ensure_ascii=False, allow_nan=False))
        else:
            write_board(board, config.output)
    except (OSError, ValueError, TypeError) as exc:
        print("workboard-collect: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
