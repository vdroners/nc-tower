#!/usr/bin/env python3
"""Read-only operational status rollup. Python stdlib only."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workboard import donelog, scrub  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
STALE_SECONDS = 600
INPUT_NAMES = ("board", "done_log", "queue", "todo", "versions")


def _dt(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=PT) if value.tzinfo is None else value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            if re.fullmatch(r"\d+(?:\.\d+)?", text):
                return datetime.fromtimestamp(float(text), timezone.utc)
            parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)
            return parsed.replace(tzinfo=PT) if parsed.tzinfo is None else parsed
        except (ValueError, OverflowError, OSError):
            return None
    return None


def _age(source, key, now, supplied=None):
    supplied = supplied if isinstance(supplied, dict) else {}
    entry = supplied.get(key)
    if entry is None:
        return {"state": "unknown", "reason": "not supplied", "age_s": None, "stale": None}
    if entry.get("error"):
        return {"state": "unknown", "reason": str(entry["error"]), "age_s": None, "stale": None}
    stamp = entry.get("mtime")
    if stamp is None and isinstance(source, dict):
        stamp = source.get("generated_at" if key == "board" else "as_of")
    moment = _dt(stamp)
    if moment is None:
        return {"state": "unknown", "reason": "no readable timestamp", "age_s": None, "stale": None}
    seconds = max(0, int((now - moment).total_seconds()))
    return {"state": "stale" if seconds > STALE_SECONDS else "fresh",
            "reason": None, "age_s": seconds, "stale": seconds > STALE_SECONDS}


def _clean(value, cap=300):
    if not isinstance(value, str):
        return None
    try:
        return scrub.scrub_line(value, cap=cap)
    except Exception:
        return "[unavailable: scrubber error]"


def _text(row, keys, fallback=""):
    for key in keys:
        value = row.get(key) if isinstance(row, dict) else None
        if isinstance(value, str) and value.strip():
            return _clean(value) or fallback
    return fallback


def _label(row):
    ident = _text(row, ("id", "job", "item"), "unnamed")
    title = _text(row, ("title", "question", "now"))
    return "%s — %s" % (ident, title) if title and title != ident else ident


def _board_rows(board):
    if not isinstance(board, dict):
        return None
    rows = board.get("items")
    if not isinstance(rows, list):
        return None
    return [row for row in rows if isinstance(row, dict)]


def _cooking(board, queue):
    rows = _board_rows(board)
    if rows is None:
        return {"state": "unknown", "reason": "board items missing", "items": [], "free_busy": None,
                "free_total": None}
    running = [row for row in rows if row.get("running") is True or
               str(row.get("stage", "")).lower() in ("building", "gate", "verifying", "merge_test") or
               (isinstance(row.get("state"), str) and row["state"].upper() == "STARTED")]
    items = []
    for row in sorted(running, key=_label):
        label = _label(row)
        detail = _text(row, ("builder_label", "builder", "stage"))
        items.append(label + (" [%s]" % detail if detail else ""))
    if not isinstance(queue, dict) or not isinstance(queue.get("jobs"), list):
        busy, total = None, None
    else:
        jobs = [job for job in queue["jobs"] if isinstance(job, dict)]
        busy = sum(str(job.get("state", "")).lower() in
                   ("running", "started", "building", "active", "busy") for job in jobs)
        total = len(jobs)
    return {"state": "ok", "reason": None, "items": items, "free_busy": busy, "free_total": total}


def _prefix(ident):
    match = re.match(r"[A-Za-z]+\d+[A-Za-z]*", ident)
    return match.group(0) if match else "other"


def _waiting(board, queue):
    result = {"hold_ready": {"state": "unknown", "count": None, "groups": {}},
              "needs_sarge": {"state": "unknown", "items": []}}
    if isinstance(queue, dict) and isinstance(queue.get("jobs"), list):
        jobs = [row for row in queue["jobs"] if isinstance(row, dict)]
        holds = [row for row in jobs if str(row.get("state", "")).lower() == "hold_ready"]
        groups = {}
        for row in holds:
            prefix = _prefix(_text(row, ("id",), "other"))
            groups[prefix] = groups.get(prefix, 0) + 1
        result["hold_ready"] = {"state": "ok", "count": len(holds), "groups": dict(sorted(groups.items()))}
    else:
        result["hold_ready"]["reason"] = "queue jobs missing"
    if isinstance(board, dict) and isinstance(board.get("needs_sarge"), list):
        events = [row for row in board["needs_sarge"] if isinstance(row, dict)]
        closed = {str(row.get("id")) for row in events if row.get("id") is not None and
                  (row.get("answer") is not None or row.get("answered_at") is not None or
                   row.get("withdrawn_at") is not None or str(row.get("type", "")).lower() in ("answer", "withdraw"))}
        items = [_label(row) for row in events
                 if not (row.get("id") is not None and str(row.get("id")) in closed)
                 and str(row.get("type", "ask")).lower() == "ask"]
        result["needs_sarge"] = {"state": "ok", "items": items}
    else:
        result["needs_sarge"]["reason"] = "board needs_sarge missing"
    return result


def _problems(board):
    rows = _board_rows(board)
    if rows is None:
        return {"state": "unknown", "reason": "board items missing", "items": []}
    found = []
    for row in rows:
        if row.get("problem") is None:
            continue
        detail = _text(row, ("problem", "reason"))
        found.append((_label(row) + (" — " + detail if detail else ""), _text(row, ("id",))))
    found.sort(key=lambda pair: pair[1])
    return {"state": "ok", "items": [item for item, _ in found[:10]],
            "total": len(found), "more": max(0, len(found) - 10)}


def _todo(text):
    if not isinstance(text, str):
        return {"state": "unknown", "reason": "not supplied", "lines": []}
    lines = []
    current = None
    for raw in text.splitlines():
        heading = re.match(r"^##\s+(Cooking|Left)\s*:?[ \t]*$", raw.strip(), re.IGNORECASE)
        if heading:
            current = heading.group(1).title()
            lines.append("## " + current)
            continue
        if raw.startswith("## "):
            current = None
        if current and re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", raw):
            cleaned = _clean(raw.strip())
            if cleaned:
                lines.append(cleaned)
    return {"state": "ok", "reason": None, "lines": lines}


def _done(records, now):
    if records is None:
        return {"state": "unknown", "reason": "not supplied", "items": [], "total": 0, "more": 0}
    midnight = now.astimezone(PT).replace(hour=0, minute=0, second=0, microsecond=0)
    latest = {}
    for record in records:
        stamp = _dt(record.get("ts"))
        if stamp is None or not (midnight <= stamp.astimezone(PT) <= now):
            continue
        job = record.get("job")
        if isinstance(job, str) and (job not in latest or stamp >= latest[job][0]):
            latest[job] = (stamp, record)
    rows = sorted(latest.values(), key=lambda pair: pair[0], reverse=True)
    lines = []
    for stamp, row in rows[:15]:
        job = _clean(str(row.get("job", "unnamed"))) or "unnamed"
        status = row.get("status")
        kind = str(status) if status in ("merged", "shipped", "deployed") else "done"
        extra = "" if status in (None, "ok", "merged", "shipped", "deployed") else " (%s)" % _clean(str(status))
        lines.append("%s PT — %s: %s%s" % (stamp.astimezone(PT).strftime("%H:%M"), job, kind, extra or ""))
    return {"state": "ok", "items": lines, "total": len(rows), "more": max(0, len(rows) - 15)}


def _versions(data):
    if not isinstance(data, dict):
        return {"state": "unknown", "reason": "not supplied", "items": {}}
    items = {key: _clean(str(data[key])) or "unknown (scrubbed)"
             for key in ("nc_gcs", "nc_tower", "gateway") if key in data and data[key] is not None}
    return {"state": "ok" if items else "unknown", "reason": None if items else "no known version keys", "items": items}


def _source(inputs, key):
    value = inputs.get(key) if isinstance(inputs, dict) else None
    if isinstance(value, dict) and ("error" in value or "data" in value or "records" in value or "text" in value):
        return value.get("data", value.get("records", value.get("text"))), value
    return value, ({} if value is not None else None)


def _metadata(inputs, key):
    if not isinstance(inputs, dict):
        return None
    meta = inputs.get("input_meta", {})
    if isinstance(meta, dict) and key in meta:
        return meta.get(key)
    value = inputs.get(key)
    return {} if value is not None else None


def build_status(inputs, now):
    """Build serializable status from in-memory inputs; never reads a clock or file."""
    moment = _dt(now)
    if moment is None:
        raise ValueError("now must be a datetime, epoch, or ISO timestamp")
    now = moment.astimezone(PT)
    supplied = {key: _metadata(inputs, key) for key in INPUT_NAMES}
    values = {key: _source(inputs, key) for key in INPUT_NAMES}
    board = values["board"][0]
    queue = values["queue"][0]
    versions = _versions(values["versions"][0])
    ages = {key: _age(values[key][0], key, now, supplied) for key in INPUT_NAMES}
    for key in INPUT_NAMES:
        info = values[key][1]
        if info is not None and info.get("error"):
            ages[key].update(state="unknown", reason=info["error"], age_s=None, stale=None)
    if values["done_log"][1] is not None and values["done_log"][0] is None:
        ages["done_log"].update(state="unknown", reason=values["done_log"][1].get("error", "no valid records"), age_s=None, stale=None)
    return {"updated": now.isoformat(), "updated_display": now.strftime("%Y-%m-%d %H:%M:%S PT"),
            "versions": versions, "done_today": _done(values["done_log"][0], now),
            "cooking": _cooking(board, queue), "waiting": _waiting(board, queue),
            "problems": _problems(board), "todo": _todo(values["todo"][0]), "data_ages": ages}


def _age_text(age):
    if age.get("state") == "unknown":
        return "unknown (%s)" % (age.get("reason") or "no reason")
    seconds = age.get("age_s") or 0
    text = "%dm" % (seconds // 60) if seconds < 3600 else "%dh %dm" % (seconds // 3600, seconds % 3600 // 60)
    return text + (" — stale" if age.get("stale") else "")


def render_md(status):
    """Render the supplied status only; this function performs no I/O."""
    lines = ["# Status", "", "## Updated", status.get("updated_display") or "unknown (not built)", "", "## Live versions"]
    versions = status.get("versions", {})
    if versions.get("state") == "unknown":
        lines.append("- unknown (%s)" % versions.get("reason", "not supplied"))
    else:
        for key in ("nc_gcs", "nc_tower", "gateway"):
            lines.append("- %s: %s" % (key, versions.get("items", {}).get(key, "unknown (not supplied)")))
    lines += ["", "## Done today"]
    done = status.get("done_today", {})
    lines.extend("- " + row for row in done.get("items", []))
    if done.get("more"):
        lines.append("- and %d more" % done["more"])
    if not done.get("items"):
        lines.append("- unknown (%s)" % done.get("reason") if done.get("state") == "unknown" else "- None since local midnight PT")
    lines += ["", "## Cooking now"]
    cooking = status.get("cooking", {})
    lines.extend("- " + row for row in cooking.get("items", []))
    if cooking.get("state") == "unknown":
        lines.append("- Board: unknown (%s)" % cooking.get("reason"))
    elif not cooking.get("items"):
        lines.append("- No running builders on the board")
    busy, total = cooking.get("free_busy"), cooking.get("free_total")
    lines.append("- Free lanes: %s busy" % ("unknown (queue unavailable)" if busy is None else "%d / %d" % (busy, total)))
    waiting = status.get("waiting", {})
    lines += ["", "## Waiting"]
    holds = waiting.get("hold_ready", {})
    if holds.get("state") == "unknown":
        lines.append("- hold_ready: unknown (%s)" % holds.get("reason"))
    else:
        groups = ", ".join("%s: %d" % pair for pair in holds.get("groups", {}).items()) or "none"
        lines.append("- hold_ready: %d (%s)" % (holds.get("count", 0), groups))
    needs = waiting.get("needs_sarge", {})
    if needs.get("state") == "unknown":
        lines.append("- Needs Sarge: unknown (%s)" % needs.get("reason"))
    elif needs.get("items"):
        lines.append("- Needs Sarge:")
        lines.extend("  - " + row for row in needs["items"])
    else:
        lines.append("- Needs Sarge: none")
    lines += ["", "## Problems"]
    problems = status.get("problems", {})
    if problems.get("state") == "unknown":
        lines.append("- unknown (%s)" % problems.get("reason"))
    else:
        lines.extend("- " + row for row in problems.get("items", []))
        if problems.get("more"):
            lines.append("- and %d more" % problems["more"])
        if not problems.get("items"):
            lines.append("- None reported by the board")
    lines += ["", "## Left to do"]
    todo = status.get("todo", {})
    lines.extend(todo.get("lines", []))
    if not todo.get("lines"):
        lines.append("- unknown (%s)" % todo.get("reason") if todo.get("state") == "unknown" else "- No Cooking or Left bullets found")
    lines += ["", "## Data ages"]
    for key in INPUT_NAMES:
        lines.append("- %s: %s" % (key, _age_text(status.get("data_ages", {}).get(key, {}))))
    return "\n".join(lines) + "\n"


def _read_input(path, kind):
    if path is None:
        return None, None
    path = Path(path)
    try:
        stat = path.stat()
        text = path.read_text(encoding="utf-8")
        data = text if kind == "todo" else json.loads(text)
        if kind == "done_log":
            data = [row for line in text.splitlines() if (row := donelog.parse_line(line)) is not None]
        return data, {"mtime": stat.st_mtime}
    except (OSError, UnicodeError, ValueError) as exc:
        return None, {"error": "%s: %s" % (type(exc).__name__, str(exc)[:160])}


def _atomic_write(path, text):
    fd, temp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("board", "done-log", "queue", "todo", "versions"):
        parser.add_argument("--" + name)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--dry-run", action="store_true", help="print STATUS.md without writing files")
    args = parser.parse_args(argv)
    inputs, meta = {}, {}
    for key in INPUT_NAMES:
        data, info = _read_input(getattr(args, key.replace("_", "-").replace("-", "_")), key)
        inputs[key] = data
        if info is not None:
            meta[key] = info
    inputs["input_meta"] = meta
    status = build_status(inputs, datetime.now(timezone.utc))
    markdown = render_md(status)
    if args.dry_run:
        sys.stdout.write(markdown)
        return 0
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _atomic_write(out / "STATUS.md", markdown)
    _atomic_write(out / "status.json", json.dumps(status, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
