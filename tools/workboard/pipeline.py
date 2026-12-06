"""Pipeline and triage blocks for the Work page (WP-D2).

Read-only and bounded. Nothing here parses the 3 MB ftq queue or opens every
file in ``triage/`` or ``reviews/``:

* directories are listed with ``os.scandir`` (stat only, no file opens);
* only the newest review file of each *selected* item is opened (first 8 KB);
* STOP / PUSHDEPLOY flag files are opened for their first 2 KB only;
* ``suppressed.jsonl`` is read from the last 64 KB only.

Every free-text value goes through ``scrub.scrub_line``; ids are kept under
``^[a-z0-9][a-z0-9._-]{0,79}$`` (WT-10), and commit SHAs are never emitted.
"""

from __future__ import annotations

import os
import re
import json
from datetime import datetime
from pathlib import Path

import scrub

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
MAX_ITEMS = 80
MAX_FLAGS = 50
DIGEST_ROWS = 30
DIGEST_TAIL_BYTES = 64 * 1024
HEAD_BYTES = 2048
REVIEW_HEAD_BYTES = 8192
RECENT_S = 7 * 86400
JSON_MAX_BYTES = 2 * 1024 * 1024
TERMINAL = ("finished", "merged", "failed", "cancelled", "superseded")
FAMILY = {"cc": "claude", "claude": "claude", "codex": "openai", "cursor": "cursor",
          "grok": "xai", "claw": "free", "openclaw": "free"}
_ROUND = re.compile(r"^(?P<base>.+?)(?:-fix)?-r(?P<n>\d+)[a-z]?$")
_REVIEW_FILE = re.compile(r"^rev-(?P<id>.+?)(?:\.[rc]\d+)?(?:\.findings\.json|\.md)$")
_VERDICT = re.compile(r"^\W*VERDICT\W*:?\s*(PASS WITH NOTES|PASS|FIX NEEDED|FAIL|BLOCKED)\b", re.I)


def _text(value, limit=200):
    if not isinstance(value, str):
        return None
    return scrub.scrub_line(value)[:limit]


def _id(value):
    return value if isinstance(value, str) and ID_RE.fullmatch(value) else None


