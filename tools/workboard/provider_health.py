#!/usr/bin/env python3
"""Aggregate recent OpenClaw run records into provider health data."""

from datetime import datetime, timedelta, timezone


_DETAILS = ("rate_limits", "timeouts", "empty_replies", "bad_tool_calls")
_DETAIL_KEYS = {
    "rate_limit": "rate_limits",
    "timeout": "timeouts",
    "empty_reply": "empty_replies",
    "bad_tool_call": "bad_tool_calls",
}


def _provider_key(row):
    model = row.get("model")
    if isinstance(model, str) and "/" in model and model.split("/", 1)[0]:
        return model.split("/", 1)[0]
    provider = row.get("provider")
    return provider if isinstance(provider, str) and provider else None


def _new_stats():
    stats = {"runs": 0, "ok": 0, "last_success": None, "backoff_now": False}
    stats.update({key: 0 for key in _DETAILS})
    return stats


def provider_health(records, outcomes=None, now=None, window_h=24):
    """Return per-provider health for records ending within the time window."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_h)
    health = {}
    newest = {}
    successes = {}

    for record in records or []:
        try:
            if not isinstance(record, dict) or record.get("builder") != "openclaw":
                continue
            provider = _provider_key(record)
            ended_at = datetime.fromisoformat(record["ended_at"])
            if not provider or ended_at.tzinfo is None:
                continue
            if not cutoff <= ended_at <= now:
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

        stats = health.setdefault(provider, _new_stats())
        stats["runs"] += 1
        reason = record.get("reason")
        reason = reason if isinstance(reason, dict) else {}
        detail = reason.get("detail")
        is_ok = record.get("status") == "ok" and reason.get("category") != "provider"
        if is_ok:
            stats["ok"] += 1
            if provider not in successes or ended_at > successes[provider][0]:
                successes[provider] = (ended_at, record["ended_at"])
        counter = _DETAIL_KEYS.get(detail)
        if counter:
            stats[counter] += 1
        if provider not in newest or ended_at >= newest[provider][0]:
            newest[provider] = (ended_at, detail in ("rate_limit", "quota"))

    for outcome in outcomes or []:
        try:
            if not isinstance(outcome, dict):
                continue
            provider = _provider_key(outcome)
            occurred_at = datetime.fromtimestamp(
                float(outcome["occurred_at"]) / 1000, timezone.utc
            )
            if not provider or not cutoff <= occurred_at <= now:
                continue
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        stats = health.setdefault(provider, _new_stats())
        stats["runs"] += 1
        if outcome.get("outcome") == "success":
            stats["ok"] += 1

    for provider, stats in health.items():
        stats["last_success"] = successes.get(provider, (None, None))[1]
        stats["backoff_now"] = newest.get(provider, (None, False))[1]
        ratio = stats["ok"] / stats["runs"]
        stats["state"] = "green" if ratio >= 0.6 else "amber" if ratio >= 0.3 else "red"
        if stats["backoff_now"] and stats["state"] != "amber":
            stats["state"] = "amber"
    return health


def strip(health):
    """Return a provider-sorted, presentation-ready health summary."""
    rows = []
    for provider in sorted(health):
        stats = health[provider]
        label = f"{provider} {stats['ok']}/{stats['runs']} ok"
        extras = []
        for detail, key in (("rate limit", "rate_limits"), ("timeout", "timeouts")):
            count = stats[key]
            if count:
                extras.append(f"{count} {detail}{'' if count == 1 else 's'}")
        if extras:
            label += ", " + ", ".join(extras)
        rows.append({"provider": provider, "state": stats["state"], "label": label})
    return rows
