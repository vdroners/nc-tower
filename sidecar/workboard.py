"""Work board loader and sanitizer for NC Tower sidecar.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from datetime import datetime, timezone
from itertools import islice, zip_longest
from pathlib import Path
from typing import Any


# Sentinel for "drop this key" (wrong type for nullable field)
_DROP = object()


def _collect_simple_spans(s: str) -> list[tuple[int, int]]:
    """Collect spans from simple secret patterns (sk-, xai-, gh[po]_, AIza, nvapi-, Bearer)."""
    spans: list[tuple[int, int]] = []
    for pat in SECRET_PATTERNS_SIMPLE:
        for match in pat.finditer(s):
            spans.append((match.start(), match.end()))
    # Also check short keys / joins: prefix at boundary followed by [+/=_-]
    for pat in SHORT_KEY_PREFIX_PATTERNS:
        for match in pat.finditer(s):
            start = match.start()
            end = match.end()
            # If followed by [+/=_-], take the whole following run of [A-Za-z0-9+/=_-]
            while end < len(s) and (s[end].isalnum() or s[end] in '+/=_-'):
                end += 1
            spans.append((start, end))
    # Also check Bearer without space (e.g. BearerFAKE/)
    bearer_pat = re.compile(r"(?i)\bbearer\S*")
    for match in bearer_pat.finditer(s):
        start = match.start()
        end = match.end()
        while end < len(s) and (s[end].isalnum() or s[end] in '+/=_-'):
            end += 1
        spans.append((start, end))
    return spans


def _collect_opaque_spans(s: str) -> list[tuple[int, int]]:
    """Collect spans that opaque patterns would mask, using same logic as replacement functions."""
    spans: list[tuple[int, int]] = []
    for pat, repl_fn in SECRET_PATTERNS_OPAQUE:
        for match in pat.finditer(s):
            run = match.group(0)
            # Check if this match would be masked by calling the replacement function logic
            should_mask = False
            if repl_fn is _mask_opaque_base64ish:
                should_mask = True
            elif repl_fn is _mask_opaque_base64url_upper_digit:
                has_digit = any(c.isdigit() for c in run)
                has_upper = any(c.isupper() for c in run)
                should_mask = has_digit and has_upper
            elif repl_fn is _mask_opaque_base64_plus_slash_or_upper_digit:
                # Path detection: 2+ '/' and NO '+' and NO '=' -> not a secret
                if run.count('/') >= 2 and '+' not in run and '=' not in run:
                    should_mask = False
                elif '+' in run:
                    should_mask = True
                else:
                    has_digit = any(c.isdigit() for c in run)
                    has_upper = any(c.isupper() for c in run)
                    should_mask = has_digit and has_upper
            if should_mask:
                spans.append((match.start(), match.end()))
    return spans


def _merge_spans(spans: list[tuple[int, int]], s: str) -> list[tuple[int, int]]:
    """Merge overlapping or touching spans."""
    if not spans:
        return []
    spans.sort()
    merged = [spans[0]]
    for start, end in spans[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:  # overlap or touch
            merged[-1] = (last_start, max(last_end, end))
        else:
            # Check if gap is only [+/=_-] characters
            gap = s[last_end:start]
            if all(c in '+/=_-' for c in gap):
                merged[-1] = (last_start, end)
            else:
                merged.append((start, end))
    return merged


def _grow_spans(s: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Grow each span over directly adjacent [A-Za-z0-9+/=_-] characters."""
    grown = []
    for start, end in spans:
        # Grow left
        while start > 0 and (s[start - 1].isalnum() or s[start - 1] in '+/=_-'):
            start -= 1
        # Grow right
        while end < len(s) and (s[end].isalnum() or s[end] in '+/=_-'):
            end += 1
        grown.append((start, end))
    return grown


def _apply_masks(s: str, spans: list[tuple[int, int]]) -> str:
    """Replace each span with [MASKED]."""
    if not spans:
        return s
    # Build result by iterating through spans
    result = []
    last_end = 0
    for start, end in spans:
        result.append(s[last_end:start])
        result.append("[MASKED]")
        last_end = end
    result.append(s[last_end:])
    return "".join(result)


def mask_secrets(val: Any, field_name: str | None = None) -> Any:
    if isinstance(val, str):
        # Keep 7-40 char lowercase hex in commit and run_id fields
        if field_name in ("commit", "run_id") and re.fullmatch(r"[0-9a-f]{7,40}", val):
            return val
        s = val
        # URL userinfo: preserve scheme, mask userinfo
        s = URL_USERINFO_PATTERN.sub(r"\1[MASKED]@", s)
        # Collect all secret spans: simple patterns and opaque runs
        spans = _collect_simple_spans(s)
        spans.extend(_collect_opaque_spans(s))
        spans = _merge_spans(spans, s)
        spans = _grow_spans(s, spans)
        s = _apply_masks(s, spans)
        # Cap strings at 300 characters
        if len(s) > 300:
            s = s[:300]
        return s
    if isinstance(val, list):
        # Lists capped at 500 entries
        return [mask_secrets(x, field_name) for x in val[:500]]
    if isinstance(val, dict):
        return {k: mask_secrets(v, k) for k, v in val.items()}
    return val


def _is_int(v: Any) -> bool:
    return type(v) is int


def _is_bool(v: Any) -> bool:
    return type(v) is bool


def _is_num(v: Any) -> bool:
    return _is_int(v) or (type(v) is float and math.isfinite(v))


def _is_num01(v: Any) -> bool:
    return _is_num(v) and 0 <= v <= 1


def _sanitize_str(v: Any, field_name: str | None = None) -> str | None:
    if not isinstance(v, str):
        return None
    return mask_secrets(v, field_name)


def _sanitize_int(v: Any) -> int | None:
    if _is_int(v):
        return v
    return None


def _sanitize_num(v: Any) -> int | float | None:
    if _is_num(v):
        return v
    return None


def _sanitize_num01(v: Any) -> int | float | None:
    if _is_num01(v):
        return v
    return None


def _sanitize_nullable_num01(v: Any) -> int | float | None | object:
    if v is None:
        return None
    result = _sanitize_num01(v)
    if result is None:
        return _DROP
    return result


def _sanitize_bool(v: Any) -> bool | None:
    if _is_bool(v):
        return v
    return None


def _sanitize_nullable_str(v: Any, field_name: str | None = None) -> str | None | object:
    if v is None:
        return None
    result = _sanitize_str(v, field_name)
    if result is None:
        return _DROP
    return result


def _sanitize_nullable_int(v: Any) -> int | None | object:
    if v is None:
        return None
    result = _sanitize_int(v)
    if result is None:
        return _DROP
    return result


def _sanitize_nullable_num(v: Any) -> int | float | None | object:
    if v is None:
        return None
    result = _sanitize_num(v)
    if result is None:
        return _DROP
    return result


def _sanitize_nullable_bool(v: Any) -> bool | None | object:
    if v is None:
        return None
    result = _sanitize_bool(v)
    if result is None:
        return _DROP
    return result


def _sanitize_str_list(v: Any, field_name: str | None = None) -> list[str] | None | object:
    if v is None:
        return None
    if not isinstance(v, list):
        return _DROP
    out = []
    for item in v[:500]:
        if isinstance(item, str):
            out.append(mask_secrets(item, field_name))
    if not out:
        return _DROP
    return out


def _sanitize_str_map(v: Any, field_name: str | None = None) -> dict[str, str] | None | object:
    if v is None:
        return None
    if not isinstance(v, dict):
        return _DROP
    out = {}
    for k, val in list(v.items())[:50]:
        if not isinstance(k, str) or not isinstance(val, str):
            continue
        masked_k = mask_secrets(k, field_name)
        masked_v = mask_secrets(val, field_name)
        # If key changed after masking, drop it
        if masked_k != k:
            continue
        out[masked_k] = masked_v
    return out


