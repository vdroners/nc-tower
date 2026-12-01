#!/usr/bin/env python3
"""
Work board route strip: one route dict per build route for the Work header.

Pure module: callers pass already-parsed data and ``now`` (epoch seconds).
It never opens files, never reads the clock, never calls subprocesses or
the network. Run from repo root:
    python3 -m unittest tools/workboard/tests/test_routes.py

A timed reading (cursor pool 24 h, Grok Bot snapshot 6 h, OpenRouter quota
2 h) older than its window is ``stale: true`` and at least ``warn``.
``strip_text`` keeps the stale mark on that segment, including crit.
Slot counts can share the flag when a percent on the same route is stale;
``reason`` names the old reading. An unread count is ``unknown``, never 0.
"""

import re
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

# Reading freshness windows, in seconds. A stamp exactly this old is still fresh.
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

# English names so the PT label does not follow the process locale.
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)

_NUMERIC = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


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
    if isinstance(value, str):
        text = value.strip()
        if not text or not _NUMERIC.fullmatch(text):
            return None
        value = text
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


def _parse_epoch(value):
    """Epoch seconds from a number, numeric string, ISO instant, or naive PT wall time.

    Naive strings are America/Los_Angeles. They are not assumed to be UTC.
    Unreadable values are None. This function does not read the clock.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return _as_float(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _NUMERIC.fullmatch(text):
        return _as_float(text)
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    parsed = None
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        zone = _pacific()
        if zone is None:
            return None
        parsed = parsed.replace(tzinfo=zone)
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def _pt(epoch, with_minutes=False):
    """Format an epoch in Pacific time with an explicit PT label."""
    zone = _pacific()
    if zone is None:
        return "PT zone unavailable"
    try:
        dt = datetime.fromtimestamp(epoch, zone)
    except (OverflowError, OSError, ValueError):
        return "unknown PT"
    weekday = _WEEKDAYS[dt.weekday()]
    month = _MONTHS[dt.month - 1]
    hour12 = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    if with_minutes:
        return "%s %d %s %d:%02d %s PT" % (
            weekday, dt.day, month, hour12, dt.minute, ampm,
        )
    return "%s %d %s %d %s PT" % (weekday, dt.day, month, hour12, ampm)


def _stale(as_of_epoch, now, window):
    """True when the reading is older than its window. Missing or unreadable -> True."""
    stamp = _parse_epoch(as_of_epoch)
    if stamp is None:
        return True
    return (now - stamp) > window


def _reading_text(as_of, stale):
    """As-of text for a reading. A missing stamp is never filled with ``now``."""
    stamp = _parse_epoch(as_of)
    if stamp is None:
        return "as of unknown age (stale)"
    tail = " (stale)" if stale else ""
    return "as of %s%s" % (_pt(stamp), tail)


def _join_reason(reason, extra):
    if not extra:
        return reason
    if not reason:
        return extra
    if extra in reason:
        return reason
    return "%s; %s" % (reason, extra)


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


def _freshness(as_of, now, window):
    stale = _stale(as_of, now, window)
    return stale, _reading_text(as_of, stale)


def _apply_pct(texts, pct, cap_pct, as_of, now, window):
    """Attach one percent reading.

    Slot counts already in ``texts`` stay. The percent fills texts only when
    those counts are absent. Freshness always applies: a stale percent warns
    the route even when the displayed counts came from slots.
    Returns (texts, stale, as_of_text, from_pct).
    """
    stale, as_of_text = _freshness(as_of, now, window)
    from_pct = False
    if pct is not None and texts is None:
        limit = "unknown" if cap_pct is None else "%g%% cap" % cap_pct
        texts = ("%g%%" % pct, limit)
        from_pct = True
    return texts, stale, as_of_text, from_pct


def _cost(cli_cost, key):
    """(cost_text, runs_today) for one cli_cost entry, labelled CLI-reported.

    ``runs_today`` is None when no entry was read, so callers never show a
    fabricated 0 run count (T-a). A stored 0 is a real zero and is kept.
    """
    if not isinstance(cli_cost, dict):
        return "", None
    entry = cli_cost.get(key)
    if not isinstance(entry, dict):
        return "", None
    today = _as_float(entry.get("today"))
    week = _as_float(entry.get("week"))
    runs = _as_int(entry.get("runs_today")) if "runs_today" in entry else None
    parts = ["CLI-reported"]
    if today is not None:
        parts.append("$%.2f today" % today)
    if week is not None:
        parts.append("$%.2f wk" % week)
    if runs is None:
        parts.append("unknown runs")
    else:
        parts.append("%d runs" % runs)
    return ", ".join(parts), runs


def _paid_route(route_id, label, slots_key, cost_key, inp, now):
    slot = _slots(inp.get("slots"), slots_key)
    texts = _slot_texts(slot)
    state = "ok"
    reason = ""
    stale = False
    as_of_text = ""

    if route_id == "claude":
        if "claude_paused_until" in inp and inp.get("claude_paused_until") is not None:
            paused_until = _parse_epoch(inp.get("claude_paused_until"))
            if paused_until is None:
                # Present but unreadable: do not treat that as "not paused".
                state = "unknown"
                reason = "paused-until unreadable"
            elif paused_until > now:
                state = "paused"
                reason = "paused until %s" % _pt(paused_until, with_minutes=True)
    elif route_id == "supergrok":
        snapshot = inp.get("snapshot")
        if isinstance(snapshot, dict):
            pct = _as_float(snapshot.get("supergrok_pct"))
            if pct is not None:
                texts, stale, as_of_text, _from_pct = _apply_pct(
                    texts, pct, None, snapshot.get("as_of_epoch"), now, SNAPSHOT_WINDOW,
                )
    elif route_id == "cursor":
        # Pool is the hand-typed cursor percent (24 h). The snapshot percent
        # (6 h) is the fallback when the pool has no percent. Slot counts,
        # when present, stay in used/limit; a stale percent still warns.
        pool = inp.get("cursor_pool")
        pool = pool if isinstance(pool, dict) else None
        snapshot = inp.get("snapshot")
        snapshot = snapshot if isinstance(snapshot, dict) else None
        pool_pct = _as_float(pool.get("pct")) if pool else None
        pool_reading = pool is not None and ("pct" in pool or "as_of_epoch" in pool)
        snap_pct = _as_float(snapshot.get("cursor_pct")) if snapshot else None
        if pool_reading and pool_pct is not None:
            texts, stale, as_of_text, _from_pct = _apply_pct(
                texts, pool_pct, _as_float(pool.get("cap_pct")),
                pool.get("as_of_epoch"), now, CURSOR_POOL_WINDOW,
            )
        elif snap_pct is not None:
            texts, stale, as_of_text, _from_pct = _apply_pct(
                texts, snap_pct, None, snapshot.get("as_of_epoch"), now, SNAPSHOT_WINDOW,
            )
            if pool_reading:
                reason = "cursor pool pct unreadable; using snapshot"
        elif pool_reading:
            stale = True
            as_of_text = _reading_text(pool.get("as_of_epoch"), True)
            reason = "cursor pool reading incomplete"

    if texts is None and state != "paused":
        state = "unknown"
        reason = reason or "no slot or reading data"

    if stale and state == "ok":
        state = "warn"
    if stale:
        reason = _join_reason(reason, "reading older than its window")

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


def _lane_enabled(lane):
    """True, False, or None when the flag was not a boolean we read."""
    if "enabled" not in lane:
        return None
    flag = lane.get("enabled")
    if flag is True:
        return True
    if flag is False:
        return False
    return None


def _free_route(provider, inp, now):
    label = _OPENROUTER_LABEL if provider == "openrouter" else provider.capitalize()
    lanes = inp.get("lanes")
    lane_list = lanes if isinstance(lanes, list) else []
    mine = [ln for ln in lane_list
            if isinstance(ln, dict) and ln.get("provider") == provider]
    enabled_n = 0
    enabled_unknown = 0
    for ln in mine:
        flag = _lane_enabled(ln)
        if flag is True:
            enabled_n += 1
        elif flag is None:
            enabled_unknown += 1

    lane_day = inp.get("lane_day")
    lane_day = lane_day if isinstance(lane_day, dict) else None
    used = 0
    counted = 0
    for ln in mine:
        lane_id = ln.get("lane")
        if lane_day is not None and isinstance(lane_id, str):
            count = _as_int(lane_day.get(lane_id))
            if count is not None and count >= 0:
                used += count
                counted += 1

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
    cool = _as_int(cooldowns.get(provider))
    if cool is None or cool < 0:
        cool = 0

    state = "ok"
    reasons = []
    stale = False
    as_of_text = ""

    if not mine:
        state = "unknown"
        reasons.append("no lanes for provider")
    else:
        if enabled_unknown:
            reasons.append(
                "enabled unknown for %d/%d lanes" % (enabled_unknown, len(mine))
            )
        else:
            reasons.append("%d/%d lanes enabled" % (enabled_n, len(mine)))
        if day_cap is not None:
            reasons.append("day cap %d" % day_cap)
        if max_concurrent is not None:
            reasons.append("max concurrent %d" % max_concurrent)

    if cool > 0:
        state = "warn"
        reasons.append("cooldown %ds left" % cool)

    used_text = "unknown"
    limit_text = "unknown"
    counts_unread = False
    counts_partial = False
    if mine:
        if day_cap is not None:
            limit_text = str(day_cap)
            if counted == 0:
                # No builds-today counts were read: never claim 0 (T-a).
                used_text = "unknown"
                counts_unread = True
                reasons.append("no builds-today counts read")
            else:
                used_text = "%d/%d" % (used, day_cap)
                if counted < len(mine):
                    counts_partial = True
                    reasons.append("counts for %d/%d lanes" % (counted, len(mine)))
                # Known lanes already at the cap cannot be pulled back under it
                # by an unread lane, so a partial total still reaches crit.
                if used >= day_cap:
                    state = "crit" if state != "unknown" else state
                    reasons.append("day cap reached")
        elif counted == 0:
            used_text = "unknown"
            counts_unread = True
            reasons.append("no builds-today counts read")
        else:
            used_text = "%d today" % used
            if counted < len(mine):
                counts_partial = True
                reasons.append("counts for %d/%d lanes" % (counted, len(mine)))

    figure_from_quota = False
    if provider == "openrouter":
        or_quota = inp.get("or_quota")
        floor = _as_int(prov.get("daily_floor"))
        if isinstance(or_quota, dict):
            at = or_quota.get("at")
            remaining = _as_int(or_quota.get("remaining"))
            limit = _as_int(or_quota.get("limit"))
            quota_missing = False
            if remaining is None:
                quota_missing = True
                reasons.append("quota reading incomplete: no remaining count")
            elif limit is None:
                quota_missing = True
                reasons.append("quota reading incomplete: no limit")
            elif remaining < 0:
                quota_missing = True
                reasons.append("quota reading incomplete: remaining unreadable")
            if remaining is not None and limit is not None and remaining >= 0:
                figure_from_quota = True
                used_text = "%d/%d left" % (remaining, limit)
                limit_text = str(limit)
                if _stale(at, now, OR_QUOTA_WINDOW):
                    stale = True
                as_of_text = _reading_text(at, stale)
                if remaining <= 0:
                    state = "crit"
                    reasons.append("quota exhausted")
                elif floor is not None and remaining <= floor:
                    if state != "crit":
                        state = "warn"
                    reasons.append("at/below daily floor %d" % floor)
            if quota_missing and state == "ok":
                # A reading we never took is not "ok" (T-a/E14).
                state = "unknown"
        else:
            reasons.append("no quota reading")
            if state == "ok":
                state = "unknown"

    # Lane totals are the figure only when quota did not replace them.
    # An unread total must not stay "ok" (E15). OpenRouter without a quota
    # reading stays unknown above, even if lane counts exist.
    if not figure_from_quota:
        if counts_unread and state == "ok":
            state = "unknown"
        elif counts_partial and state == "ok":
            state = "warn"

    if stale and state == "ok":
        state = "warn"
    if stale:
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
    limit = route.get("limit_text")
    if state == "paused":
        return "%s paused" % label
    if state == "unknown":
        # Unknown wins over a bare number. Stale still has to stay visible.
        text = "%s unknown" % label
        if route.get("stale"):
            text += " [stale]"
        return text
    used_seg = used
    if (
        route.get("kind") == "paid"
        and isinstance(used, str) and used.isdigit()
        and isinstance(limit, str) and limit.isdigit()
    ):
        # 'SuperGrok 3/20'. Free routes already fold their limit into used_text.
        used_seg = "%s/%s" % (used, limit)
    text = "%s %s" % (label, used_seg) if used_seg else label
    marks = []
    if state == "crit":
        marks.append("crit")
    elif state == "warn":
        marks.append("warn")
    if route.get("stale"):
        # A stale figure is never an unqualified current value (E14/E17).
        marks.append("stale")
    if marks:
        text += " [%s]" % "/".join(marks)
    return text


def strip_text(routes):
    """One compact phone line, e.g. 'SuperGrok 3/20 · Cursor 1/5 · ...'."""
    if not isinstance(routes, list):
        return ""
    return " \u00b7 ".join(_segment(r) for r in routes if isinstance(r, dict))
