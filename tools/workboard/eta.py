#!/usr/bin/env python3
"""
Work board collector: honest ETA (plan 4.3 "ETA, honestly").

Pure module: it receives already-parsed commit times, already-parsed stage
history rows and a ``now`` epoch. It never opens files and never reads the
clock itself.

An estimate is only shown when there is evidence:

* at least 2 verified checklist rows with commit times ->
  ``remaining_rows * median minutes per verified row`` for this attempt, plus
* historical medians for the later stages (gate, merge test) from the last 30
  days of this builder's attempts.

It is hidden (``None``) while the job is in rate-limit back-off or stalled, and
queued jobs get a queue position instead.

Run from repo root: python3 -m unittest tools/workboard/tests/test_eta.py
"""

DAY_S = 86400

# Spread around the median minutes per verified row.
_LOW_FACTOR = 0.8
_HIGH_FACTOR = 1.3

# En dash, as the plan's example shows: "est. 25-40 min" style range.
EN_DASH = "\u2013"


def _epoch(value):
    """Return ``value`` when it is a usable epoch number, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def _times(verified_times):
    """Numeric commit epochs, any order, bad values skipped."""
    out = []
    for value in verified_times or []:
        v = _epoch(value)
        if v is not None:
            out.append(v)
    return out


def _median(values):
    """Median of a list of numbers, or None when empty."""
    vals = sorted(values)
    count = len(vals)
    if not count:
        return None
    mid = count // 2
    if count % 2:
        return float(vals[mid])
    return (vals[mid - 1] + vals[mid]) / 2.0


def _round_minutes(value):
    """Round to whole minutes, halves up."""
    return int(value + 0.5)


def build_eta(verified_times, remaining_rows, attempt_started_at=None):
    """Estimate the remaining build time from verified commit times.

    ``verified_times`` holds commit epoch seconds for the already verified
    checklist rows, in any order. Fewer than 2 rows means no evidence, so
    ``None`` is returned.

    Per-row minutes are the gaps between the sorted times; the first gap comes
    from ``attempt_started_at`` when it is given and earlier than the first
    commit. The median ``m`` of those gaps is scaled by
    ``remaining_rows * (0.8 .. 1.3)``, rounded to whole minutes with a floor of
    1 minute.

    Returns ``(low_min, high_min)``, or ``(0, 0)`` when nothing is left.
    """
    try:
        remaining = int(remaining_rows)
    except (TypeError, ValueError):
        return None
    if remaining <= 0:
        return (0, 0)

    times = sorted(_times(verified_times))
    if len(times) < 2:
        return None

    started = _epoch(attempt_started_at)
    gaps = []
    if started is not None and started < times[0]:
        gaps.append((times[0] - started) / 60.0)
    for i in range(len(times) - 1):
        gaps.append((times[i + 1] - times[i]) / 60.0)

    median = _median(gaps)
    if median is None:
        return None

    low = max(1, _round_minutes(remaining * median * _LOW_FACTOR))
    high = max(1, _round_minutes(remaining * median * _HIGH_FACTOR))
    return (low, high)


def stage_median(history, builder, stage, now, days=30):
    """Median minutes a builder's stage took over the last ``days`` days.

    ``history`` rows are ``{"builder", "stage", "started_at", "ended_at"}``
    dicts (epoch seconds), stage being ``"gate"`` or ``"merge_test"``. Only
    rows for this builder+stage whose ``ended_at`` is within ``days`` of
    ``now`` and later than ``started_at`` count. Returns median minutes rounded
    to whole minutes, or ``None`` when there is no usable row.
    """
    now = _epoch(now)
    if now is None:
        return None

    durations = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        if row.get("builder") != builder:
            continue
        if row.get("stage") != stage:
            continue
        started = _epoch(row.get("started_at"))
        ended = _epoch(row.get("ended_at"))
        if started is None or ended is None:
            continue
        if ended <= started:
            continue
        if ended < now - days * DAY_S:
            continue
        durations.append((ended - started) / 60.0)

    median = _median(durations)
    if median is None:
        return None
    return _round_minutes(median)


def eta_text(card, history, now):
    """Human line for one work board card, or None when it should be hidden.

    ``card`` carries already-parsed facts: ``state``, ``builder``,
    ``backoff``, ``stalled``, ``jobs_ahead``, ``verified_times``,
    ``remaining_rows`` and ``attempt_started_at``.

    * queued -> ``after N jobs ahead`` (singular for 1, ``next`` for 0)
    * back-off or stalled -> None
    * building with no evidence -> None
    * building with evidence -> ``est. L-H min to built`` (single number when
      L == H) plus ``, then ~G min gate`` when gate history exists
    """
    card = card or {}
    state = card.get("state")

    # Rate-limit back-off and stalls hide the estimate entirely.
    if card.get("backoff"):
        return None
    if card.get("stalled"):
        return None

    if state == "queued":
        ahead = card.get("jobs_ahead")
        try:
            ahead = int(ahead)
        except (TypeError, ValueError):
            ahead = 0
        if ahead <= 0:
            return "next"
        return "after %d job%s ahead" % (ahead, "" if ahead == 1 else "s")

    if state != "building":
        return None

    build = build_eta(
        card.get("verified_times"),
        card.get("remaining_rows"),
        card.get("attempt_started_at"),
    )
    if build is None:
        return None
    low, high = build
    if low == high:
        text = "est. %d min to built" % low
    else:
        text = "est. %d%s%d min to built" % (low, EN_DASH, high)

    gate = stage_median(history, card.get("builder"), "gate", now)
    if gate is not None:
        text += ", then ~%d min gate" % gate
    return text