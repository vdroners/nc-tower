#!/usr/bin/env python3
"""CLI-reported cost per route, from finish notices (Sarge A8).

Pure: callers pass notice text, grade rows, window starts, and
``when_to_epoch``. This module does not open files, spawn processes,
use the network, or read the clock.

``ledger.py`` and ``cost_rollup.py`` roll up run-record ledger rows.
This module does not replace them. It is only the notify-file source:
CLI-reported dollars, run counts, and grade-row wall time per route.
The label on every rollup is ``CLI-reported, not cash``.

Run from the repo root:

    python3 -m unittest tools/workboard/tests/test_cost_cli.py
"""

import re


LABEL = "CLI-reported, not cash"

# Windows are measured from the epochs the caller computed (PT midnights).
# This module does not look up a timezone or the current time.
DAY_S = 86400
WEEK_S = 7 * DAY_S

_BUILDERS = ("cc", "cursor", "grok", "clawjob")
_HEAD = re.compile(
    r"^#\s+(\S+)\s+finished\s+\((cc|cursor|grok|clawjob)\)\s*$"
)
_WHEN = re.compile(r"^-\s+When:\s+(.*?)\s*$")
_STATUS = re.compile(r"^-\s+Status:\s+(.*?)\s*$")
_COST = re.compile(r"^-\s+CLI cost:\s+\$(\d+(?:\.\d+)?)\s*$")
_TURNS = re.compile(r"^-\s+Turns:\s+(\d+|-)\s*$")

# ft-<job>-grok. The job segment may itself contain hyphens.
_FT_GROK = re.compile(r"^ft-.+-grok$")

_ROUTE_ORDER = ("free", "rescue", "gate", "merge", "review", "claude", "other")


def parse_notify(name, text):
    """Parse one finish notice.

    The first non-empty line must be ``# <name> finished (<builder>)``
    with builder one of cc, cursor, grok, clawjob, and ``<name>`` equal
    to ``name``. Anything else (hold_ready, chain summaries, a different
    name) returns None.

    Bullets read, when present:

    - ``- When: YYYY-MM-DD HH:MM:SS PT`` stored as ``when_text`` with the
      PT label kept.
    - ``- Status: ...``
    - ``- CLI cost: $12.34``. Missing or not that shape → ``cost`` None.
      A missing cost is not $0.
    - ``- Turns: N``. ``-`` or missing → ``turns`` None.

    Returns a dict with keys name, builder, when_text, status, cost, turns.
    """
    if not isinstance(name, str) or not name or not isinstance(text, str):
        return None
    lines = text.strip().splitlines()
    if not lines:
        return None
    head = _HEAD.match(lines[0].strip())
    if not head or head.group(1) != name:
        return None
    builder = head.group(2)
    if builder not in _BUILDERS:
        return None

    when_text = ""
    status = ""
    cost = None
    turns = None
    saw_cost = False
    saw_turns = False
    for line in lines[1:]:
        stripped = line.strip()
        if when_text == "":
            matched = _WHEN.match(stripped)
            if matched:
                when_text = matched.group(1).strip()
                continue
        if status == "":
            matched = _STATUS.match(stripped)
            if matched:
                status = matched.group(1).strip()
                continue
        if not saw_cost:
            matched = _COST.match(stripped)
            if matched:
                saw_cost = True
                cost = float(matched.group(1))
                continue
        if not saw_turns:
            matched = _TURNS.match(stripped)
            if matched:
                saw_turns = True
                raw = matched.group(1)
                # "-" is unknown, not zero turns, and it is the reading.
                turns = None if raw == "-" else int(raw)
                continue
    return {
        "name": name,
        "builder": builder,
        "when_text": when_text,
        "status": status,
        "cost": cost,
        "turns": turns,
    }


def route_of(rec):
    """Route for one parsed notice. First match wins.

    - clawjob → ``free`` (any name).
    - grok, and the name contains ``merge`` → ``merge``. Checked before
      rescue so ``ft-<job>-merge-grok`` stays a merge job.
    - grok, and the name starts with ``rev`` → ``review``.
    - grok rescue: the name matches ``ft-<job>-grok`` (``^ft-.+-grok$``)
      and either contains ``a08in`` or starts with ``ft-``. A name that
      only contains ``a08in`` and does not match that pattern is not
      rescue. The ``ft-`` prefix is required by the pattern.
    - cursor, and the name contains ``-composer-g`` or starts with
      ``rev`` → ``gate``.
    - cc → ``claude`` (even when the name starts with ``rev`` or
      contains ``merge``).
    - anything else, including a non-dict → ``other``.
    """
    if not isinstance(rec, dict):
        return "other"
    builder = rec.get("builder")
    name = rec.get("name")
    if not isinstance(builder, str):
        builder = ""
    if not isinstance(name, str):
        name = ""

    if builder == "clawjob":
        return "free"
    if builder == "grok":
        if "merge" in name:
            return "merge"
        if name.startswith("rev"):
            return "review"
        if _FT_GROK.match(name) and ("a08in" in name or name.startswith("ft-")):
            return "rescue"
        return "other"
    if builder == "cursor":
        if "-composer-g" in name or name.startswith("rev"):
            return "gate"
        return "other"
    if builder == "cc":
        return "claude"
    return "other"