def _when(value):
    """'YYYY-MM-DD HH:MM:SS' local or ISO -> (epoch, iso) or (None, None)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = datetime.fromtimestamp(float(value)).astimezone()
    elif isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None, None
        stamp = stamp.astimezone()
    else:
        return None, None
    return stamp.timestamp(), stamp.isoformat(timespec="seconds")


def _family(builder):
    return FAMILY.get(builder) if isinstance(builder, str) else None


def _rows(doc, key):
    value = doc.get(key) if isinstance(doc, dict) else None
    if isinstance(value, dict):
        return [dict(row, name=row.get("name") or name) for name, row in value.items() if isinstance(row, dict)]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    return []


def _review_index(directory):
    """item id -> (mtime, path), newest wins. One scandir, no file opens."""
    index = {}
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                match = _REVIEW_FILE.match(entry.name)
                if not match or entry.name.startswith("PROMPT_"):
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file():
                        continue
                    stamp = entry.stat().st_mtime
                except OSError:
                    continue
                key = match["id"]
                best = index.get(key)
                if best is None or (stamp, entry.name.endswith(".md")) > (best[0], best[1].endswith(".md")):
                    index[key] = (stamp, entry.name)
    except OSError:
        return {}
    return index


def _read_verdict(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(REVIEW_HEAD_BYTES)
        text = data.decode("utf-8", errors="replace")
        if str(path).endswith("findings.json"):
            doc = json.loads(text)
            verdict = doc.get("verdict") if isinstance(doc, dict) else None
            return verdict if verdict in ("PASS", "FIX NEEDED", "PASS WITH NOTES", "FAIL", "BLOCKED") else None
        for line in text.splitlines():
            match = _VERDICT.match(line)
            if match:
                return match[1].upper()
    except (OSError, ValueError):
        pass
    return None


def _superseded_names(rows):
    """Names with a later round of the same base (X-r1 vs X-r2, X vs X-fix-r1)."""
    best = {}
    for row in rows:
        name = row.get("name")
        if not isinstance(name, str):
            continue
        match = _ROUND.match(name)
        base, number = (match["base"], int(match["n"])) if match else (name, 0)
        best[base] = max(best.get(base, 0), number)
    out = set()
    for row in rows:
        name = row.get("name")
        if not isinstance(name, str):
            continue
        match = _ROUND.match(name)
        base, number = (match["base"], int(match["n"])) if match else (name, 0)
        if number < best.get(base, 0) and row.get("status") != "merged":
            out.add(name)
    return out


def build_pipeline(jobs_dir, read_json, now):
    """Return the ``pipeline`` block, or None when no queue file is readable (WT-2)."""
    jobs_dir = Path(jobs_dir)
    queue = read_json(jobs_dir / "queue" / "queue.json")
    chains = read_json(jobs_dir / "queue" / "chains.json")
    rows = _rows(queue, "jobs")
    chain_rows = _rows(chains, "jobs")
    if not rows and not chain_rows:
        return None

    by_status, by_builder = {}, {}
    for row in rows:
        status = str(row.get("status") or "unknown")
        builder = str(row.get("builder") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        by_builder[builder] = by_builder.get(builder, 0) + 1

    flying = []
    for row in chain_rows:
        if not row.get("in_flight"):
            continue
        entry = {"id": _id(row.get("name")), "kind": _text(row.get("kind"), 40),
                 "builder": _text(row.get("builder"), 40), "model": _text(row.get("model"), 60),
                 "next": _id(row.get("next"))}
        if entry["id"]:
            flying.append(entry)
    flying.sort(key=lambda entry: entry["id"])

    named = {row["name"]: row for row in rows if isinstance(row.get("name"), str)}
    superseded = _superseded_names(rows)
    reviews_dir = jobs_dir / "reviews"
    index = _review_index(reviews_dir)

    candidates = []
    for row in rows:
        name = _id(row.get("name"))
        if not name or name.startswith("rev-"):
            continue
        status = str(row.get("status") or "unknown")
        launched, _ = _when(row.get("launched_at"))
        ended, ended_iso = _when(row.get("finished_at"))
        stamp = ended or launched or 0
        if status in TERMINAL and not ended and not launched:
            continue
        if status in TERMINAL and stamp < now - RECENT_S:
            continue
        candidates.append((stamp, name, row, ended_iso, launched))
    candidates.sort(key=lambda entry: (-entry[0], entry[1]))

    items = []
    for _, name, row, ended_iso, launched in candidates[:MAX_ITEMS]:
        builder = row.get("builder") if isinstance(row.get("builder"), str) else None
        reviewer_row = named.get("rev-" + name)
        reviewer = reviewer_row.get("builder") if reviewer_row else None
        verdict = at = None
        found = index.get(name)
        if found:
            verdict = _read_verdict(reviews_dir / found[1])
            at = _when(found[0])[1]
        status = str(row.get("status") or "unknown")
        is_super = (name in superseded or status == "superseded"
                    or bool(row.get("superseded_by"))
                    or "superseded" in str(row.get("note") or row.get("notes") or "").lower()[:400])
        items.append({
            "id": name, "status": status, "type": _text(row.get("type"), 40),
            "builder": builder, "builder_family": _family(builder), "model": _text(row.get("model"), 60),
            "reviewer": reviewer if isinstance(reviewer, str) else None,
            "reviewer_family": _family(reviewer),
            "verdict": verdict, "verdict_at": at,
            "step": row.get("ladder_step") if isinstance(row.get("ladder_step"), (int, str)) else None,
            "superseded": is_super,
            "ended_at": ended_iso if status in TERMINAL else None,
        })
    return {"counts": {"total": len(rows), "by_status": by_status, "by_builder": by_builder},
            "in_flight": flying[:MAX_ITEMS], "items": items}


def _flag_reason(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(HEAD_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in data.splitlines():
        line = line.strip()
        if line and not line.startswith("{"):
            return _text(line.lstrip("# ").strip(), 200) or None
    return None


def _digest_rows(path):
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - DIGEST_TAIL_BYTES))
            data = handle.read(DIGEST_TAIL_BYTES)
        if size > DIGEST_TAIL_BYTES:
            data = data.partition(b"\n")[2]
    except OSError:
        return None
    rows = []
    for line in data.decode("utf-8", errors="replace").splitlines()[-DIGEST_ROWS * 2:]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        rows.append({"ts": _text(event.get("ts"), 40), "job": _text(event.get("job"), 80),
                     "tool": _text(event.get("tool"), 40), "status": _text(event.get("status"), 40),
                     "level": _text(event.get("level"), 20), "reason": _text(event.get("reason")),
                     "next": _text(event.get("next"), 80)})
    return rows[-DIGEST_ROWS:]


def build_triage(jobs_dir):
    """Return the ``triage`` block: uncleared STOP-/PUSHDEPLOY- flags + digest tail."""
    directory = Path(jobs_dir) / "triage"
    flags = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name
                if ".cleared-" in name or not name.endswith(".md"):
                    continue
                kind = "stop" if name.startswith("STOP-") else "pushdeploy" if name.startswith("PUSHDEPLOY-") else None
                if kind is None:
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file():
                        continue
                    stamp = entry.stat().st_mtime
                except OSError:
                    continue
                flag_id = name[: -len(".md")].lower()
                flags.append((stamp, {"kind": kind, "id": _id(flag_id) or _id(flag_id[:80]),
                                      "since": _when(stamp)[1], "reason": _flag_reason(entry.path)}))
    except OSError:
        flags = None
    block = {}
    if flags is not None:
        flags.sort(key=lambda pair: pair[0])
        block["flags"] = [flag for _, flag in flags if flag["id"]][:MAX_FLAGS]
    digest = _digest_rows(directory / "suppressed.jsonl")
    if digest is not None:
        block["digest"] = digest
    return block or None
