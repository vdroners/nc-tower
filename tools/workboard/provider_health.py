#!/usr/bin/env python3
"""Aggregate recent run records into provider health data."""

from datetime import datetime, timedelta, timezone


_DETAILS = ("rate_limits", "timeouts", "empty_replies", "bad_tool_calls")
PAID_PROVIDERS = ("claude-p1", "claude-p2", "grok", "codex", "cursor")
CLAUDE_BUILDERS = ("claude", "cc", "ccjob")
_CLI_PROVIDERS = {"grok": "grok", "grokjob": "grok", "supergrok": "grok",
                  "codex": "codex", "codexjob": "codex", "cursor": "cursor", "cursorjob": "cursor"}
_DETAIL_KEYS = {
    "rate_limit": "rate_limits",
    "timeout": "timeouts",
    "empty_reply": "empty_replies",
    "bad_tool_call": "bad_tool_calls",
}


def claude_profile(value):
    if type(value) not in (int, str):
        return None
    value = str(value).lower().removeprefix("p")
    return f"p{value}" if value in ("1", "2") else None


def _provider_id(value):
    if not isinstance(value, str) or not value or value == "chain":
        return None
    return "nvidia-trial" if value == "nvidia" else value


def _provider_key(row):
    model = row.get("model")
    model_prefix = model.split("/", 1)[0] if isinstance(model, str) and "/" in model else None
    provider = _provider_id(model_prefix) or _provider_id(row.get("provider"))
    if provider:
        return provider
    if "chain" not in (model, model_prefix, row.get("provider")):
        return None
    if resolved := _provider_id(row.get("resolved_provider")):
        return resolved
    tokens = row.get("tokens")
    if isinstance(tokens, dict):
        providers = {_provider_id(key) for key, block in tokens.items() if isinstance(block, dict)}
        providers.discard(None)
        providers.discard("unknown")
        if len(providers) == 1:
            return providers.pop()
    return None


def _record_provider(record):
    builder = record.get("builder")
    if builder == "openclaw":
        return _provider_key(record)
    if builder in CLAUDE_BUILDERS:
        profile = claude_profile(record.get("profile")) or claude_profile(record.get("cc_profile"))
        return f"claude-{profile}" if profile else None
    return _CLI_PROVIDERS.get(builder) if isinstance(builder, str) else None


def _detail(record, reason):
    detail = reason.get("detail") if isinstance(reason, dict) else reason
    if detail in ("rate_limit", "rate_limited", "throttled"):
        return "rate_limit"
    if detail in ("provider_timeout", "timeout", "timed_out"):
        return "timeout"
    if isinstance(detail, str) and detail in (*_DETAIL_KEYS, "quota"):
        return detail
    if record.get("status") in ("throttled", "rate_limited"):
        return "rate_limit"
    if record.get("status") in ("timeout", "timed_out"):
        return "timeout"
    return None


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
            if not isinstance(record, dict):
                continue
            provider = _record_provider(record)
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
        category = reason.get("category") if isinstance(reason, dict) else None
        detail = _detail(record, reason)
        is_ok = record.get("status") == "ok" and category != "provider" and detail is None
        if is_ok:
            stats["ok"] += 1
            if provider not in successes or ended_at > successes[provider][0]:
                successes[provider] = (ended_at, record["ended_at"])
        counter = _DETAIL_KEYS.get(detail)
        if counter:
            stats[counter] += 1
        elif detail == "quota" and provider in PAID_PROVIDERS:
            stats["rate_limits"] += 1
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
