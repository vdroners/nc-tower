"""Work board loader and sanitizer for NC Tower sidecar.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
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
    return type(v) in (int, float)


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
        "verdict", "title", "why", "run_id", "usage", "version", "family", "effort", "account"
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
    return out


def _sanitize_str_fields(obj: dict[str, Any], keys: tuple[str, ...], limit: int = 200) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in keys:
        if key in obj:
            v = _sanitize_nullable_str(obj[key], key)
            if v is not _DROP:
                out[key] = v[:limit] if v is not None else None
    return out


def _sanitize_count_map(v: Any) -> dict[str, int]:
    if not isinstance(v, dict):
        return {}
    return {str(k)[:40]: n for k, n in list(v.items())[:40] if _is_int(n)}


def _sanitize_pipeline(obj: dict[str, Any]) -> dict[str, Any]:
    """Allowlist for the optional WP-D2 pipeline block. Unknown keys are dropped."""
    out: dict[str, Any] = {}
    counts = obj.get("counts")
    if isinstance(counts, dict):
        out["counts"] = {"total": counts["total"] if _is_int(counts.get("total")) else 0,
                         "by_status": _sanitize_count_map(counts.get("by_status")),
                         "by_builder": _sanitize_count_map(counts.get("by_builder"))}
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

    # pipeline / triage: optional objs (WP-D2). Absent stays absent.
    if "pipeline" in raw and isinstance(raw["pipeline"], dict):
        cleaned["pipeline"] = _sanitize_pipeline(raw["pipeline"])
    if "triage" in raw and isinstance(raw["triage"], dict):
        cleaned["triage"] = _sanitize_triage(raw["triage"])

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