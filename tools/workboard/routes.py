#!/usr/bin/env python3
"""
Work board route strip: one route dict per build route for the Work header.

Pure module: callers pass already-parsed data and `now` (epoch seconds).
It never opens files, never reads the clock, never calls subprocesses or
the network. Run from repo root:
    python3 -m unittest tools/workboard/tests/test_routes.py
"""

from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

# Reading freshness windows, in seconds.
CURSOR_POOL_WINDOW = 24 * 3600
SNAPSHOT_WINDOW = 6 * 3600
OR_QUOTA_WINDOW = 2 * 3600

# Free providers, in display order.
FREE_PROVIDERS = (
    "openrouter",
    "nvidia",
    "zai",
    "gemini",
    "groq",
    "sambanova",
    "cloudflare",
)

# Paid routes in display order: (id, label, slots key, cli_cost key).
PAID_ROUTES = (
    ("supergrok", "SuperGrok", "grok", "supergrok"),
    ("cursor", "Cursor", "cursor", "cursor"),
    ("claude", "Claude", "claude", "claude"),
)

_OPENROUTER_LABEL = "OR"


def _pacific():
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo("America/Los_Angeles")
    except Exception:
        return None


def _as_float(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _as_int(value):
    number = _as_float(value)
    if number is None:
        return None
    return int(number)


def _now(now):
    number = _as_float(now)
    return 0.0 if number is None else number


def _pt(epoch, with_minutes=False):
    """Format an epoch in Pacific time with an explicit PT label."""
    zone = _pacific() or timezone.utc
    try:
        dt = datetime.fromtimestamp(epoch, zone)
    except (OverflowError, OSError, ValueError):
        return "unknown PT"
    hour12 = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    if with_minutes:
        return "%s %d %s %d:%02d %s PT" % (
            dt.strftime("%a"), dt.day, dt.strftime("%b"),
            hour12, dt.minute, ampm,
        )
    return "%s %d %s %d %s PT" % (
        dt.strftime("%a"), dt.day, dt.strftime("%b"), hour12, ampm,
    )


def _stale(as_of_epoch, now, window):
    """True when the reading is older than its window. Missing -> True."""
    stamp = _as_float(as_of_epoch)
    if stamp is None:
        return True
    return (now - stamp) > window


def _slots(slots, key):
    if not isinstance(slots, dict):
        return None
    slot = slots.get(key)
    return slot if isinstance(slot, dict) else None


def _slot_texts(slot):
    """(used_text, limit_text) from a {"used": int, "cap": int} slot."""
    if slot is None:
        return None
    used = _as_int(slot.get("used"))
    cap = _as_int(slot.get("cap"))
    if used is None and cap is None:
        return None
    used_text = "unknown" if used is None else str(used)
    limit_text = "unknown" if cap is None else str(cap)
    return used_text, limit_text


def _cost(cli_cost, key):
    """(cost_text, runs_today) for one cli_cost entry, labelled CLI-reported."""
    if not isinstance(cli_cost, dict):
        return "", 0
    entry = cli_cost.get(key)
    if not isinstance(entry, dict):
        return "", 0
    today = _as_float(entry.get("today"))
    week = _as_float(entry.get("week"))
    runs = _as_int(entry.get("runs_today")) or 0
    parts = ["CLI-reported"]
    if today is not None:
        parts.append("$%.2f today" % today)
    if week is not None:
        parts.append("$%.2f wk" % week)
    parts.append("%d runs" % runs)
    return ", ".join(parts), runs


def _paid_route(route_id, label, slots_key, cost_key, inp, now):
    slots = inp.get("slots")
    slot = _slots(slots, slots_key)
    texts = _slot_texts(slot)
    state = "ok"
    reason = ""
    stale = False
    as_of_text = ""

    if route_id == "claude":
        paused_until = _as_float(inp.get("claude_paused_until"))
        if paused_until is not None and paused_until > now:
            state = "paused"
            reason = "paused until %s" % _pt(paused_until, with_minutes=True)
    elif route_id == "supergrok":
        snapshot = inp.get("snapshot")
        if isinstance(snapshot, dict):
            pct = _as_float(snapshot.get("supergrok_pct"))
            as_of = snapshot.get("as_of_epoch")
            if pct is not None:
                if texts is None:
                    texts = ("%g%%" % pct, "unknown")
                if _stale(as_of, now, SNAPSHOT_WINDOW):
                    stale = True
                    as_of_text = "as of %s (stale)" % _pt(_as_float(as_of) or now)
                else:
                    as_of_text = "as of %s" % _pt(_as_float(as_of))
    elif route_id == "cursor":
        pool = inp.get("cursor_pool")
        if isinstance(pool, dict):
            pct = _as_float(pool.get("pct"))
            cap_pct = _as_float(pool.get("cap_pct"))
            as_of = pool.get("as_of_epoch")
            if pct is not None and texts is None:
                limit = "unknown" if cap_pct is None else "%g%% cap" % cap_pct
                texts = ("%g%%" % pct, limit)
            if as_of is not None:
                if _stale(as_of, now, CURSOR_POOL_WINDOW):
                    stale = True
                    as_of_text = "as of %s (stale)" % _pt(_as_float(as_of) or now)
                else:
                    as_of_text = "as of %s" % _pt(_as_float(as_of))

    if texts is None and route_id != "claude":
        state = "unknown"
        reason = reason or "no slot or reading data"
    elif texts is None and not reason:
        state = "unknown"
        reason = "no slot or reading data"

    if stale and state not in ("paused", "unknown"):
        state = "warn"
    if stale and not reason:
        reason = "reading older than its window"

    used_text, limit_text = texts if texts else ("unknown", "unknown")
    cost_text, runs_today = _cost(inp.get("cli_cost"), cost_key)
    return {
        "id": route_id,
        "label": label,
        "kind": "paid",
        "state": state,
        "used_text": used_text,
        "limit_text": limit_text,
        "as_of_text": as_of_text,
        "stale": stale,
        "reason": reason,
        "cost_text": cost_text,
        "runs_today": runs_today,
    }


def _free_route(provider, inp, now):
    label = _OPENROUTER_LABEL if provider == "openrouter" else provider.capitalize()
    lanes = inp.get("lanes")
    lane_list = lanes if isinstance(lanes, list) else []
    mine = [ln for ln in lane_list
            if isinstance(ln, dict) and ln.get("provider") == provider]
    enabled = [ln for ln in mine if ln.get("enabled", True)]

    lane_day = inp.get("lane_day")
    lane_day = lane_day if isinstance(lane_day, dict) else {}
    used = 0
    for ln in mine:
        lane_id = ln.get("lane")
        if isinstance(lane_id, str):
            count = _as_int(lane_day.get(lane_id))
            if count is not None and count > 0:
                used += count

    caps = []
    for ln in mine:
        cap = _as_int(ln.get("max_jobs_per_day"))
        if cap is not None and cap >= 0:
            caps.append(cap)
    day_cap = sum(caps) if caps else None

    providers = inp.get("providers")
    providers = providers if isinstance(providers, dict) else {}
    prov = providers.get(provider)
    prov = prov if isinstance(prov, dict) else {}
    if day_cap is None:
        day_cap = _as_int(prov.get("max_jobs_per_day"))
        if day_cap is not None and day_cap < 0:
            day_cap = None
    max_concurrent = _as_int(prov.get("max_concurrent"))

    cooldowns = inp.get("cooldowns")
    cooldowns = cooldowns if isinstance(cooldowns, dict) else {}
    cool = _as_int(cooldowns.get(provider)) or 0

    state = "ok"
    reasons = []
    stale = False
    as_of_text = ""

    if not mine:
        state = "unknown"
        reasons.append("no lanes for provider")
    else:
        reasons.append("%d/%d lanes enabled" % (len(enabled), len(mine)))
        if day_cap is not None:
            reasons.append("day cap %d" % day_cap)
        if max_concurrent is not None:
            reasons.append("max concurrent %d" % max_concurrent)

    if cool > 0:
        state = "warn"
        reasons.append("cooldown %ds left" % cool)

    used_text = "unknown"
    limit_text = "unknown"
    if mine:
        if day_cap is not None:
            used_text = "%d/%d" % (used, day_cap)
            limit_text = str(day_cap)
            if used >= day_cap:
                state = "crit" if state != "unknown" else state
                reasons.append("day cap reached")
        else:
            used_text = "%d today" % used

    if provider == "openrouter":
        or_quota = inp.get("or_quota")
        floor = _as_int(prov.get("daily_floor"))
        if isinstance(or_quota, dict):
            at = or_quota.get("at")
            remaining = _as_int(or_quota.get("remaining"))
            limit = _as_int(or_quota.get("limit"))
            if remaining is not None and limit is not None:
                used_text = "%d/%d left" % (remaining, limit)
                limit_text = str(limit)
                if _stale(at, now, OR_QUOTA_WINDOW):
                    stale = True
                    as_of_text = "as of %s (stale)" % _pt(_as_float(at) or now)
                else:
                    as_of_text = "as of %s" % _pt(_as_float(at))
                if remaining <= 0:
                    state = "crit"
                    reasons.append("quota exhausted")
                elif floor is not None and remaining <= floor:
                    if state != "crit":
                        state = "warn"
                    reasons.append("at/below daily floor %d" % floor)
            else:
                if state != "unknown":
                    state = "unknown" if not mine else state
                reasons.append("quota reading incomplete")
        else:
            reasons.append("no quota reading")

    if stale and state not in ("unknown",):
        if state == "ok":
            state = "warn"
        reasons.append("reading older than its window")

    cost_text, runs_today = _cost(inp.get("cli_cost"), provider)
    return {
        "id": provider,
        "label": label,
        "kind": "free",
        "state": state,
        "used_text": used_text,
        "limit_text": limit_text,
        "as_of_text": as_of_text,
        "stale": stale,
        "reason": "; ".join(reasons),
        "cost_text": cost_text,
        "runs_today": runs_today,
    }


def build_routes(inp, now):
    """Build the route list: supergrok, cursor, claude, then free providers."""
    inp = inp if isinstance(inp, dict) else {}
    now = _now(now)
    routes = []
    for route_id, label, slots_key, cost_key in PAID_ROUTES:
        routes.append(_paid_route(route_id, label, slots_key, cost_key, inp, now))
    for provider in FREE_PROVIDERS:
        routes.append(_free_route(provider, inp, now))
    return routes


def _segment(route):
    label = route.get("label") or route.get("id") or "?"
    state = route.get("state")
    used = route.get("used_text")
    if state == "paused":
        return "%s paused" % label
    if state == "unknown":
        return "%s unknown" % label
    text = "%s %s" % (label, used) if used else label
    if state == "crit":
        text += " crit"
    elif route.get("stale") and state == "warn":
        text += " (stale)"
    return text


def strip_text(routes):
    """One compact phone line, e.g. 'SuperGrok 3/20 · Cursor 1/5 · ...'."""
    if not isinstance(routes, list):
        return ""
    return " \u00b7 ".join(_segment(r) for r in routes if isinstance(r, dict))
