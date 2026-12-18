"""Dispatcher pipeline snapshot for the Work board (TFS-13): board.dispatch.slices.

Read-only. Reads queue.json, chains.json, tick-state.json and held.json under
the jobs dir and never writes them. Output is built from an explicit field
list, so an extra key on a row (prompt, notes, paths) never reaches the
output. Land state is copied from the rows and tick-state; nothing here grants
or decides a land. There is no ETA. `read_at` is the epoch time the queue file
was read (clock at read), not a tick time.

Column rule (first match wins; the same order as Dec 10 design section 4.3):
  1 landed   obs `landed`, or a row with landed/landed_commit/status merged
  2 held     a row status `held`, obs `parked` or `ladder_failed`, a held.json
             entry for the slice, or the newest row failed with no successor
  3 merging  obs `review_pass` / `handback_ready`, or any land state in tick-state
  4 fix      the newest row is a fix row (queued or launched)
  5 review   the newest row is a review row (queued or launched)
  6 building a build row is launched
  7 queued   everything else not terminal
Slices whose rows are all finished/cancelled/superseded (and not landed) are left out.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import scrub

COLUMNS = ("queued", "building", "review", "fix", "merging", "landed", "held")
MAX_BYTES = 8 * 1024 * 1024
MAX_SLICES = 300
MAX_PER_COLUMN = 60
_RECENCY_KEYS = ("updated_at", "landed_at", "finished_at", "started_at", "queued_at")
TERMINAL = ("finished", "cancelled", "canceled", "superseded")
LANDED_STATUS = ("merged", "merged_external")
ACTIVE = ("queued", "launched", "paid_wait")


def slice_of(name):
    n = re.sub(r"^rev-", "", name)
    n = re.sub(r"(-fix)?-r\d+x?$", "", n)
    n = re.sub(r"-fix$", "", n)
    n = re.sub(r"-x$", "", n)
    return re.sub(r"-fix-r\d+", "", n)


def _text(value, cap=140):
    return scrub.scrub_line(value, cap) if isinstance(value, str) else None


def _read(path):
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        value = json.loads(data.decode("utf-8", errors="replace"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def _kind(row):
    k = row.get("kind") or row.get("type")
    name = row.get("name") or ""
    if k in ("review", "fix", "build"):
        return k
    if name.startswith("rev-"):
        return "review"
    return "fix" if re.search(r"-fix(-r\d+)?$", name) else "build"


def _priority(row):
    if row.get("sortie_critical"):
        return "sortie-critical"
    if row.get("priority_front"):
        return "front"
    p = row.get("priority")
    if isinstance(p, bool) or p is None:
        return "normal"
    return ("p%d" % p) if isinstance(p, int) else (_text(str(p), 20) or "normal")


def _held_entries(held):
    out = {}
    items = held.get("held") if isinstance(held, dict) else None
    for ent in items if isinstance(items, list) else []:
        if isinstance(ent, dict):
            key = ent.get("job") or ent.get("slice") or ent.get("name") or ent.get("id")
            if isinstance(key, str):
                out[slice_of(key)] = ent
    return out


def _column(rows, newest, obs, land, held_ent):
    if obs == "landed" or any(r.get("landed") or r.get("landed_commit") or r.get("status") in LANDED_STATUS for r in rows):
        return "landed"
    failed_tail = newest.get("status") == "failed"
    if (any(r.get("status") == "held" for r in rows) or obs in ("parked", "ladder_failed")
            or held_ent is not None or failed_tail):
        return "held"
    if obs in ("review_pass", "handback_ready") or land:
        return "merging"
    live = newest.get("status") in ("queued", "launched", "paid_wait")
    kind = _kind(newest)
    if live and kind == "fix":
        return "fix"
    if live and kind == "review":
        return "review"
    if any(_kind(r) == "build" and r.get("status") == "launched" for r in rows):
        return "building"
    return "queued"


def _waiting(column, rows, newest, land, held_ent, obs, landed_branches, now):
    held_row = next((r for r in rows if r.get("status") == "held"), None)
    if column == "held":
        if newest.get("status") == "failed":
            return "failed", _text(newest.get("fail_reason") or newest.get("failed_reason")) or "last row failed, no successor"
        if obs == "ladder_failed":
            return "ladder_stop", "fix ladder stopped"
        if obs == "parked":
            return "hold_manual", _text(newest.get("parked_reason")) or "parked"
        if held_ent is not None:
            return "hold_manual", _text(held_ent.get("reason") or held_ent.get("text")) or "held"
        if held_row is not None:
            if held_row.get("hold_tag"):
                return "hold_tag", _text(held_row.get("hold_tag"))
            text = _text(held_row.get("hold_reason") or held_row.get("held_reason"))
            return ("hold_text", text) if text else ("hold_manual", "held")
    if land == "awaiting_sarge_grant":
        return "grant", "awaiting Sarge grant"
    if land == "awaiting_requirements":
        return "requirements", _text(newest.get("land_requires")) or "awaiting land requirements"
    if column == "queued":
        if newest.get("status") == "paid_wait":
            return "usage_gate", _text(newest.get("paid_wait_reason")) or "waiting on paid usage"
        deps = [d for d in (newest.get("depends_on") or []) if isinstance(d, str) and d not in landed_branches]
        if deps:
            return "dep", "waits on " + ", ".join(deps[:3])
        nb = newest.get("not_before")
        if isinstance(nb, str) and nb > now:
            return "not_before", "not before " + nb[:19]
    return "none", ""


def _step(column, rows):
    reviews = sum(1 for r in rows if _kind(r) == "review")
    fixes = sum(1 for r in rows if _kind(r) == "fix")
    name = {"fix": "fix", "review": "review", "merging": "merge", "landed": "landed"}.get(column, "build")
    rnd = {"review": reviews, "fix": fixes}.get(name, 1) or 1
    label = {"build": "Build", "review": "Review r%d" % rnd, "fix": "Fix r%d" % rnd,
             "merge": "Merging", "landed": "Landed"}[name]
    return {"name": name, "round": rnd, "label": label}


def _queue_pos(row):
    pos = row.get("queue_pos")
    if isinstance(pos, int) and not isinstance(pos, bool):
        return {"pos": pos}
    if isinstance(pos, dict):
        out = {k: (pos[k] if k == "pos" or k == "of" else _text(pos[k], 40))
               for k in ("lane", "role", "pos", "of") if k in pos}
        return {k: v for k, v in out.items() if isinstance(v, (int, str)) and not isinstance(v, bool)} or None
    return None


def _rescue(row):
    fr = row.get("free_rescue")
    if not isinstance(fr, dict):
        return None
    return {"id": _text(fr.get("ftq_id"), 80), "at": _text(fr.get("at"), 32), "why": _text(fr.get("why"), 120)}


def _land(row, state):
    """Copied fields only; no verdict on whether a land is allowed."""
    out = {}
    if state:
        out["state"] = _text(state, 40)
    if "allow_sensitive_land" in row:
        out["allow_sensitive_land"] = row["allow_sensitive_land"] is True
    if isinstance(row.get("allow_sensitive_land_by"), str):
        out["allow_sensitive_land_by"] = _text(row["allow_sensitive_land_by"], 80)
    if isinstance(row.get("land_requires"), str):
        out["requires"] = _text(row["land_requires"], 120)
    if isinstance(row.get("push_policy"), str):
        out["push_policy"] = _text(row["push_policy"], 20)
    return out or None


def _recency(row):
    best = ""
    for key in _RECENCY_KEYS:
        val = row.get(key)
        if isinstance(val, str) and val > best:
            best = val
    return best


def _cap_slices(slices, per_column=MAX_PER_COLUMN, max_slices=MAX_SLICES):
    by_col = {c: [] for c in COLUMNS}
    for s in slices:
        by_col[s["column"]].append(s)
    column_counts = {c: len(by_col[c]) for c in COLUMNS}
    caps = {c: min(len(by_col[c]), per_column) for c in COLUMNS}
    while sum(caps.values()) > max_slices:
        biggest = max(caps.values())
        if biggest <= 0:
            break
        for c in reversed(COLUMNS):
            if sum(caps.values()) <= max_slices:
                break
            if caps[c] == biggest:
                caps[c] -= 1
    kept = []
    truncated_columns = {}
    for c in COLUMNS:
        take = caps[c]
        kept.extend(by_col[c][:take])
        total = column_counts[c]
        if take < total:
            truncated_columns[c] = {"shown": take, "total": total}
    return kept, column_counts, truncated_columns


def build_slices(queue, chains, tick, held, now_text=""):
    rows = queue.get("jobs") if isinstance(queue, dict) else None
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)] if isinstance(rows, list) else []
    chain_rows = chains.get("jobs") if isinstance(chains, dict) else None
    chain_rows = chain_rows if isinstance(chain_rows, dict) else {}
    obs_map = tick.get("obs") if isinstance(tick.get("obs"), dict) else {}
    land_map = tick.get("land_seen") if isinstance(tick.get("land_seen"), dict) else {}
    held_map = _held_entries(held)
    groups = {}
    for idx, row in enumerate(rows):
        groups.setdefault(slice_of(row["name"]), []).append((str(row.get("queued_at") or ""), idx, row))
    landed_branches = set()
    for sid, items in groups.items():
        for _, _, r in items:
            if r.get("landed") or r.get("landed_commit") or r.get("status") in LANDED_STATUS:
                landed_branches.add(r.get("branch"))
    order = {c: i for i, c in enumerate(COLUMNS)}
    scored = []
    for sid, items in groups.items():
        sorted_items = sorted(items, key=lambda t: (t[0], t[1]))
        srows = [r for _, _, r in sorted_items]
        newest = srows[-1]
        newest_idx = sorted_items[-1][1]
        recency = max((_recency(r) for r in srows), default="")
        obs = (obs_map.get(sid) or {}).get("state") if isinstance(obs_map.get(sid), dict) else None
        land = land_map.get(sid) if isinstance(land_map.get(sid), str) else None
        col = _column(srows, newest, obs, land, held_map.get(sid))
        if col not in ("landed", "held", "merging") and all(r.get("status") in TERMINAL for r in srows):
            continue
        if col == "held" and all(r.get("status") in TERMINAL for r in srows) and obs not in ("parked", "ladder_failed") \
                and sid not in held_map:
            continue
        base = next((r for r in srows if _kind(r) == "build"), newest)
        chain_row = chain_rows.get(base["name"]) if isinstance(chain_rows.get(base["name"]), dict) else {}
        kind, text = _waiting(col, srows, newest, land, held_map.get(sid), obs, landed_branches, now_text)
        rescue = next((_rescue(r) for r in reversed(srows) if isinstance(r.get("free_rescue"), dict)), None)
        pos_src = next((r for r in reversed(srows) if "queue_pos" in r), None)
        entry = {
            "id": _text(sid, 80), "column": col, "step": _step(col, srows),
            "waiting": {"kind": kind, "text": text},
            "priority": _priority(base), "repo": _text(os.path.basename(str(base.get("repo") or "")), 60) or None,
            "branch": _text(base.get("branch"), 80),
            "chain": _text(base.get("chain") or chain_row.get("chain"), 60),
            "land": _land(next((r for r in reversed(srows) if "allow_sensitive_land" in r), base), land),
            "free_rescue": rescue,
            "self_review": any(r.get("self_review") is True for r in srows) if any("self_review" in r for r in srows) else None,
            "queue_pos": _queue_pos(pos_src) if pos_src else None,
        }
        if entry["id"] is None:  # the id did not survive scrubbing; show nothing rather than a blank card
            continue
        scored.append((order[col], recency, newest_idx, {k: v for k, v in entry.items() if v is not None}))
    scored.sort(key=lambda t: t[3]["id"])
    scored.sort(key=lambda t: (t[1], t[2]), reverse=True)
    scored.sort(key=lambda t: t[0])
    return [t[3] for t in scored]


def build_dispatch(jobs_dir, clock=time.time):
    """-> {"slices": [...], "read_at": int, ...} or None when the queue cannot be read ("no reading")."""
    jobs_dir = Path(jobs_dir)
    qpath = jobs_dir / "queue" / "queue.json"
    queue = _read(qpath)
    if queue is None:
        return None
    read_at = int(clock())
    try:
        mtime = int(qpath.stat().st_mtime)
    except OSError:
        mtime = None
    chains = _read(jobs_dir / "queue" / "chains.json")
    tick = _read(jobs_dir / "dispatcher" / "state" / "tick-state.json")
    held = _read(jobs_dir / "dispatcher" / "state" / "held.json")
    now_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(read_at))
    slices = build_slices(queue, chains or {}, tick or {}, held or {}, now_text)
    kept, column_counts, truncated_columns = _cap_slices(slices)
    return {"schema": 1, "read_at": read_at, "queue_mtime": mtime,
            "inputs": {"chains": chains is not None, "tick_state": tick is not None, "held": held is not None},
            "count": len(slices), "column_counts": column_counts,
            "truncated": len(kept) < len(slices), "truncated_columns": truncated_columns,
            "slices": kept}
