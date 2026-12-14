"""Needs-you, landed and alerts lists for the Work board (TFS-14).

Adds board.dispatch.needs_sarge, board.dispatch.landed and board.dispatch.alerts
from facts the TFS-13 snapshot already reads: queue rows, tick-state and held.json.
Read-only: files are opened for reading only; nothing is written, no notification
is sent, and info.xml is not touched. Prompts and other free row keys are never
copied; every text goes through scrub.scrub_line with a cap.

Each list is an object {"read": bool, "items": list | None, ...}:
  read true,  items []   -> "none" (the sources were read and nothing matched)
  read false, items None -> "no reading" (a source file is missing or unreadable)
A missing source never becomes an empty list or a zero count.

Sources per list:
  needs_sarge  queue.json + tick-state.json + held.json
               kinds: grant (land_seen awaiting_sarge_grant), parked (obs parked),
               ladder_stop (obs ladder_failed), hold (a live hold whose text names Sarge)
  landed       queue.json rows with landed / landed_commit / status merged*;
               one entry per slice, newest first, capped at LANDED_CAP
  alerts       queue.json + tick-state.json
               kinds: failed (newest row failed, no successor), ladder_stop
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from dispatch_snapshot import LANDED_STATUS, TERMINAL, _read, slice_of
import scrub

LANDED_CAP = 50
NEEDS_CAP = 100
ALERTS_CAP = 100
ALERT_TEXT_CAP = 160
DETAIL_CAP = 160
NOTE_CAP = 120
_SHA = re.compile(r"^[0-9a-f]{7,40}$")


def _text(value, cap):
    return scrub.scrub_line(value, cap) if isinstance(value, str) else None


def _ts(row, *keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return _text(value, 32)
    return None


def _no_reading():
    return {"read": False, "items": None}


def _listed(items, cap, sort_key=None, reverse=False):
    if sort_key is not None:
        items.sort(key=sort_key, reverse=reverse)
    return {"read": True, "items": items[:cap], "count": len(items), "truncated": len(items) > cap}


def _group(queue):
    rows = queue.get("jobs") if isinstance(queue, dict) else None
    rows = rows if isinstance(rows, list) else []
    groups = {}
    for idx, row in enumerate(rows):
        if isinstance(row, dict) and isinstance(row.get("name"), str):
            groups.setdefault(slice_of(row["name"]), []).append((str(row.get("queued_at") or ""), idx, row))
    return {sid: [r for _, _, r in sorted(items, key=lambda t: (t[0], t[1]))] for sid, items in groups.items()}


def _is_landed(row):
    return bool(row.get("landed") or row.get("landed_commit") or row.get("status") in LANDED_STATUS)


def _obs(tick, sid):
    obs = tick.get("obs") if isinstance(tick.get("obs"), dict) else {}
    ent = obs.get(sid)
    return ent.get("state") if isinstance(ent, dict) else None


def _land_state(tick, sid):
    land = tick.get("land_seen") if isinstance(tick.get("land_seen"), dict) else {}
    value = land.get(sid)
    return value if isinstance(value, str) else None


def _held_map(held):
    out = {}
    items = held.get("held") if isinstance(held, dict) else None
    for ent in items if isinstance(items, list) else []:
        if isinstance(ent, dict):
            key = ent.get("job") or ent.get("slice") or ent.get("name") or ent.get("id")
            if isinstance(key, str):
                out[slice_of(key)] = ent
    return out


def _base(rows):
    return next((r for r in rows if r.get("kind") in (None, "build") and not r["name"].startswith("rev-")), rows[-1])


def _item(sid, kind, rows, detail, since):
    base = _base(rows)
    out = {"id": _text("%s:%s" % (kind, sid), 100), "kind": kind, "slice": _text(sid, 80),
           "branch": _text(base.get("branch"), 80),
           "repo": _text(os.path.basename(str(base.get("repo") or "")), 60) or None,
           "since": since, "detail": detail}
    return {k: v for k, v in out.items() if v is not None}


def build_needs(groups, tick, held):
    held_map = _held_map(held)
    items = []
    for sid, rows in groups.items():
        if any(_is_landed(r) for r in rows):
            continue
        newest = rows[-1]
        obs = _obs(tick, sid)
        since = _ts(newest, "finished_at", "parked_at", "held_at", "queued_at")
        if _land_state(tick, sid) == "awaiting_sarge_grant":
            items.append(_item(sid, "grant", rows, "awaiting Sarge grant (ALLOW_SENSITIVE_LAND)", since))
        if obs == "parked":
            reason = _text(newest.get("parked_reason") or newest.get("park_note"), DETAIL_CAP)
            items.append(_item(sid, "parked", rows, reason or "parked", _ts(newest, "parked_at") or since))
        elif obs == "ladder_failed":
            items.append(_item(sid, "ladder_stop", rows, "fix ladder stopped", since))
        if all(r.get("status") in TERMINAL for r in rows) and sid not in held_map:
            continue
        hold_texts = [held_map[sid].get("reason") or held_map[sid].get("text")] if sid in held_map else []
        hold_texts += [r.get("held_reason") or r.get("hold_reason") for r in rows if r.get("status") == "held"]
        named = next((t for t in hold_texts if isinstance(t, str) and "sarge" in t.lower()), None)
        if named is not None:
            items.append(_item(sid, "hold", rows, _text(named, DETAIL_CAP) or "held for Sarge",
                               _ts(newest, "held_at") or since))
    return items


def build_landed(groups):
    items = []
    for sid, rows in groups.items():
        hits = [r for r in rows if _is_landed(r)]
        if not hits:
            continue
        row = max(hits, key=lambda r: str(r.get("landed_at") or r.get("merged_at") or r.get("finished_at") or ""))
        commit = next((row.get(k) for k in ("landed_commit", "merge_commit", "merge_sha", "land_commit")
                       if isinstance(row.get(k), str)), None)
        commit = commit.strip().lower()[:12] if isinstance(commit, str) and _SHA.match(commit.strip().lower()) else None
        base = _base(rows)
        out = {"slice": _text(sid, 80),
               "outcome": "merged_external" if row.get("status") == "merged_external" else "landed",
               "branch": _text(row.get("branch") or base.get("branch"), 80),
               "repo": _text(os.path.basename(str(row.get("repo") or base.get("repo") or "")), 60) or None,
               "commit": commit,
               "ts": _ts(row, "landed_at", "merged_at", "merged_external_at", "finished_at"),
               "note": _text(row.get("landed_note") or row.get("merged_external_note"), NOTE_CAP)}
        if out["slice"] is not None:
            items.append({k: v for k, v in out.items() if v is not None})
    return items


def build_alerts(groups, tick):
    items = []
    for sid, rows in groups.items():
        if any(_is_landed(r) for r in rows):
            continue
        newest = rows[-1]
        if newest.get("status") == "failed":
            reason = newest.get("fail_reason") or newest.get("failed_reason")
            text = _text(reason, ALERT_TEXT_CAP) if isinstance(reason, str) else None
            items.append({"id": _text("failed:" + sid, 100), "kind": "failed", "severity": "error",
                          "slice": _text(sid, 80), "ts": _ts(newest, "finished_at", "failed_at"),
                          "text": text or "last row failed, no successor"})
        elif _obs(tick, sid) == "ladder_failed":
            items.append({"id": _text("ladder_stop:" + sid, 100), "kind": "ladder_stop", "severity": "error",
                          "slice": _text(sid, 80), "ts": _ts(newest, "finished_at"),
                          "text": "fix ladder stopped"})
    return [{k: v for k, v in a.items() if v is not None} for a in items if a.get("slice")]


def build_lists(queue, tick, held):
    """Pure: parsed documents in (None = file missing or unreadable), three list objects out."""
    groups = _group(queue) if queue is not None else None
    needs = _no_reading() if groups is None or tick is None or held is None else _listed(
        build_needs(groups, tick, held), NEEDS_CAP, sort_key=lambda i: (i["kind"] != "grant", i.get("slice", "")))
    landed = _no_reading() if groups is None else _listed(
        build_landed(groups), LANDED_CAP, sort_key=lambda i: (i.get("ts") or "", i["slice"]), reverse=True)
    alerts = _no_reading() if groups is None or tick is None else _listed(
        build_alerts(groups, tick), ALERTS_CAP, sort_key=lambda i: i["slice"])
    return {"needs_sarge": needs, "landed": landed, "alerts": alerts}


def build_history(jobs_dir):
    """Read the source files (read-only) and return the three lists for board.dispatch."""
    jobs_dir = Path(jobs_dir)
    queue = _read(jobs_dir / "queue" / "queue.json")
    tick = _read(jobs_dir / "dispatcher" / "state" / "tick-state.json")
    held = _read(jobs_dir / "dispatcher" / "state" / "held.json")
    return build_lists(queue, tick, held)