def _sanitize_claude_reading(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # five_hour: nullable num01
    if "five_hour" in obj:
        v = _sanitize_nullable_num01(obj["five_hour"])
        if v is not _DROP:
            out["five_hour"] = v
    # seven_day: nullable num01
    if "seven_day" in obj:
        v = _sanitize_nullable_num01(obj["seven_day"])
        if v is not _DROP:
            out["seven_day"] = v
    # resets: str_map
    if "resets" in obj:
        v = _sanitize_str_map(obj["resets"], "resets")
        if v is not _DROP:
            out["resets"] = v
    # age_s: nullable int
    if "age_s" in obj:
        v = _sanitize_nullable_int(obj["age_s"])
        if v is not _DROP:
            out["age_s"] = v
    # read_at: nullable str
    if "read_at" in obj:
        v = _sanitize_nullable_str(obj["read_at"], "read_at")
        if v is not _DROP:
            out["read_at"] = v
    # source: nullable str
    if "source" in obj:
        v = _sanitize_nullable_str(obj["source"], "source")
        if v is not _DROP:
            out["source"] = v
    if (stale := _sanitize_bool(obj.get("stale"))) is not None:
        out["stale"] = stale
    return out


def _sanitize_claude(obj: dict[str, Any]) -> dict[str, Any]:
    out = _sanitize_claude_reading(obj)
    profiles = obj.get("profiles")
    if isinstance(profiles, dict):
        out["profiles"] = {}
        for name in ("p1", "p2"):
            profile = profiles.get(name)
            if not isinstance(profile, dict):
                continue
            reading = _sanitize_claude_reading(profile)
            if (status := _sanitize_str(profile.get("status"), "status")) is not None:
                reading["status"] = status
            if "overage" in profile and (overage := _sanitize_nullable_bool(profile["overage"])) is not _DROP:
                reading["overage"] = overage
            if name == "p1":
                if "hold_until" in profile and (until := _sanitize_nullable_str(profile["hold_until"], "hold_until")) is not _DROP:
                    reading["hold_until"] = until
                if (on_hold := _sanitize_bool(profile.get("on_hold"))) is not None:
                    reading["on_hold"] = on_hold
            out["profiles"][name] = reading
    return out


def _sanitize_slots(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key in ("used", "max", "builders_used", "builders_max", "reviews", "merge_tests",
                "free_lanes_running", "paid_slots_used"):
        value = _sanitize_int(obj.get(key))
        if value is not None and value >= 0:
            out[key] = value
    return out


def _sanitize_pool(obj: dict[str, Any]) -> dict[str, Any] | None:
    pool = obj.get("id")
    if pool not in ("cursor-pool", "composer-trial", "grok-paid-wait"):
        return None
    out = {"id": pool}
    if pool == "cursor-pool":
        pct = obj.get("pct")
        out["pct"] = pct if _is_num(pct) and 0 <= pct <= 100 else None
        if (stale := _sanitize_bool(obj.get("stale"))) is not None:
            out["stale"] = stale
        fields = ("resets",)
    elif pool == "composer-trial":
        for key in ("count", "limit"):
            value = obj.get(key)
            out[key] = value if _is_int(value) and value >= 0 else None
        fields = ()
    else:
        fields = ("reason", "since")
    for key in fields:
        value = obj.get(key)
        out[key] = mask_secrets(value, key)[:200] if isinstance(value, str) else None
    return out


def _sanitize_queue_row(obj: dict[str, Any]) -> dict[str, Any] | None:
    """Waiting-row view: id, title, and state. Every other key is dropped."""
    out: dict[str, Any] = {}
    for key in ("id", "title", "state"):
        if key not in obj:
            continue
        value = _sanitize_str(obj[key], key)
        if value is not None and value.strip():
            out[key] = value
    if "id" not in out:
        return None
    return out


def _sanitize_queue(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # id: str
    if "id" in obj:
        v = _sanitize_str(obj["id"], "id")
        if v is not None:
            out["id"] = v
    # paused: bool
    if "paused" in obj:
        v = _sanitize_bool(obj["paused"])
        if v is not None:
            out["paused"] = v
    # current: nullable str
    if "current" in obj:
        v = _sanitize_nullable_str(obj["current"], "current")
        if v is not _DROP:
            out["current"] = v
    # remaining: nullable int
    if "remaining" in obj:
        v = _sanitize_nullable_int(obj["remaining"])
        if v is not _DROP:
            out["remaining"] = v
    # runner_alive: nullable bool
    if "runner_alive" in obj:
        v = _sanitize_nullable_bool(obj["runner_alive"])
        if v is not _DROP:
            out["runner_alive"] = v
    # first: title or id of the first waiting row
    if "first" in obj:
        v = _sanitize_nullable_str(obj["first"], "first")
        if v is not _DROP:
            out["first"] = v
    # rows: waiting rows (id, title, state). STARTED stays so the UI will not move it.
    if "rows" in obj and isinstance(obj["rows"], list):
        rows = []
        for row in obj["rows"][:500]:
            if not isinstance(row, dict):
                continue
            cleaned = _sanitize_queue_row(row)
            if cleaned is not None:
                rows.append(cleaned)
        out["rows"] = rows
    return out


def _sanitize_attempt(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key in ("kind", "status", "verdict", "reason", "run_id", "started_at", "ended_at"):
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                out[key] = v
    # n: nullable int
    if "n" in obj:
        v = _sanitize_nullable_int(obj["n"])
        if v is not _DROP:
            out["n"] = v
    return out


def _sanitize_checklist(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # label: str
    if "label" in obj:
        v = _sanitize_str(obj["label"], "label")
        if v is not None:
            out["label"] = v
    # state: str
    if "state" in obj:
        v = _sanitize_str(obj["state"], "state")
        if v is not None:
            out["state"] = v
    # commit: nullable str
    if "commit" in obj:
        v = _sanitize_nullable_str(obj["commit"], "commit")
        if v is not _DROP:
            out["commit"] = v
    return out


def _sanitize_item(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # nullable str fields
    for key in (
        "id", "builder", "builder_label", "model", "provider", "branch", "stage",
        "problem", "reason", "percent_kind", "now", "started_at", "queue",
        "verdict", "title", "why", "run_id", "usage", "version", "family", "effort", "account",
        "ended_at", "builder_family", "reviewer_family", "ladder_step"
    ):
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                out[key] = v
    if "profile" in obj and obj["profile"] in (None, "p1", "p2"):
        out["profile"] = obj["profile"]
    if "cost_usd" in obj:
        cost = _sanitize_nullable_num(obj["cost_usd"])
        if cost is None or (cost is not _DROP and 0 <= cost < float("inf")):
            out["cost_usd"] = cost
    if "review_age_s" in obj:
        age = _sanitize_nullable_int(obj["review_age_s"])
        if age is None or (age is not _DROP and age >= 0):
            out["review_age_s"] = age
    if isinstance(obj.get("tokens"), dict):
        out["tokens"] = {}
        for key in ("in", "out"):
            if key in obj["tokens"]:
                count = _sanitize_nullable_int(obj["tokens"][key])
                if count is None or (count is not _DROP and count >= 0):
                    out["tokens"][key] = count
    # percent: nullable num
    if "percent" in obj:
        v = _sanitize_nullable_num(obj["percent"])
        if v is not _DROP:
            out["percent"] = v
    # claimed_unverified: nullable int
    if "claimed_unverified" in obj:
        v = _sanitize_nullable_int(obj["claimed_unverified"])
        if v is not _DROP:
            out["claimed_unverified"] = v
    # elapsed_s: nullable int
    if "elapsed_s" in obj:
        v = _sanitize_nullable_int(obj["elapsed_s"])
        if v is not _DROP:
            out["elapsed_s"] = v
    # last_activity_s: nullable int
    if "last_activity_s" in obj:
        v = _sanitize_nullable_int(obj["last_activity_s"])
        if v is not _DROP:
            out["last_activity_s"] = v
    # superseded: nullable bool (WP-D2, lets the UI auto-collapse)
    if "superseded" in obj:
        v = _sanitize_nullable_bool(obj["superseded"])
        if v is not _DROP:
            out["superseded"] = v
    # housekeeping: real bool only (alf278-c1a); malformed values are dropped
    if _is_bool(obj.get("housekeeping")):
        out["housekeeping"] = obj["housekeeping"]
    # graded: nullable bool
    if "graded" in obj:
        v = _sanitize_nullable_bool(obj["graded"])
        if v is not _DROP:
            out["graded"] = v
    # attempts: list[obj]
    if "attempts" in obj and isinstance(obj["attempts"], list):
        out["attempts"] = [_sanitize_attempt(a) for a in obj["attempts"][:500] if isinstance(a, dict)]
    # checklist: list[obj]
    if "checklist" in obj and isinstance(obj["checklist"], list):
        out["checklist"] = [_sanitize_checklist(c) for c in obj["checklist"][:500] if isinstance(c, dict)]
    return out


def _sanitize_provider(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # id: str
    if "id" in obj:
        v = _sanitize_str(obj["id"], "id")
        if v is not None:
            out["id"] = v
    # runs/ok/rate_limits/timeouts/backoff_s: nullable int
    for key in ("runs", "ok", "rate_limits", "timeouts", "backoff_s"):
        if key in obj:
            v = _sanitize_nullable_int(obj[key])
            if v is not _DROP:
                out[key] = v
    for key in ("last_success", "reset_at", "blocked_reason"):
        if key in obj:
            value = _sanitize_nullable_str(obj[key], key)
            if value is not _DROP:
                out[key] = value[:200] if value is not None else None
    if obj.get("state") in ("green", "amber", "red", "unknown", "stale"):
        out["state"] = obj["state"]
    if (backoff := _sanitize_bool(obj.get("backoff_now"))) is not None:
        out["backoff_now"] = backoff
    return out


def _sanitize_needs_sarge(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # nullable str fields
    for key in (
        "id", "question", "asked_at", "answered_at", "answer", "source",
        "item", "rec", "type", "withdrawn_at", "withdraw_reason", "via"
    ):
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                # Validate type enum if present
                if key == "type" and v is not None and v not in ("ask", "answer", "withdraw"):
                    continue
                # Validate via enum if present
                if key == "via" and v is not None and v not in ("board", "chat"):
                    continue
                out[key] = v
    if obj.get("severity") in ("warn", "error"):
        out["severity"] = obj["severity"]
    for key in ("text", "since"):
        if key in obj:
            value = _sanitize_nullable_str(obj[key], key)
            if value is not _DROP:
                out[key] = value[:200] if value is not None else None
    # option_index: nullable int
    if "option_index" in obj:
        v = _sanitize_nullable_int(obj["option_index"])
        if v is not _DROP:
            out["option_index"] = v
    # options: str_list
    if "options" in obj:
        v = _sanitize_str_list(obj["options"], "options")
        if v is not _DROP:
            out["options"] = v
    return out


def _sanitize_ledger(obj: dict[str, Any]) -> dict[str, Any]:
    out = {}
    # today_usd/week_usd/saved_usd: nullable num
    for key in ("today_usd", "week_usd", "saved_usd"):
        if key in obj:
            v = _sanitize_nullable_num(obj[key])
            if v is not _DROP:
                out[key] = v
    # saved_basis: nullable str
    if "saved_basis" in obj:
        v = _sanitize_nullable_str(obj["saved_basis"], "saved_basis")
        if v is not _DROP:
            out["saved_basis"] = v
    # partial: nullable bool
    if "partial" in obj:
        v = _sanitize_nullable_bool(obj["partial"])
        if v is not _DROP:
            out["partial"] = v
    return out


def _sanitize_freetier_str_list(v: Any, field_name: str) -> list[str] | object:
    """Allowlisted list[str]. Drop a non-list. Cap at 500. Mask each string."""
    if not isinstance(v, list):
        return _DROP
    out: list[str] = []
    for item in v[:500]:
        s = _sanitize_str(item, field_name)
        if s is not None:
            out.append(s)
    return out


def _sanitize_freetier_cooldown(obj: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # id: str
    if "id" in obj:
        v = _sanitize_str(obj["id"], "id")
        if v is not None:
            out["id"] = v
    # remaining_s: nullable int
    if "remaining_s" in obj:
        v = _sanitize_nullable_int(obj["remaining_s"])
        if v is not _DROP:
            out["remaining_s"] = v
    return out


def _sanitize_freetier_lane(obj: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # id, model, provider, family: str
    for key in ("id", "model", "provider", "family"):
        if key in obj:
            v = _sanitize_str(obj[key], key)
            if v is not None:
                out[key] = v
    # trial, enabled: nullable bool
    for key in ("trial", "enabled"):
        if key in obj:
            v = _sanitize_nullable_bool(obj[key])
            if v is not _DROP:
                out[key] = v
    # status, job, kind: nullable str
    for key in ("status", "job", "kind"):
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                out[key] = v
    # day_used, day_cap, built, failed, gate_pass, gate_fix: nullable int
    for key in ("day_used", "day_cap", "built", "failed", "gate_pass", "gate_fix"):
        if key in obj:
            v = _sanitize_nullable_int(obj[key])
            if v is not _DROP:
                out[key] = v
    return out


def _sanitize_freetier_catalog(obj: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # age_s: nullable int
    if "age_s" in obj:
        v = _sanitize_nullable_int(obj["age_s"])
        if v is not _DROP:
            out["age_s"] = v
    # new, dead, disabled, proposed: list[str]
    for key in ("new", "dead", "disabled", "proposed"):
        if key in obj:
            v = _sanitize_freetier_str_list(obj[key], key)
            if v is not _DROP:
                out[key] = v
    return out


def _sanitize_freetier_ref(obj: dict[str, Any]) -> dict[str, Any]:
    """escalations and holds: {id: str, state: nullable str}."""
    out: dict[str, Any] = {}
    if "id" in obj:
        v = _sanitize_str(obj["id"], "id")
        if v is not None:
            out["id"] = v
    if "state" in obj:
        v = _sanitize_nullable_str(obj["state"], "state")
        if v is not _DROP:
            out["state"] = v
    return out


def _sanitize_freetier_digest(obj: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "at" in obj:
        at = _sanitize_str(obj["at"], "at")
        if at is not None:
            out["at"] = at
    if "line" in obj:
        line = _sanitize_nullable_str(obj["line"], "line")
        if line is not _DROP:
            out["line"] = line
    return out


def _sanitize_freetier(obj: dict[str, Any]) -> dict[str, Any]:
    """Allowlist for the optional schema-1 freetier object.

    Every field is optional. Unknown keys are dropped. Wrong types are
    dropped. Lists are capped at 500. Strings use the board secret mask.
    """
    out: dict[str, Any] = {}
    # generated_at: str
    if "generated_at" in obj:
        v = _sanitize_str(obj["generated_at"], "generated_at")
        if v is not None:
            out["generated_at"] = v
    # or_remaining, or_limit, or_floor, paid_slots, paid_max: nullable int
    for key in ("or_remaining", "or_limit", "or_floor", "paid_slots", "paid_max"):
        if key in obj:
            v = _sanitize_nullable_int(obj[key])
            if v is not _DROP:
                out[key] = v
    # paused: nullable bool
    if "paused" in obj:
        v = _sanitize_nullable_bool(obj["paused"])
        if v is not _DROP:
            out["paused"] = v
    # cooldowns: list of {id, remaining_s}
    if "cooldowns" in obj and isinstance(obj["cooldowns"], list):
        out["cooldowns"] = [
            _sanitize_freetier_cooldown(c)
            for c in obj["cooldowns"][:500]
            if isinstance(c, dict)
        ]
    # lanes: list of lane objects
    if "lanes" in obj and isinstance(obj["lanes"], list):
        out["lanes"] = [
            _sanitize_freetier_lane(lane)
            for lane in obj["lanes"][:500]
            if isinstance(lane, dict)
        ]
    # catalog: obj
    if "catalog" in obj and isinstance(obj["catalog"], dict):
        out["catalog"] = _sanitize_freetier_catalog(obj["catalog"])
    # escalations, holds: list of {id, state}
    if "escalations" in obj and isinstance(obj["escalations"], list):
        out["escalations"] = [
            _sanitize_freetier_ref(item)
            for item in obj["escalations"][:500]
            if isinstance(item, dict)
        ]
    if "holds" in obj and isinstance(obj["holds"], list):
        out["holds"] = [
            _sanitize_freetier_ref(item)
            for item in obj["holds"][:500]
            if isinstance(item, dict)
        ]
    if isinstance(obj.get("daemon"), dict):
        daemon = obj["daemon"]
        out["daemon"] = {}
        for key in ("alive", "pid_alive"):
            if key in daemon:
                value = _sanitize_nullable_bool(daemon[key])
                if value is not _DROP:
                    out["daemon"][key] = value
        if "since" in daemon:
            since = _sanitize_nullable_str(daemon["since"], "since")
            if since is not _DROP:
                out["daemon"]["since"] = since
    if isinstance(obj.get("jobtools"), dict):
        out["jobtools"] = {}
        for key in ("wakegate", "pregate", "poll_precheck"):
            tool = obj["jobtools"].get(key)
            if not isinstance(tool, dict):
                continue
            clean = {}
            if "present" in tool:
                present = _sanitize_nullable_bool(tool["present"])
                if present is not _DROP:
                    clean["present"] = present
            if "age_s" in tool:
                age = _sanitize_nullable_int(tool["age_s"])
                if age is None or (age is not _DROP and age >= 0):
                    clean["age_s"] = age
            out["jobtools"][key] = clean
    # digest: {at, line} or null; other types dropped
    if "digest" in obj:
        digest = obj["digest"]
        if digest is None:
            out["digest"] = None
        elif isinstance(digest, dict):
            out["digest"] = _sanitize_freetier_digest(digest)
    _sanitize_blocks(obj, FREETIER_BLOCK_SPECS, out)
    return out


# ---------------------------------------------------------------------------
# WP-D5: allowlist specs for the D1-D4 collector blocks.
#
# A spec is a type tag or a nested structure:
#   "s" str, "ns" nullable str, "i" int, "ni" nullable int, "n" num,
#   "nn" nullable num, "b" bool, "nb" nullable bool,
#   "w" nullable "when" (ISO string or epoch seconds, WT-7), "sl" str list,
#   "im" map of str -> int, "sha" 40-hex git SHA or null,
#   ("e", {values}) enum (anything else is dropped),
#   ("l", spec, cap) list, ("o", {key: spec}) object.
# Unknown keys are dropped; a wrong type drops the key; a bad enum value is
# dropped (never passed through). A new collector field needs a spec entry here.
# ---------------------------------------------------------------------------

_SHA40_RE = re.compile(r"[0-9a-f]{40}")

TESTING_STATES = frozenset({"testing", "probation", "probe_pending", "timeout", "disabled"})
HANDOFF_ACTIONS = frozenset({"wait", "handoff"})
OVERAGE_STATES = frozenset({"never", "off", "on", "expiring"})
ACCOUNT_STATES = frozenset({"ok", "warn", "crit", "idle", "unknown", "green", "amber", "red", "stale"})

_DISTANCE = ("o", {"to_ranked": "ni", "to_timeout": "ni", "to_disabled": "ni"})
_NEXT_RESET = ("o", {"provider": "ns", "until": "w", "remaining_s": "ni", "source": "ns"})

FREETIER_BLOCK_SPECS: dict[str, Any] = {
    "tiers": ("l", ("o", {"lane": "ns", "rank": "ni", "rate": "nn", "passes": "ni", "jobs": "jm",
                          "model": "ns", "enabled": "nb", "status": "ns"}), 500),
    "cascade": ("l", ("o", {"t": "w", "event": "ns", "action": "ns", "lane": "ns", "job": "ns",
                            "kind": "ns", "reset_s": "nn", "source": "ns", "reason": "ns"}), 50),
    "timeouts": ("l", ("o", {"lane": "ns", "until": "w", "remaining_s": "ni", "probe_pending": "nb",
                             "disabled": "nb", "consec_fail": "ni", "last_kind": "ns"}), 500),
    "testing": ("l", ("o", {
        "lane": "ns", "model": "ns", "state": ("e", TESTING_STATES),
        "jobs_done": "ni", "jobs_target": "ni", "passes": "ni", "fails": "ni",
        "distance": _DISTANCE, "probe_pending": "nb", "probe_job": "ns",
        "timeout_until": "w", "consec_fail": "ni", "consec_ok": "ni", "timeouts_in_7d": "ni",
    }), 500),
    "summary": ("o", {
        "active": "ni", "testing": "ni", "timeout": "ni", "next_reset": _NEXT_RESET,
        "top_ranked": ("o", {"lane": "ns", "model": "ns", "rate": "nn"}),
    }),
    "ladder": ("o", {
        "rungs": ("l", ("o", {"lane": "ns", "model": "ns", "rank": "ni", "status": "ns"}), 200),
        "jobs": ("l", ("o", {
            "id": "ns", "lane": "ns",
            "handoffs": ("l", ("o", {"from": "ns", "to": "ns", "action": ("e", HANDOFF_ACTIONS),
                                     "reason": "ns", "t": "w"}), 50),
        }), 100),
    }),
    "resets": ("l", ("o", {"provider": "ns", "model": "ns", "key": "ns", "provider_model": "ns",
                           "kind": "ns", "until": "w", "remaining_s": "ni", "source": "ns"}), 500),
    "queue": ("o", {
        "counts": "im",
        "next": ("l", ("o", {"id": "ns", "state": "ns", "reason": "ns", "lane": "ns"}), 10),
    }),
}

ACCOUNT_SPEC = ("o", {
    "id": "s", "label": "ns", "plan": "ns", "state": ("e", ACCOUNT_STATES),
    "concurrency": ("o", {"used": "ni", "max": "ni"}),
    "windows": ("l", ("o", {"label": "ns", "pct": "nn", "resets_at": "w", "source": "ns", "stale": "nb"}), 10),
    "overage": ("o", {"capable": "nb", "state": ("e", OVERAGE_STATES), "until": "w", "remaining_s": "ni"}),
    "usage": ("o", {"pct": "nn", "jobs": "ni", "tokens": "ni", "overage_usd": "nn"}),
    "cost": ("o", {"today_usd": "nn", "week_usd": "nn", "overage_usd": "nn", "estimate_usd": "nn",
                   "estimate_label": ("e", {"estimate"}), "basis": "ns", "as_of": "ns"}),
    "tokens": ("o", {"in": "ni", "out": "ni", "total": "ni"}),
    "jobs": ("o", {"today": "ni", "ok": "ni", "failed": "ni"}),
})

PUSHDEPLOY_SPEC = ("o", {
    "enabled": "nb", "last_run": "w", "last_run_age_s": "nn", "last_result": "ns",
    # head: full SHA of main (WP-S1 fix R1). 40 lowercase hex or null; else dropped.
    "repos": ("m", ("o", {"ahead": "ni", "head": "sha"}), 20),
    "flags": ("m", "nn", 50),
    "blocked_since": ("m", "nn", 50),
    "log_tail": "sl", "last_backup": "ns",
})

# ALF-28 TU-hook. Additive allowlist so a later GET keeps the blocks collect
# attaches after sanitize_workboard. Unknown shapes are dropped, not invented.
_ROUTE_SPEC = ("o", {
    "id": "s", "label": "s",
    "kind": ("e", {"paid", "free"}),
    "state": ("e", {"ok", "warn", "crit", "unknown", "paused"}),
    "used_text": "ns", "limit_text": "ns", "as_of_text": "ns",
    "stale": "b", "reason": "ns", "cost_text": "ns", "runs_today": "ni",
})
_GRADE_SPEC = ("o", {
    "id": "s", "model": "ns", "provider": "ns", "grade": "ns",
    "success_text": "ns", "verdict_text": "ns", "last_error": "ns",
    "probation": "b", "disabled": "b", "attempts": "ni", "built": "ni",
    "disabled_reason": "ns",
})
_HOLD_JOB_SPEC = ("o", {
    "id": "s", "state": "ns", "title": "ns", "branch": "ns", "repo": "ns",
    "gate_verdict": "ns", "gate_by": "ns", "area": "ns", "updated": "ns",
})
_HOLD_BATCH_SPEC = ("o", {
    "id": "s", "label": "ns", "ready": "b", "ready_n": "ni", "total_n": "ni",
    "progress_text": "ns", "repos": ("l", "ns", 40),
    "jobs": ("l", _HOLD_JOB_SPEC, 200),
})
_REASON_GROUP_SPEC = ("o", {
    "cause": "s", "label": "ns", "count": "ni",
    "jobs": ("l", "ns", 200), "oldest_age_text": "ns", "newest_age_text": "ns",
    "next_step": "ns",
    # Explicit list cap. "sl" is hardcoded at 50 and is the wrong tool here.
    "review_paths": ("l", "ns", 40),
})
_COST_BUCKET_SPEC = ("o", {"cost": "nn", "runs": "ni", "costed_runs": "ni", "wall_s": "ni"})
_CLI_COST_SPEC = ("o", {
    "label": "s", "uncosted_runs": "ni",
    "routes": ("m", ("o", {"today": _COST_BUCKET_SPEC, "week": _COST_BUCKET_SPEC}), 16),
})

TOP_LEVEL_BLOCK_SPECS: dict[str, Any] = {
    "accounts": ("l", ACCOUNT_SPEC, 20),
    "pushdeploy": PUSHDEPLOY_SPEC,
    "routes": ("l", _ROUTE_SPEC, 40),
    "grades": ("l", _GRADE_SPEC, 200),
    "held_batches": ("o", {
        "as_of": "ns",
        "batches": ("l", _HOLD_BATCH_SPEC, 40),
        "ungrouped": ("l", _HOLD_JOB_SPEC, 200),
    }),
    "reason_groups": ("l", _REASON_GROUP_SPEC, 40),
    "cli_cost": _CLI_COST_SPEC,
}

_SIMPLE_SPEC = {
    "s": _sanitize_str, "i": _sanitize_int, "n": _sanitize_num, "b": _sanitize_bool,
}
_NULLABLE_SPEC = {
    "ns": _sanitize_nullable_str, "ni": _sanitize_nullable_int,
    "nn": _sanitize_nullable_num, "nb": _sanitize_nullable_bool,
}


def _san_spec(spec: Any, v: Any, key: str | None = None) -> Any:
    """Apply one spec to one value. Returns _DROP when the value does not fit."""
    if isinstance(spec, str):
        if spec in _SIMPLE_SPEC:
            fn = _SIMPLE_SPEC[spec]
            out = fn(v, key) if spec == "s" else fn(v)
            return _DROP if out is None else out
        if spec in _NULLABLE_SPEC:
            fn = _NULLABLE_SPEC[spec]
            return fn(v, key) if spec == "ns" else fn(v)
        if spec == "w":  # ISO string or epoch seconds
            if v is None or _is_num(v):
                return v
            return _sanitize_nullable_str(v, key)
        if spec == "jm":  # int count, or a short list of pass/fail flags
            if v is None or _is_int(v):
                return v
            if isinstance(v, list):
                return [x if (_is_bool(x) or _is_int(x)) else mask_secrets(x, key)
                        for x in v[:20] if _is_bool(x) or _is_int(x) or isinstance(x, str)]
            return _DROP
        if spec == "sl":
            if not isinstance(v, list):
                return _DROP
            return [mask_secrets(x, key) for x in v[:50] if isinstance(x, str)]
        if spec == "sha":  # git object name: 40 lowercase hex, or null
            if v is None:
                return None
            if isinstance(v, str) and _SHA40_RE.fullmatch(v):
                return v
            return _DROP
        if spec == "im":
            if not isinstance(v, dict):
                return _DROP
            return {mask_secrets(k, key): n for k, n in list(v.items())[:50]
                    if isinstance(k, str) and _is_int(n) and mask_secrets(k, key) == k}
        return _DROP
    kind = spec[0]
    if kind == "e":
        return v if isinstance(v, str) and v in spec[1] else _DROP
    if kind == "l":
        if not isinstance(v, list):
            return _DROP
        out_list = []
        for row in v[: spec[2]]:
            cleaned = _san_spec(spec[1], row, key)
            if cleaned is not _DROP:
                out_list.append(cleaned)
        return out_list
    if kind == "m":  # map of short str -> spec
        if not isinstance(v, dict):
            return _DROP
        out_map: dict[str, Any] = {}
        for k, item in list(v.items())[: spec[2]]:
            if not isinstance(k, str) or mask_secrets(k, key) != k:
                continue
            cleaned = _san_spec(spec[1], item, key)
            if cleaned is not _DROP:
                out_map[k[:60]] = cleaned
        return out_map
    if kind == "o":
        if not isinstance(v, dict):
            return _DROP
        out_obj: dict[str, Any] = {}
        for field, sub in spec[1].items():
            if field in v:
                cleaned = _san_spec(sub, v[field], field)
                if cleaned is not _DROP:
                    out_obj[field] = cleaned
        return out_obj
    return _DROP


_FH_LANE_STR = ("lane", "provider", "model", "disabled_reason", "role", "cooldown_until", "last_success",
                "model_origin", "switch_skip", "brief_cap_source")
_FH_LANE_NUM = ("used_today", "limit_today", "provider_used_today", "provider_limit_today", "brief_cap")
_FH_STAMP_STR = ("profile", "status", "source", "seen")
_FH_STAMP_NUM = ("util_5h", "weekly", "age_min")
_FH_AUTO_STR = ("reason", "checked")
_FH_AUTO_NUM = ("rate", "n", "landed", "on_at", "off_below", "min_n")


def _fh_pick(obj: dict[str, Any], strs: tuple[str, ...], nums: tuple[str, ...], bools: tuple[str, ...]) -> dict[str, Any]:
    out = _sanitize_str_fields(obj, strs, 140)
    for key in nums:
        if key in obj:
            v = _sanitize_nullable_num(obj[key])
            if v is not _DROP:
                out[key] = v
    for key in bools:
        if key in obj:
            v = _sanitize_nullable_bool(obj[key])
            if v is not _DROP:
                out[key] = v
    return out


def _sanitize_free_health(raw: dict[str, Any]) -> dict[str, Any]:
    """TFS-1 allowlist for board.free_health. Unknown keys are dropped."""
    out = _sanitize_str_fields(raw, ("generated", "day"), 140)
    v = _sanitize_num(raw.get("generated_epoch"))
    if v is not None:
        out["generated_epoch"] = v
    if isinstance(raw.get("switches"), dict):
        out["switches"] = _fh_pick(raw["switches"], (), (), ("skip_training_hosts", "allow_chinese_models"))
    if isinstance(raw.get("auto_split"), dict):
        out["auto_split"] = _fh_pick(raw["auto_split"], _FH_AUTO_STR, _FH_AUTO_NUM, ("enabled", "master"))
    if isinstance(raw.get("retire_candidates"), list):
        out["retire_candidates"] = [
            (_sanitize_str(x, "retire")[:140] if isinstance(x, str) else
             _fh_pick(x, ("lane", "model", "reason"), ("n", "rate"), ()))
            for x in raw["retire_candidates"][:200] if isinstance(x, (str, dict))]
    if isinstance(raw.get("claude_stamps"), list):
        out["claude_stamps"] = [_fh_pick(x, _FH_STAMP_STR, _FH_STAMP_NUM, ("overage", "stale"))
                                for x in raw["claude_stamps"][:10] if isinstance(x, dict)]
    if isinstance(raw.get("lanes"), list):
        lanes = []
        for x in raw["lanes"][:200]:
            if not isinstance(x, dict):
                continue
            row = _fh_pick(x, _FH_LANE_STR, _FH_LANE_NUM, ("enabled", "timeout_disabled"))
            t = x.get("trains_on_prompts")
            if isinstance(t, bool):
                row["trains_on_prompts"] = t
            elif isinstance(t, str):
                row["trains_on_prompts"] = _sanitize_str(t, "trains_on_prompts")[:140]
            if "hold" in x:
                row["hold"] = _fh_pick(x["hold"], ("kind", "until", "reason"), (), ()) if isinstance(x["hold"], dict) else None
            lanes.append(row)
        out["lanes"] = lanes
    _sanitize_free_reports(raw, out)
    return out


def _fh_str_list(raw: Any, cap: int) -> list[str]:
    return [_sanitize_str(x, "free_health")[:140] for x in raw[:cap] if isinstance(x, str)]


def _sanitize_free_reports(raw: dict[str, Any], out: dict[str, Any]) -> None:
    """TFS-4 allowlist: builder_order, bench, catalog. bench/catalog None stays None (no reading)."""
    if "builder_order" in raw:
        bo = raw["builder_order"]
        out["builder_order"] = _fh_str_list(bo, 200) if isinstance(bo, list) else None
    if "bench" in raw:
        b = raw["bench"]
        if isinstance(b, dict):
            bench = _fh_pick(b, ("file", "date", "stamp"), (), ())
            if isinstance(b.get("lanes"), list):
                bench["lanes"] = [_fh_pick(x, ("lane",), ("passes", "runs", "wall_s", "cap"), ())
                                  for x in b["lanes"][:200] if isinstance(x, dict)]
            if isinstance(b.get("retire_candidates"), list):
                bench["retire_candidates"] = _fh_str_list(b["retire_candidates"], 200)
            out["bench"] = bench
        else:
            out["bench"] = None
    if "catalog" in raw:
        c = raw["catalog"]
        if isinstance(c, dict):
            cat = _fh_pick(c, ("file", "date", "generated_at"), ("count",), ("truncated",))
            if isinstance(c.get("candidates"), list):
                cat["candidates"] = [_fh_pick(x, ("provider", "model"), (), ())
                                     for x in c["candidates"][:30] if isinstance(x, dict)]
            out["catalog"] = cat
        else:
            out["catalog"] = None


def _sanitize_blocks(raw: dict[str, Any], specs: dict[str, Any], out: dict[str, Any]) -> None:
    for name, spec in specs.items():
        if name in raw:
            cleaned = _san_spec(spec, raw[name], name)
            if cleaned is not _DROP:
                out[name] = cleaned


def _sanitize_str_fields(obj: dict[str, Any], keys: tuple[str, ...], limit: int = 200) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in keys:
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                out[key] = v[:limit] if v is not None else None
    return out


def _sanitize_count_map(v: Any, field_name: str) -> dict[str, int]:
    if not isinstance(v, dict):
        return {}
    return {
        k[:40]: n for k, n in list(v.items())[:40]
        if isinstance(k, str) and _is_int(n) and mask_secrets(k, field_name) == k
    }


def _sanitize_pipeline(obj: dict[str, Any]) -> dict[str, Any]:
    """Allowlist for the optional WP-D2 pipeline block. Unknown keys are dropped."""
    out: dict[str, Any] = {}
    counts = obj.get("counts")
    if isinstance(counts, dict):
        clean_counts = {
            "by_status": _sanitize_count_map(counts.get("by_status"), "by_status"),
            "by_builder": _sanitize_count_map(counts.get("by_builder"), "by_builder"),
        }
        total = counts.get("total")
        if _is_int(total) and total >= 0:
            clean_counts["total"] = total
        out["counts"] = clean_counts
    if isinstance(obj.get("in_flight"), list):
        out["in_flight"] = [_sanitize_str_fields(r, ("id", "kind", "builder", "model", "next"), 80)
                            for r in obj["in_flight"][:100] if isinstance(r, dict)]
    if isinstance(obj.get("items"), list):
        items = []
        for r in obj["items"][:100]:
            if not isinstance(r, dict):
                continue
            row = _sanitize_str_fields(r, ("id", "status", "type", "builder", "builder_family", "model",
                                           "reviewer", "reviewer_family", "verdict", "verdict_at", "ended_at"), 80)
            if isinstance(r.get("superseded"), bool):
                row["superseded"] = r["superseded"]
            if _is_int(r.get("step")):
                row["step"] = r["step"]
            elif isinstance(r.get("step"), str):
                row["step"] = _sanitize_str(r["step"], "step")
            items.append(row)
        out["items"] = items
    return out


def _sanitize_triage(obj: dict[str, Any]) -> dict[str, Any]:
    """Allowlist for the optional WP-D2 triage block (flags + digest rows)."""
    out: dict[str, Any] = {}
    if isinstance(obj.get("flags"), list):
        out["flags"] = [_sanitize_str_fields(r, ("kind", "id", "since", "reason"))
                        for r in obj["flags"][:50] if isinstance(r, dict)]
    if isinstance(obj.get("digest"), list):
        out["digest"] = [_sanitize_str_fields(r, ("ts", "job", "tool", "status", "level", "reason", "next"))
                         for r in obj["digest"][:30] if isinstance(r, dict)]
    return out


# TFS-15. board.dispatch field allowlist. Caps follow the collector (TFS-13/14).
# A null list stays null ("no reading"). An empty list stays empty ("none").
# This copies fields. It does not grant, land, or read the queue file.
_DISPATCH_COLUMNS = frozenset({"queued", "building", "review", "fix", "merging", "landed", "held"})
_DISPATCH_SLICE_CAP = 300
_DISPATCH_LANDED_CAP = 50
_DISPATCH_LIST_CAP = 100


def _d_put_str(out: dict[str, Any], src: dict[str, Any], key: str, cap: int) -> None:
    """Keep a string the allowlist names. None stays None. Mask, then cut."""
    if key not in src:
        return
    v = _sanitize_nullable_str(src[key], key)
    if v is _DROP:
        return
    out[key] = None if v is None else v[:cap]


def _d_put_int(out: dict[str, Any], src: dict[str, Any], key: str) -> None:
    if key not in src:
        return
    v = src[key]
    if v is None or _is_int(v):
        out[key] = v


def _d_put_bool(out: dict[str, Any], src: dict[str, Any], key: str) -> None:
    if key not in src:
        return
    v = _sanitize_nullable_bool(src[key])
    if v is not _DROP:
        out[key] = v


def _d_obj(src: Any, fill) -> Any:
    """None stays None. Any other non-object is dropped. An empty object is dropped."""
    if src is None:
        return None
    if not isinstance(src, dict):
        return _DROP
    out: dict[str, Any] = {}
    fill(out, src)
    return out if out else _DROP


def _d_fill_inputs(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_bool(out, src, "chains")
    _d_put_bool(out, src, "tick_state")
    _d_put_bool(out, src, "held")


def _d_fill_step(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "name", 20)
    _d_put_str(out, src, "label", 40)
    _d_put_int(out, src, "round")


def _d_fill_waiting(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "kind", 40)
    _d_put_str(out, src, "text", 140)


def _d_fill_land(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "state", 40)
    _d_put_bool(out, src, "allow_sensitive_land")
    _d_put_str(out, src, "allow_sensitive_land_by", 80)
    _d_put_str(out, src, "requires", 120)
    _d_put_str(out, src, "push_policy", 20)


def _d_fill_rescue(out: dict[str, Any], src: dict[str, Any]) -> None:
    # Collector writes the rescue time as "at". "time" is accepted too.
    _d_put_str(out, src, "id", 80)
    _d_put_str(out, src, "at", 32)
    _d_put_str(out, src, "time", 32)
    _d_put_str(out, src, "why", 120)


def _d_fill_pos(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_int(out, src, "pos")
    _d_put_int(out, src, "of")
    _d_put_str(out, src, "lane", 40)
    _d_put_str(out, src, "role", 40)


def _d_fill_need(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "id", 100)
    _d_put_str(out, src, "kind", 40)
    _d_put_str(out, src, "slice", 80)
    _d_put_str(out, src, "branch", 80)
    _d_put_str(out, src, "repo", 60)
    _d_put_str(out, src, "since", 32)
    _d_put_str(out, src, "detail", 160)


def _d_fill_landed_item(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "slice", 80)
    _d_put_str(out, src, "outcome", 40)
    _d_put_str(out, src, "branch", 80)
    _d_put_str(out, src, "repo", 60)
    _d_put_str(out, src, "commit", 40)
    _d_put_str(out, src, "ts", 32)
    _d_put_str(out, src, "note", 120)


def _d_fill_alert(out: dict[str, Any], src: dict[str, Any]) -> None:
    _d_put_str(out, src, "id", 100)
    _d_put_str(out, src, "kind", 40)
    _d_put_str(out, src, "severity", 40)
    _d_put_str(out, src, "slice", 80)
    _d_put_str(out, src, "ts", 32)
    _d_put_str(out, src, "text", 160)


def _d_put_obj(out: dict[str, Any], src: dict[str, Any], key: str, fill) -> None:
    if key not in src:
        return
    cleaned = _d_obj(src[key], fill)
    if cleaned is not _DROP:
        out[key] = cleaned


def _sanitize_dispatch_slice(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    _d_put_str(out, row, "id", 80)
    column = row.get("column")
    if isinstance(column, str) and column in _DISPATCH_COLUMNS:
        out["column"] = column
    _d_put_obj(out, row, "step", _d_fill_step)
    _d_put_int(out, row, "round")
    _d_put_obj(out, row, "waiting", _d_fill_waiting)
    _d_put_str(out, row, "priority", 40)
    _d_put_str(out, row, "repo", 60)
    _d_put_str(out, row, "branch", 80)
    _d_put_str(out, row, "chain", 60)
    _d_put_obj(out, row, "land", _d_fill_land)
    _d_put_obj(out, row, "free_rescue", _d_fill_rescue)
    _d_put_bool(out, row, "self_review")
    _d_put_obj(out, row, "queue_pos", _d_fill_pos)
    return out


def _dispatch_items(items: list[Any], fill, cap: int) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for row in items[:cap]:
        if not isinstance(row, dict):
            continue
        cleaned: dict[str, Any] = {}
        fill(cleaned, row)
        if cleaned:
            kept.append(cleaned)
    return kept


def _dispatch_reading(value: Any, fill, cap: int) -> Any:
    """needs_sarge / landed / alerts. items null stays null. Over-cap marks truncated."""
    if value is None:
        return None
    if not isinstance(value, dict):
        return _DROP
    out: dict[str, Any] = {}
    _d_put_bool(out, value, "read")
    if "items" in value:
        items = value["items"]
        if items is None:
            out["items"] = None
        elif isinstance(items, list):
            out["items"] = _dispatch_items(items, fill, cap)
            if len(items) > cap:
                out["truncated"] = True
    if "truncated" not in out:
        _d_put_bool(out, value, "truncated")
    if "count" in value and _is_int(value["count"]) and value["count"] >= 0:
        out["count"] = value["count"]
    return out


def _sanitize_dispatch(raw: Any) -> Any:
    """Allowlist for board.dispatch. Unknown keys are dropped, never forwarded."""
    if not isinstance(raw, dict):
        return _DROP
    out: dict[str, Any] = {}
    if "schema" in raw and _is_int(raw["schema"]):
        out["schema"] = raw["schema"]
    _d_put_int(out, raw, "read_at")
    _d_put_int(out, raw, "queue_mtime")
    _d_put_bool(out, raw, "read")
    if "count" in raw and _is_int(raw["count"]) and raw["count"] >= 0:
        out["count"] = raw["count"]
    _d_put_bool(out, raw, "truncated")
    _d_put_obj(out, raw, "inputs", _d_fill_inputs)
    if "slices" in raw:
        slices = raw["slices"]
        if slices is None:
            out["slices"] = None
        elif isinstance(slices, list):
            out["slices"] = [row for row in
                             (_sanitize_dispatch_slice(item) for item in slices[:_DISPATCH_SLICE_CAP]
                              if isinstance(item, dict)) if row]
            if len(slices) > _DISPATCH_SLICE_CAP:
                out["truncated"] = True
    for name, fill, cap in (
        ("needs_sarge", _d_fill_need, _DISPATCH_LIST_CAP),
        ("landed", _d_fill_landed_item, _DISPATCH_LANDED_CAP),
        ("alerts", _d_fill_alert, _DISPATCH_LIST_CAP),
    ):
        if name in raw:
            cleaned = _dispatch_reading(raw[name], fill, cap)
            if cleaned is not _DROP:
                out[name] = cleaned
    return out


def _sanitize_stage_counts(raw: Any) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    if not isinstance(raw, dict):
        return out
    for stage, row in list(raw.items())[:50]:
        if not isinstance(stage, str) or not stage or len(stage) > 40 or not isinstance(row, dict):
            continue
        real, hk = row.get("real"), row.get("housekeeping")
        if _is_int(real) and _is_int(hk) and real >= 0 and hk >= 0:
            out[stage] = {"real": real, "housekeeping": hk}
    return out


def sanitize_workboard(raw: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}

    # schema: must be exactly int == 1 (validated in load_workboard)
    if "schema" in raw and _is_int(raw["schema"]):
        cleaned["schema"] = raw["schema"]

    # generated_at: str
    if "generated_at" in raw:
        v = _sanitize_str(raw["generated_at"], "generated_at")
        if v is not None:
            cleaned["generated_at"] = v

    # collector: str
    if "collector" in raw:
        v = _sanitize_str(raw["collector"], "collector")
        if v is not None:
            cleaned["collector"] = v

    # claude: obj
    if "claude" in raw and isinstance(raw["claude"], dict):
        cleaned["claude"] = _sanitize_claude(raw["claude"])

    # slots: obj
    if "slots" in raw and isinstance(raw["slots"], dict):
        cleaned["slots"] = _sanitize_slots(raw["slots"])

    # queues: list[obj]
    if "queues" in raw and isinstance(raw["queues"], list):
        cleaned["queues"] = [_sanitize_queue(q) for q in raw["queues"][:500] if isinstance(q, dict)]

    if "pools" in raw and isinstance(raw["pools"], list):
        cleaned["pools"] = [pool for row in raw["pools"][:20]
                            if isinstance(row, dict) and (pool := _sanitize_pool(row)) is not None]

    # items: list[obj]
    if "items" in raw and isinstance(raw["items"], list):
        cleaned["items"] = [_sanitize_item(i) for i in raw["items"][:500] if isinstance(i, dict)]

    # stage_counts: {stage: {real, housekeeping}} (alf278-c1a)
    if isinstance(raw.get("stage_counts"), dict):
        cleaned["stage_counts"] = _sanitize_stage_counts(raw["stage_counts"])

    # providers: list[obj]
    if "providers" in raw and isinstance(raw["providers"], list):
        cleaned["providers"] = [_sanitize_provider(p) for p in raw["providers"][:500] if isinstance(p, dict)]

    # needs_sarge: list[obj]
    if "needs_sarge" in raw and isinstance(raw["needs_sarge"], list):
        cleaned["needs_sarge"] = [_sanitize_needs_sarge(n) for n in raw["needs_sarge"][:500] if isinstance(n, dict)]

    # ledger: obj
    if "ledger" in raw and isinstance(raw["ledger"], dict):
        cleaned["ledger"] = _sanitize_ledger(raw["ledger"])

    # freetier: optional obj. Schema stays 1. Unknown keys are dropped.
    if "freetier" in raw and isinstance(raw["freetier"], dict):
        cleaned["freetier"] = _sanitize_freetier(raw["freetier"])

    # free_health (TFS-1): optional obj. Unknown keys are dropped.
    if isinstance(raw.get("free_health"), dict):
        cleaned["free_health"] = _sanitize_free_health(raw["free_health"])

    # WP-D3/D2/D4 blocks: accounts, pipeline, triage, pushdeploy (all optional).
    _sanitize_blocks(raw, TOP_LEVEL_BLOCK_SPECS, cleaned)
    # pipeline/triage follow the D2 collector shape (counts.total, in_flight, items, digest rows).
    if isinstance(raw.get("pipeline"), dict):
        cleaned["pipeline"] = _sanitize_pipeline(raw["pipeline"])
    if isinstance(raw.get("triage"), dict):
        cleaned["triage"] = _sanitize_triage(raw["triage"])

    # TFS-15: board.dispatch reaches the existing GET only through this allowlist.
    if "dispatch" in raw:
        block = _sanitize_dispatch(raw["dispatch"])
        if block is not _DROP:
            cleaned["dispatch"] = block

    return cleaned


# URL userinfo pattern (handled separately to preserve scheme)
URL_USERINFO_PATTERN = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s@]+@")

# Simple secret patterns (direct replacement)
SECRET_PATTERNS_SIMPLE = [
    # sk-... (4+ chars after prefix)
    re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{4,}"),
    # xai-... (4+ chars after prefix)
    re.compile(r"(?<![A-Za-z0-9_-])xai-[A-Za-z0-9_-]{4,}"),
    # ghp_... or gho_... (8+ chars after prefix)
    re.compile(r"(?<![A-Za-z0-9_-])gh[po]_[A-Za-z0-9_]{8,}"),
    # AIza... (20+ chars after prefix)
    re.compile(r"(?<![A-Za-z0-9_-])AIza[A-Za-z0-9_-]{20,}"),
    # nvapi-... (8+ chars after prefix)
    re.compile(r"(?<![A-Za-z0-9_-])nvapi-[A-Za-z0-9_-]{8,}"),
    # Bearer <token> (case-insensitive, token can have odd chars)
    re.compile(r"(?i)bearer\s+\S+"),
]

SHORT_KEY_PREFIX_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{0,3}(?=[+/=_-])"),
    re.compile(r"(?<![A-Za-z0-9_-])xai-[A-Za-z0-9_-]{0,3}(?=[+/=_-])"),
    re.compile(r"(?<![A-Za-z0-9_-])gh[po]_[A-Za-z0-9_]{0,7}(?=[+/=_-])"),
    re.compile(r"(?<![A-Za-z0-9_-])AIza[A-Za-z0-9_-]{0,19}(?=[+/=_-])"),
    re.compile(r"(?<![A-Za-z0-9_-])nvapi-[A-Za-z0-9_-]{0,7}(?=[+/=_-])"),
]

# Opaque run patterns with replacement functions
# Each entry is (pattern, replacement_function) where the function sees only the matched run.


def _mask_opaque_base64_plus_slash_or_upper_digit(match: re.Match) -> str:
    run = match.group(0)
    # Path detection: 2+ '/' and NO '+' and NO '=' -> not a secret, don't mask
    if run.count('/') >= 2 and '+' not in run and '=' not in run:
        return run
    # Mask if run contains '+', OR contains both a digit and an uppercase letter
    # '/' alone does not trigger masking
    if '+' in run:
        return "[MASKED]"
    has_digit = any(c.isdigit() for c in run)
    has_upper = any(c.isupper() for c in run)
    if has_digit and has_upper:
        return "[MASKED]"
    return run


def _mask_opaque_base64url_upper_digit(match: re.Match) -> str:
    run = match.group(0)
    # Mask only if run contains both an uppercase letter and a digit
    has_digit = any(c.isdigit() for c in run)
    has_upper = any(c.isupper() for c in run)
    if has_digit and has_upper:
        return "[MASKED]"
    return run


def _mask_opaque_base64ish(match: re.Match) -> str:
    # Unconditional mask for 32+ alnum += (pattern a)
    return "[MASKED]"


SECRET_PATTERNS_OPAQUE = [
    # (b) 40+ base64 chars: mask if contains + or both digit and uppercase (but not paths with 2+ '/' and no + or =)
    (re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9+/]{40,}={0,2}(?![A-Za-z0-9])"),
     _mask_opaque_base64_plus_slash_or_upper_digit),
    # (c) 32+ base64url chars: mask only if contains both uppercase and digit
    (re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9])"),
     _mask_opaque_base64url_upper_digit),
    # (a) 32+ alnum += (base64-ish) - unconditional
    (re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9+=]{32,}(?![A-Za-z0-9])"),
     _mask_opaque_base64ish),
]


def load_workboard(path: str | Path, state_dir: str | Path | None = None) -> dict[str, Any]:
    p = Path(path)

    # Default state_dir to parent of path
    if state_dir is None:
        state_dir = p.parent

    # Resolve both paths
    try:
        real = p.resolve(strict=False)
        jail = Path(state_dir).resolve(strict=False)
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "unresolvable path"}

    # Jail check: real must be inside jail
    try:
        if not real.is_relative_to(jail):
            return {"ok": False, "error": "invalid", "reason": "path outside state dir"}
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "path outside state dir"}

    # Missing target (after jail check)
    if not real.exists():
        return {
            "ok": False,
            "error": "no_data",
            "reason": "the collector has not written workboard.json yet",
        }

    # Check file size (max 2 MB)
    try:
        if real.stat().st_size > 2 * 1024 * 1024:
            return {"ok": False, "error": "invalid", "reason": "file too large"}
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "cannot stat file"}

    try:
        content = real.read_text(encoding="utf-8")
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "unreadable file"}

    try:
        data = json.loads(content)
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "invalid json"}

    if not isinstance(data, dict):
        return {"ok": False, "error": "invalid", "reason": "not a json object"}

    # Schema must be exactly int == 1
    schema_val = data.get("schema")
    if not _is_int(schema_val) or schema_val != 1:
        return {"ok": False, "error": "invalid", "reason": "unsupported schema"}

    sanitized = sanitize_workboard(data)

    # Calculate age_s: seconds since generated_at, else since file mtime
    now = time.time()
    age_s = None
    gen_at = data.get("generated_at")
    if isinstance(gen_at, str):
        try:
            # Replace trailing Z or z with +00:00
            s = gen_at
            if s.endswith("Z") or s.endswith("z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            # Naive datetime -> treat as UTC
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_s = int(now - dt.timestamp())
        except Exception:
            pass

    if age_s is None:
        try:
            mtime = real.stat().st_mtime
            age_s = int(now - mtime)
        except Exception:
            age_s = 0

    # Handle clock skew / future timestamps
    stale = False
    if age_s < -300:
        stale = True
        age_s = 0
    elif age_s < 0:
        age_s = 0
    elif age_s > 120:
        stale = True

    return {
        "ok": True,
        "data": sanitized,
        "age_s": age_s,
        "stale": stale,
    }


# ---------------------------------------------------------------------------
# WP-D5: sliced views, ETag and 304.
# ---------------------------------------------------------------------------

VIEWS = ("summary", "pipeline", "freeroute", "queue", "ship", "digest", "accounts")
PIPELINE_DEFAULT_LIMIT = 100
PIPELINE_MAX_LIMIT = 500
SUMMARY_MAX_BYTES = 60 * 1024
_RUNNING_STAGES = frozenset({"building", "reviewing", "gating", "merging", "running", "fixing", "testing",
                              "gate", "merge_test", "verifying"})
_WAITING_STAGES = frozenset({"queued", "pending", "waiting", "held", "paid_wait"})
_PROBLEM_STAGE_SET = frozenset({"failed", "fix_needed", "stalled", "orphaned"})
_ITEM_SLIM_DROP = ("attempts", "checklist")
_RETIRED_QUEUE_IDS = frozenset({"fu", "queue", "fu-queue"})
_STAGE_PARAM = re.compile(r"[a-z0-9_.-]{1,40}")  # used with fullmatch: `$` would accept a trailing newline


class ViewError(ValueError):
    """Bad view or view parameter. The HTTP layer maps this to 400."""


def _slim_item(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in _ITEM_SLIM_DROP}


def _pick(src: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: src[k] for k in keys if k in src}


def _freetier_pick(data: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any] | None:
    ft = data.get("freetier")
    if not isinstance(ft, dict):
        return None
    picked = _pick(ft, keys)
    return picked or None


def validate_view_params(view: str | None, params: dict[str, Any]) -> None:
    """Raise ViewError for any key or value outside the whitelist. Needs no board."""
    if view is None:
        if params:
            raise ViewError("params need a view")
        return
    if view not in VIEWS:
        raise ViewError("unknown view")
    allowed = {"stage", "limit", "cursor"} if view == "pipeline" else set()
    for key, value in params.items():
        if key not in allowed or not isinstance(value, str):
            raise ViewError("unknown parameter")
        if key == "stage" and not _STAGE_PARAM.fullmatch(value):
            raise ViewError("bad stage")
        if key in ("limit", "cursor"):
            if not re.fullmatch(r"[0-9]{1,7}", value):
                raise ViewError("bad limit or cursor")
            n = int(value)
            if (key == "limit" and not 1 <= n <= PIPELINE_MAX_LIMIT) or (key == "cursor" and n > 1000000):
                raise ViewError("bad limit or cursor")


_RETIRED_NEEDS_IDS = frozenset({"fu-queue-stopped"})


def _closes_ask(n: dict[str, Any]) -> bool:
    """An answer or withdraw event, or an ask row already carrying its closure."""
    if n.get("type") in ("answer", "withdraw"):
        return True
    if n.get("answer") is not None or n.get("answered_at"):
        return True
    if n.get("withdrawn_at") or n.get("withdraw_reason"):
        return True
    return isinstance(n.get("source"), str) and "withdraw" in n["source"].lower()


def _open_needs_sarge(rows: Any) -> list[dict[str, Any]]:
    """Open asks and alerts only. Closures are resolved by id BEFORE any cap."""
    events = [n for n in rows if isinstance(n, dict)] if isinstance(rows, list) else []
    closed = {str(n["id"]) for n in events if n.get("id") is not None and _closes_ask(n)}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for n in events:
        if n.get("type") not in (None, "ask") or _closes_ask(n):
            continue
        if n.get("type") is None:
            has_ask_fields = any(n.get(key) is not None for key in ("question", "options", "asked_at"))
            has_alert_text = bool((n.get("text") or "").strip())
            if not has_ask_fields and not has_alert_text:
                continue
        nid = None if n.get("id") is None else str(n["id"])
        if nid is not None and (nid in closed or nid in seen or nid in _RETIRED_NEEDS_IDS):
            continue
        if nid is not None:
            seen.add(nid)
        out.append(n)
    return out


def slice_workboard(data: dict[str, Any], view: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """Slice a sanitized board. Raises ViewError on an unknown view or bad param."""
    params = params or {}
    if view not in VIEWS:
        raise ViewError("unknown view")
    out: dict[str, Any] = _pick(data, ("schema", "generated_at", "collector"))
    items = data.get("items") if isinstance(data.get("items"), list) else []

    def put(key: str, value: Any) -> None:
        if value is not None:
            out[key] = value

    if view == "summary":
        for key in ("claude", "slots", "accounts"):
            put(key, data.get(key))
        out["running"] = [_slim_item(i) for i in items if i.get("stage") in _RUNNING_STAGES][:20]
        out["attention"] = [
            _slim_item(i) for i in items
            if i.get("stage") in _PROBLEM_STAGE_SET or i.get("problem") or (i.get("claimed_unverified") or 0) > 0
        ][:20]
        out["needs_sarge"] = _open_needs_sarge(data.get("needs_sarge"))[:10]
        out["item_count"] = len(items)
        tri = data.get("triage")
        if isinstance(tri, dict):
            put("triage", _pick(tri, ("flags",)) or None)
        pd = data.get("pushdeploy")
        if isinstance(pd, dict):
            put("pushdeploy", _pick(pd, ("enabled", "last_run", "last_result", "blocked_since", "repos", "flags")))
        free_next = []
        ft = data.get("freetier")
        if isinstance(ft, dict):
            queue = ft.get("queue")
            if isinstance(queue, dict):
                free_next = queue.get("next", [])
            digest = ft.get("digest")
            if isinstance(digest, dict):
                out["today"] = digest
            if isinstance(ft.get("summary"), dict):
                out["freetier"] = {"summary": ft["summary"]}
        pipe = data.get("pipeline")
        jobadvance = [
            dict(_pick(i, ("id", "builder")), stage=i["status"])
            for i in pipe.get("items", []) if i.get("status") in _WAITING_STAGES
        ] if isinstance(pipe, dict) else []
        waiting = [_slim_item(i) for i in items if i.get("stage") in _WAITING_STAGES]
        next_rows = (row for group in zip_longest(free_next, jobadvance, waiting)
                     for row in group if row is not None)
        out["next"] = list(islice(next_rows, 5))
    elif view == "pipeline":
        stage = params.get("stage") or ""
        if stage and not _STAGE_PARAM.fullmatch(stage):
            raise ViewError("bad stage")
        try:
            limit = int(params.get("limit") or PIPELINE_DEFAULT_LIMIT)
            cursor = int(params.get("cursor") or 0)
        except ValueError as exc:
            raise ViewError("bad limit or cursor") from exc
        if limit < 1 or cursor < 0:
            raise ViewError("bad limit or cursor")
        limit = min(limit, PIPELINE_MAX_LIMIT)
        end = cursor + limit
        rows = [i for i in items if not stage or i.get("stage") == stage]
        out["items"] = rows[cursor:end]
        total = len(rows)
        pipe = data.get("pipeline")
        if isinstance(pipe, dict) and "items" in pipe:
            detail_rows = [i for i in pipe["items"] if not stage or i.get("status") == stage]
            # The shared page starts with board rows, followed by jobadvance rows.
            detail_start = max(0, cursor - total)
            detail_end = max(0, end - total)
            pipe = {**pipe, "items": detail_rows[detail_start:detail_end]}
            total += len(detail_rows)
        put("pipeline", pipe)
        out["total"] = total
        out["next_cursor"] = str(end) if end < total else None
        tri = data.get("triage")
        if isinstance(tri, dict):
            put("triage", _pick(tri, ("flags",)) or None)
    elif view == "freeroute":
        put("freetier", _freetier_pick(data, (
            "generated_at", "tiers", "testing", "ladder", "cascade", "timeouts", "resets", "catalog",
            "or_remaining", "or_limit", "or_floor", "paused", "cooldowns", "summary")))
    elif view == "queue":
        put("queues", [q for q in (data.get("queues") or [])
                       if isinstance(q, dict) and q.get("id") not in _RETIRED_QUEUE_IDS] or None)
        put("pools", data.get("pools"))
        put("freetier", _freetier_pick(data, ("queue", "holds", "escalations")))
        pipe = data.get("pipeline")
        if isinstance(pipe, dict):
            detail = _pick(pipe, ("counts", "in_flight"))
            if "items" in pipe:
                detail["items"] = [i for i in pipe["items"] if i.get("status") in _WAITING_STAGES]
            put("pipeline", detail)
    elif view == "ship":
        put("pushdeploy", data.get("pushdeploy"))
        tri = data.get("triage")
        if isinstance(tri, dict):
            put("triage", _pick(tri, ("flags",)) or None)
    elif view == "digest":
        tri = data.get("triage")
        if isinstance(tri, dict):
            put("triage", _pick(tri, ("digest",)) or None)
        put("freetier", _freetier_pick(data, ("digest",)))
    elif view == "accounts":
        for key in ("accounts", "providers", "pools", "claude", "ledger"):
            put(key, data.get(key))
    return out


def workboard_etag(data: dict[str, Any], stale: bool, view: str, params: dict[str, str]) -> str:
    """Weak ETag from generated_at, the view and its params, and the stale flag.

    age_s is deliberately left out so an unchanged board keeps one tag; the UI
    derives "updated Ns ago" from generated_at. stale is in the tag so the
    stale banner can still flip.
    """
    gen = data.get("generated_at")
    if not isinstance(gen, str):
        gen = hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
    key = json.dumps([gen, view, sorted(params.items()), bool(stale)])
    return 'W/"' + hashlib.sha1(key.encode()).hexdigest()[:20] + '"'


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    bare = etag[2:] if etag.startswith("W/") else etag
    for part in header.split(","):
        part = part.strip()
        if part == "*" or (part[2:] if part.startswith("W/") else part) == bare:
            return True
    return False


def load_workboard_view(
    path: str | Path,
    view: str | None = None,
    params: dict[str, str] | None = None,
    if_none_match: str | None = None,
    state_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any] | None, dict[str, str]]:
    """Return (status, payload, headers). 200, 304 (payload None) or 400.

    view None is the unsliced schema-1 document (Home tile, nav badge); it
    keeps the exact load_workboard shape and gets an ETag too.
    """
    params = dict(params or {})
    try:
        validate_view_params(view, params)
    except ViewError as exc:
        return 400, {"ok": False, "error": "bad_view", "reason": str(exc)}, {}
    res = load_workboard(path, state_dir)
    if not res.get("ok"):
        return 200, res, {}
    try:
        body = res["data"] if view is None else slice_workboard(res["data"], view, params)
    except ViewError as exc:
        return 400, {"ok": False, "error": "bad_view", "reason": str(exc)}, {}
    etag = workboard_etag(res["data"], bool(res.get("stale")), view or "", params if view else {})
    headers = {"ETag": etag}
    if _etag_matches(if_none_match, etag):
        return 304, None, headers
    payload = dict(res)
    payload["data"] = body
    if view is not None:
        payload["view"] = view
    return 200, payload, headers
