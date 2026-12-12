#!/usr/bin/env python3
"""Work board TFS-1: free-lane health block (read only).

Copies ~/claw/freetier/reports/quota-health.json into board["free_health"].
Nothing is invented: a missing file, a non-object file or an unreadable file
returns None and the caller leaves the key off. The two switch booleans are
copied only when they are real booleans. The generated time and epoch are
passed through so the UI can show the age. No prompt text is copied; every
string is capped at 140 characters.

Run from repo root: python3 -m unittest tools/workboard/tests/test_free_health.py
"""

import math

CAP = 140
MAX_ROWS = 200
SWITCH_KEYS = ("skip_training_hosts", "allow_chinese_models")
LANE_STR = ("lane", "provider", "model", "disabled_reason", "role", "cooldown_until",
            "last_success", "model_origin", "switch_skip", "brief_cap_source")
LANE_NUM = ("used_today", "limit_today", "provider_used_today", "provider_limit_today", "brief_cap")
LANE_BOOL = ("enabled", "timeout_disabled")
HOLD_KEYS = ("kind", "until", "reason")
STAMP_STR = ("profile", "status", "source", "seen")
STAMP_NUM = ("util_5h", "weekly", "age_min")
STAMP_BOOL = ("overage", "stale")
AUTO_STR = ("reason", "checked")
AUTO_NUM = ("rate", "n", "landed", "on_at", "off_below", "min_n")
AUTO_BOOL = ("enabled", "master")


def _s(v):
    return v[:CAP] if isinstance(v, str) else None


def _n(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) else None


def _pick(src, strs, nums, bools):
    out = {}
    for k in strs:
        if k in src and (src[k] is None or _s(src[k]) is not None):
            out[k] = _s(src[k])
    for k in nums:
        if k in src and (src[k] is None or _n(src[k]) is not None):
            out[k] = _n(src[k])
    for k in bools:
        if isinstance(src.get(k), bool):
            out[k] = src[k]
    return out


def _lane(row):
    out = _pick(row, LANE_STR, LANE_NUM, LANE_BOOL)
    t = row.get("trains_on_prompts")
    if isinstance(t, bool) or isinstance(t, str):
        out["trains_on_prompts"] = t if isinstance(t, bool) else t[:CAP]
    hold = row.get("hold")
    if isinstance(hold, dict):
        out["hold"] = _pick(hold, HOLD_KEYS, (), ())
    elif "hold" in row:
        out["hold"] = None
    return out


def build_free_health(data):
    """Return the free_health block, or None when data is not an object."""
    if not isinstance(data, dict):
        return None
    out = {}
    for k in ("generated", "day"):
        if _s(data.get(k)) is not None:
            out[k] = _s(data[k])
    if _n(data.get("generated_epoch")) is not None:
        out["generated_epoch"] = data["generated_epoch"]
    sw = data.get("switches")
    if isinstance(sw, dict):
        out["switches"] = {k: sw[k] for k in SWITCH_KEYS if isinstance(sw.get(k), bool)}
    auto = data.get("auto_split")
    if isinstance(auto, dict):
        out["auto_split"] = _pick(auto, AUTO_STR, AUTO_NUM, AUTO_BOOL)
    ret = data.get("retire_candidates")
    if isinstance(ret, list):
        out["retire_candidates"] = [_s(x) if isinstance(x, str) else
                                    _pick(x, ("lane", "model", "reason"), ("n", "rate"), ())
                                    for x in ret[:MAX_ROWS] if isinstance(x, (str, dict))]
    st = data.get("claude_stamps")
    if isinstance(st, list):
        out["claude_stamps"] = [_pick(x, STAMP_STR, STAMP_NUM, STAMP_BOOL) for x in st[:10] if isinstance(x, dict)]
    lanes = data.get("lanes")
    if isinstance(lanes, list):
        out["lanes"] = [_lane(x) for x in lanes[:MAX_ROWS] if isinstance(x, dict)]
    return out
