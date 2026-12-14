#!/usr/bin/env python3
"""Work board TFS-4: bench, lane order and catalog facts for board.free_health (read only).

Three keys are added to the free_health block:

* ``builder_order``: ``lanes.json`` ``builder_order`` filtered to lanes whose
  ``enabled`` is literally True. Order is kept as the bench wrote it.
  None when lanes.json does not load.
* ``bench``: a summary of the newest ``reports/bench-YYYYMMDD.json``: date,
  stamp, and per lane passes, runs, wall seconds and brief cap. When there is
  no bench file (or it does not parse) the value is None, never a zeroed report.
  A ``retire_candidates`` list in the bench file is copied as plain text.
  It is advisory and nothing here acts on it.
* ``catalog``: the newest ``reports/new-free-model-candidates-YYYYMMDD.json``:
  generated time, candidate count, and up to 30 (provider, model id) rows.
  The catalog is display text only; it is never used to build builder_order
  and cannot enable a lane.

Nothing in this module writes a file.

Run from repo root: python3 -m unittest tools/workboard/tests/test_free_reports.py
"""

import math
import re

CAP = 140
MAX_LANES = 200
CATALOG_MAX = 30
BENCH_NAME = re.compile(r"bench-(\d{8})\.json")
CATALOG_NAME = re.compile(r"new-free-model-candidates-(\d{8})\.json")


def _s(v):
    return v[:CAP] if isinstance(v, str) and v else None


def _n(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) else None


def newest_report(names, pattern):
    """Name of the newest dated report in ``names`` (YYYYMMDD in the name), or None."""
    dated = [(m.group(1), name) for name in names if isinstance(name, str)
             for m in [pattern.fullmatch(name)] if m]
    return max(dated)[1] if dated else None


def _date(name, pattern):
    m = pattern.fullmatch(name or "")
    if not m:
        return None
    d = m.group(1)
    return "%s-%s-%s" % (d[:4], d[4:6], d[6:])


def build_builder_order(lanes_data):
    """Enabled lanes in builder_order, or None when lanes.json gave no usable order."""
    if not isinstance(lanes_data, dict) or not isinstance(lanes_data.get("builder_order"), list):
        return None
    lanes = lanes_data.get("lanes")
    enabled = set()
    if isinstance(lanes, list):
        enabled = {x["lane"] for x in lanes
                   if isinstance(x, dict) and isinstance(x.get("lane"), str) and x.get("enabled") is True}
    out, seen = [], set()
    for lane in lanes_data["builder_order"]:
        if isinstance(lane, str) and lane in enabled and lane not in seen:
            seen.add(lane)
            out.append(lane[:CAP])
            if len(out) >= MAX_LANES:
                break
    return out


def build_bench(data, name):
    """Bench summary, or None when there is no bench file or it is not an object."""
    if not isinstance(data, dict) or not name:
        return None
    out = {"file": name[:CAP], "date": _date(name, BENCH_NAME)}
    if _s(data.get("stamp")):
        out["stamp"] = _s(data["stamp"])
    caps = data.get("brief_caps") if isinstance(data.get("brief_caps"), dict) else {}
    scores = data.get("scores")
    lanes = []
    if isinstance(scores, dict):
        for key, row in scores.items():
            if not isinstance(row, dict) or len(lanes) >= MAX_LANES:
                continue
            lane = _s(row.get("lane")) or _s(key)
            if lane is None:
                continue
            lanes.append({"lane": lane, "passes": _n(row.get("passes")), "runs": _n(row.get("runs")),
                          "wall_s": _n(row.get("wall_s")), "cap": _n(caps.get(key))})
    out["lanes"] = lanes
    ret = data.get("retire_candidates")
    if isinstance(ret, list):
        # Copied as text only. Retiring a lane is Sarge's call; nothing is disabled here.
        out["retire_candidates"] = [_s(x) for x in ret[:MAX_LANES] if _s(x) is not None]
    return out


def build_catalog(data, name):
    """Catalog summary, or None when there is no catalog file or it is not an object."""
    if not isinstance(data, dict) or not name:
        return None
    out = {"file": name[:CAP], "date": _date(name, CATALOG_NAME)}
    if _s(data.get("generated_at")):
        out["generated_at"] = _s(data["generated_at"])
    rows, count = [], 0
    providers = data.get("providers")
    for prov in providers if isinstance(providers, list) else []:
        if not isinstance(prov, dict) or not isinstance(prov.get("candidates"), list):
            continue
        pname = _s(prov.get("provider")) or _s(prov.get("slug")) or _s(prov.get("name"))
        for cand in prov["candidates"]:
            if not isinstance(cand, dict) or _s(cand.get("id")) is None:
                continue
            count += 1
            if len(rows) < CATALOG_MAX:
                rows.append({"provider": pname, "model": _s(cand["id"])})
    out["count"] = count
    out["truncated"] = count > len(rows)
    out["candidates"] = rows
    return out
