#!/usr/bin/env python3
"""Assemble the Work Board from existing collector helpers.

One invocation performs one collection.  ``--stdout`` is a read-only debug
mode: it neither creates nor requires the ops output directory.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for entry in (str(HERE), str(ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import cost_rollup
import donelog
import eta
import ledger
import locks
import nowdoing
import percent
import progress
import provider_health
import queuestate
import readat
import scrub
import stage
from sidecar.workboard import sanitize_workboard

VERSION = "1.0.0"
DAY_S = 86400
TAIL_BYTES = 256 * 1024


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

    def get(self, path, loader):
        path = Path(path)
        key = str(path.absolute())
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
        except OSError:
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


def _read_json(path, cache, tail=False):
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
                    data = handle.read(TAIL_BYTES + 1)
                    if len(data) > TAIL_BYTES:
                        return None
            value = json.loads(data.decode("utf-8", errors="replace"))
            return value if isinstance(value, (dict, list)) else None
        except (OSError, ValueError, UnicodeError):
            return None
    return cache.get(path, load)


def _tail_text(path, cache):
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


def _manifests(config, cache):
    paths = sorted(config.jobs_dir.glob("queue/*.state.json"))
    paths += [config.jobs_dir / "queue.json", config.ops_root / "queue.json"]
    for path in paths:
        if not path.is_file():
            continue
        data = _read_json(path, cache)
        rows = data.get("rows", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            continue
        rows = [row for row in rows if isinstance(row, dict)]
        queue_id = str(data.get("id") or path.name.removesuffix(".state.json").removesuffix(".json")) if isinstance(data, dict) else path.stem
        started = {_job_name(row) for row in rows if str(row.get("state", "")).upper() == "STARTED"}
        waiting = [row for row in queuestate.waiting_rows(rows, started)
                   if str(row.get("state", "queued")).lower() in ("queued", "held", "")]
        lock_path = config.jobs_dir / ".fu-queue.lock"
        stop_path = config.jobs_dir / ".fu-queue.stop"
        try:
            lock_text = lock_path.read_text(encoding="utf-8")[:100]
        except OSError:
            lock_text = None
        state = queuestate.queue_state(queuestate.parse_lock_pid(lock_text), locks.pid_alive, stop_path.exists())
        current = next((_job_name(row) for row in rows if str(row.get("state", "")).upper() == "STARTED"), None)
        yield data if isinstance(data, dict) else {}, rows, waiting, {
            "id": queue_id,
            "paused": state["state"] == "paused",
            "current": current,
            "remaining": len(waiting),
            "runner_alive": state["state"] == "running",
        }


def _run_records(config, cache, names, now):
    directory = config.jobs_dir / "runs"
    try:
        candidates = []
        for path in directory.glob("*.json"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if now - mtime <= DAY_S or any(name in path.name for name in names):
                candidates.append((mtime, path))
    except OSError:
        return []
    records = []
    for _, path in sorted(candidates, reverse=True)[:1000]:
        record = _read_json(path, cache)
        if isinstance(record, dict):
            records.append(record)
    return records


def _log_candidates(record, builder, worktree, cache):
    path = record.get("log")
    if not isinstance(path, str) or not path:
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
    return scrub.scrub_line(value, cap=300) if isinstance(value, str) else None


def _make_item(name, facts, records, config, cache, now, ledger_costs):
    done = facts.get("done") or {}
    slot = facts.get("slot") or {}
    queue_row = facts.get("queue_row") or {}
    ordered = sorted(records, key=lambda row: _epoch(row.get("started_at")) or 0)
    record = ordered[-1] if ordered else {}
    builder = record.get("builder") or queue_row.get("builder") or slot.get("builder") or done.get("tool") or "openclaw"
    running = bool(facts.get("running"))
    queued = facts.get("queue_state") in ("queued", "held")
    worktree = record.get("worktree") or slot.get("worktree")
    parsed_progress = _progress_for(record, name, cache)
    rows = parsed_progress.get("rows") if isinstance(parsed_progress, dict) else []
    rows = rows if isinstance(rows, list) else []
    done_status = done.get("status")
    build_ok = (record.get("kind") == "build" and record.get("status") == "ok") or (not record and done_status == "ok")
    stage_facts = {
        "done_status": done_status,
        "claw_status": record.get("status") if record.get("ended_at") else None,
        "build_ok": build_ok,
        "commits_not_on_main": record.get("commits_on_branch"),
        "running": running,
        "builder": builder,
        "holds_build_slot": running,
        "lock_pid_dead": bool(slot.get("orphaned")),
        "queue_state": facts.get("queue_state"),
        "log_idle_s": None,
        "turns": record.get("turns"),
    }
    for key in ("newest_review_verdict", "build_started_after_review", "gate_running",
                "review_without_verdict", "merge_test_running", "merge_test_rc",
                "merge_test_new_failures", "stage_marker", "deployed_version", "live_version"):
        if key in record:
            stage_facts[key] = record[key]
    branch = record.get("branch") or queue_row.get("branch") or parsed_progress.get("branch")
    if branch:
        stage_facts["merged_marker"] = (config.jobs_dir / "merged" / (cost_rollup.item_id(name) + ".merged")).exists()
    log_path = record.get("log") or done.get("log")
    try:
        log_mtime = Path(log_path).stat().st_mtime if log_path else None
    except OSError:
        log_mtime = None
    if running and log_mtime is not None:
        stage_facts["log_idle_s"] = max(0, now - log_mtime)
    stage_info = stage.stage_for(stage_facts)

    pct_rows = [{"done": row.get("state") in ("done", "verified") or row.get("done") is True,
                 "text": str(row.get("label", row.get("text", ""))) + " " + str(row.get("commit", ""))}
                for row in rows if isinstance(row, dict)]
    recent = any((_epoch(rec.get("ended_at")) or now) >= now - DAY_S for rec in ordered)
    can_git = (running or recent) and isinstance(worktree, str) and Path(worktree).is_dir() and any(row["done"] for row in pct_rows)
    ancestor = progress.git_is_ancestor(worktree, branch or "HEAD") if can_git else lambda _commit: False
    pct = percent.percent_for(stage_info["stage"], rows=pct_rows, is_ancestor=ancestor,
                              turns=record.get("turns"), max_turns=parsed_progress.get("cap"))
    checklist_label = next((row.get("label") for row in rows if isinstance(row, dict)
                            and row.get("state") not in ("done", "verified")), None)
    now_label = nowdoing.now_doing(_log_candidates(record, builder, worktree, cache), checklist_label) if running else None
    started = _epoch(record.get("started_at")) or _epoch(parsed_progress.get("started")) or _done_epoch(done)
    ended = _epoch(record.get("ended_at")) or (_done_epoch(done) if not running and not queued else None)
    position = facts.get("queue_position")
    eta_text = eta.eta_text({"state": stage_info["stage"], "builder": builder,
                             "stalled": stage_info["stage"] == "stalled", "backoff": stage_info.get("detail") == "waiting (rate limit)",
                             "jobs_ahead": max(0, (position or 1) - 1), "verified_times": [],
                             "remaining_rows": sum(not row["done"] for row in pct_rows),
                             "attempt_started_at": started}, [], now)
    attempts = []
    for rec in ordered:
        reason = rec.get("reason") if isinstance(rec.get("reason"), dict) else {}
        attempts.append({"kind": rec.get("kind"), "n": rec.get("attempt"), "status": rec.get("status"),
                         "reason": reason.get("detail"), "run_id": rec.get("run_id"),
                         "started_at": rec.get("started_at"), "ended_at": rec.get("ended_at")})
    if not attempts and done:
        attempts.append({"kind": "build", "n": done.get("attempts"), "status": done_status,
                         "reason": done.get("reason"), "started_at": _iso(started), "ended_at": _iso(ended)})
    checklist = [{"label": _scrub_text(row.get("label")), "state": row.get("state"),
                  "commit": row.get("commit")} for row in rows if isinstance(row, dict)]
    cost = ledger_costs.get(cost_rollup.item_id(name), {})
    usage = None
    if cost:
        usage = "%d builds, $%.2f" % (cost.get("builds", 0), cost.get("cost_usd", 0.0))
    return {
        "id": cost_rollup.item_id(name), "builder": builder,
        "builder_label": donelog.BUILDER_LABELS.get(builder, builder), "model": record.get("model"),
        "provider": record.get("provider"), "branch": branch, "stage": stage_info["stage"],
        "problem": stage_info.get("problem"), "reason": _scrub_text(done.get("reason") or stage_info.get("detail") or eta_text),
        "percent": pct.get("percent"), "percent_kind": pct.get("kind"),
        "claimed_unverified": pct.get("claimed_unverified", 0), "now": now_label,
        "started_at": _iso(started), "elapsed_s": max(0, int((ended or now) - started)) if started is not None else None,
        "last_activity_s": max(0, int(now - log_mtime)) if log_mtime is not None else None,
        "queue": "#%d" % position if position else None, "verdict": record.get("verdict"),
        "title": _scrub_text(record.get("title") or queue_row.get("title")),
        "why": _scrub_text(record.get("why") or queue_row.get("why")),
        "run_id": record.get("run_id"), "usage": usage, "attempts": attempts, "checklist": checklist,
        "_ended": ended, "_active": running or queued,
    }


def _usage(config, cache, now):
    for path in (config.jobs_dir / "claude-usage.json", config.jobs_dir / "usage.json",
                 config.ops_root / "state" / "claude-usage.json"):
        if not path.is_file():
            continue
        raw = _read_json(path, cache)
        if not isinstance(raw, dict):
            continue
        stamp = readat.stamp(True, raw.get("read_at"), raw.get("source") or "ccusage")
        return {"five_hour": raw.get("five_hour"), "seven_day": raw.get("seven_day"),
                "resets": raw.get("resets") if isinstance(raw.get("resets"), dict) else {},
                "age_s": max(0, int(now - stamp["read_at"])) if stamp["read_at"] is not None else None,
                "read_at": _iso(stamp["read_at"]), "source": stamp["source"]}
    return {}


def _ledger(config, cache, now):
    rows = []
    for line in _tail_text(config.jobs_dir / "ledger.jsonl", cache).splitlines()[-2000:]:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    totals = ledger.totals(rows)
    today = datetime.fromtimestamp(now, timezone.utc).date()
    week_start = today.toordinal() - today.weekday()
    today_usd = week_usd = saved = 0.0
    for row in rows:
        ended = _epoch(row.get("ended") or row.get("started"))
        cost = row.get("cost_usd")
        if ended is None or not isinstance(cost, (int, float)) or isinstance(cost, bool):
            continue
        date = datetime.fromtimestamp(ended, timezone.utc).date()
        if date == today:
            today_usd += cost
        if date.toordinal() >= week_start:
            week_usd += cost
        if isinstance(row.get("saved_usd"), (int, float)):
            saved += row["saved_usd"]
    return rows, cost_rollup.rollup(rows), {"today_usd": today_usd, "week_usd": week_usd,
            "saved_usd": saved, "saved_basis": "ledger", "partial": any(v.get("partial") for v in totals.values())}


def collect_board(config=None, now=None):
    config = config or Config.from_env()
    now = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    cache = FileCache(config.cache)
    done_records = cache.get(config.done_log, lambda path: donelog.read_tail(str(path), max_lines=1000, max_bytes=TAIL_BYTES)) or []
    latest_done = donelog.latest_by_job(done_records)
    slots = locks.read_slots(str(config.jobs_dir))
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
        facts.setdefault(name, {})["running"] = True
    queues = []
    for _, rows, waiting, summary in _manifests(config, cache):
        queues.append(summary)
        for position, row in enumerate(waiting, 1):
            name = _job_name(row)
            if not name:
                continue
            entry = facts.setdefault(name, {})
            entry.update(queue_row=row, queue_state=str(row.get("state") or "queued").lower(), queue_position=position)
        for row in rows:
            if str(row.get("state", "")).upper() == "STARTED" and _job_name(row):
                facts.setdefault(_job_name(row), {})["running"] = True
                facts[_job_name(row)]["queue_row"] = row
    records = _run_records(config, cache, set(facts), now)
    for record in records:
        name = _job_name(record)
        if name:
            facts.setdefault(name, {}).setdefault("records", []).append(record)
    ledger_rows, costs, ledger_summary = _ledger(config, cache, now)
    grouped = {}
    for name, fact in facts.items():
        grouped.setdefault(cost_rollup.item_id(name), []).append((name, fact))
    items = []
    for group in grouped.values():
        name, fact = max(group, key=lambda pair: (bool(pair[1].get("running")), bool(pair[1].get("queue_state")),
                                                  _done_epoch(pair[1].get("done")) or 0))
        group_records = [rec for _, entry in group for rec in entry.get("records", [])]
        item = _make_item(name, fact, group_records, config, cache, now, costs)
        if item["_active"] or item["problem"] or item["_ended"] is None or item["_ended"] >= now - DAY_S:
            item.pop("_ended", None)
            item.pop("_active", None)
            items.append(item)
    items.sort(key=lambda item: item["id"])
    health = provider_health.provider_health(records, now=datetime.fromtimestamp(now, timezone.utc))
    providers = [{"id": key, "runs": value["runs"], "ok": value["ok"],
                  "rate_limits": value["rate_limits"], "timeouts": value["timeouts"],
                  "backoff_s": 0 if value["backoff_now"] else None,
                  "last_success": value["last_success"]} for key, value in sorted(health.items())]
    needs = []
    for line in _tail_text(config.jobs_dir / "needs-sarge.jsonl", cache).splitlines()[-100:]:
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            needs.append(value)
    board = {"schema": 1, "generated_at": _iso(now), "collector": VERSION,
             "claude": _usage(config, cache, now),
             "slots": {"used": locks.builder_count(slots, claw_jobs), "max": config.max_slots},
             "queues": queues, "items": items, "providers": providers,
             "needs_sarge": needs, "ledger": ledger_summary}
    cache.save()
    return sanitize_workboard(board)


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
    parser = argparse.ArgumentParser(description=__doc__)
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