def _bucket():
    return {"cost": 0.0, "runs": 0, "costed_runs": 0, "wall_s": 0}


def _empty():
    return {
        "routes": {},
        "label": LABEL,
        "uncosted_runs": 0,
    }


def _as_epoch(value):
    """Finite number, or None. Bool is not a number here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return float(value)


def _call_epoch(when_to_epoch, text):
    """Epoch from the caller's converter, or None when the text will not parse.

    A failure is unknown time. It is not epoch 0.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        value = when_to_epoch(text)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return _as_epoch(value)


def _in_window(ts, start, length):
    if ts is None or start is None:
        return False
    return start <= ts < start + length


def _cost_amount(value):
    """Reported dollars, or None when the figure is missing or not usable.

    None, bool, NaN, infinity, and negatives are not $0.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")) or value < 0:
        return None
    return float(value)


def _wall_seconds(value):
    """Non-negative whole seconds, or None when the cell is blank or bad."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        if value != value or value < 0 or value in (float("inf"), float("-inf")):
            return None
        if not value.is_integer():
            return None
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text or not text.isdigit():
            return None
        return int(text)
    return None


def _text_field(row, key):
    value = row.get(key) if isinstance(row, dict) else None
    if not isinstance(value, str):
        return ""
    return value.strip()


def _wall_route(row):
    """Which route receives this grade row's wall time.

    Only free, rescue, and gate take wall time from grade rows.

    - rescue: step ``paid`` and lane ``grok`` (SuperGrok rescue).
    - gate: step ``paid_gate`` (Composer). A free-tier ``gate`` step is
      not this route.
    - free: step ``build`` or ``gate`` on a free-tier lane.
    - ``merge``, ``paid`` on the cursor fallback, and blank steps
      contribute no wall time.
    """
    step = _text_field(row, "step")
    lane = _text_field(row, "lane")
    if step == "paid" and lane == "grok":
        return "rescue"
    if step == "paid_gate":
        return "gate"
    if step in ("build", "gate"):
        return "free"
    return None


def _add_cost(bucket, amount):
    """Count the run. Add dollars only when a figure was reported."""
    bucket["runs"] += 1
    if amount is None:
        return
    bucket["cost"] += amount
    bucket["costed_runs"] += 1


def _keep(bucket):
    return (
        bucket["runs"]
        or bucket["costed_runs"]
        or bucket["wall_s"]
        or bucket["cost"]
    )


def rollup(records, grade_rows, day_start_epoch, week_start_epoch, when_to_epoch):
    """Sum CLI cost and counts per route for the day and week windows.

    ``records`` are dicts from ``parse_notify``. ``grade_rows`` are
    freetier-grades.csv dicts; wall time uses ``step``, ``lane``,
    ``wall_s``, and ``ts``.

    A record counts in ``today`` when its epoch is in
    ``[day_start_epoch, day_start_epoch + 86400)``, and in ``week`` when
    it is in ``[week_start_epoch, week_start_epoch + 7*86400)``. The
    caller passes those starts (PT midnights). ``when_to_epoch`` converts
    ``when_text`` and grade ``ts``. This function does not read the clock.

    ``cost is None`` counts as a run and as one ``uncosted_runs`` (once,
    even when the run is in both windows). It does not add $0.
    ``uncosted_runs`` counts only runs that fell in a window. A notice
    with no parseable time is not placed in either window.

    Wall seconds for free, rescue, and gate come from grade rows in the
    same windows. Other routes keep ``wall_s`` 0.

    Returns ``routes`` (only routes that had a run, a cost, or wall time),
    ``label`` ``CLI-reported, not cash``, and ``uncosted_runs``.
    """
    if not callable(when_to_epoch):
        return _empty()

    day_start = _as_epoch(day_start_epoch)
    week_start = _as_epoch(week_start_epoch)
    routes = {key: {"today": _bucket(), "week": _bucket()} for key in _ROUTE_ORDER}
    uncosted = 0

    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        ts = _call_epoch(when_to_epoch, rec.get("when_text"))
        in_today = _in_window(ts, day_start, DAY_S)
        in_week = _in_window(ts, week_start, WEEK_S)
        if not in_today and not in_week:
            continue
        route = route_of(rec)
        if route not in routes:
            route = "other"
        amount = _cost_amount(rec.get("cost"))
        if in_today:
            _add_cost(routes[route]["today"], amount)
        if in_week:
            _add_cost(routes[route]["week"], amount)
        # Once per notice, even when it sits in both windows.
        if amount is None:
            uncosted += 1

    for row in grade_rows or []:
        if not isinstance(row, dict):
            continue
        route = _wall_route(row)
        if route is None or route not in routes:
            continue
        seconds = _wall_seconds(row.get("wall_s"))
        if seconds is None:
            continue
        ts = _call_epoch(when_to_epoch, row.get("ts"))
        if _in_window(ts, day_start, DAY_S):
            routes[route]["today"]["wall_s"] += seconds
        if _in_window(ts, week_start, WEEK_S):
            routes[route]["week"]["wall_s"] += seconds

    kept = {}
    for key in _ROUTE_ORDER:
        today = routes[key]["today"]
        week = routes[key]["week"]
        if _keep(today) or _keep(week):
            kept[key] = {"today": today, "week": week}
    return {"routes": kept, "label": LABEL, "uncosted_runs": uncosted}
