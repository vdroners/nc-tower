#!/usr/bin/env python3
"""
Work board FT: free-tier grade chips for Sarge T3.

Pure module: receives parsed grade rows, lanes, probation and ``now``.
It never opens files, never reads the clock, and never makes network or
subprocess calls. Pass ``now`` in as a POSIX epoch (seconds).

Run from repo root: python3 -m unittest tools/workboard/tests/test_grades.py
"""

from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - zoneinfo ships with the runtime we use
    ZoneInfo = None

PT = ZoneInfo("America/Los_Angeles") if ZoneInfo else timezone.utc

# Outcomes that count as a built step (build rows only).
_BUILT_OUTCOMES = {"built", "ok", "pass", "success"}
# Build outcomes that are failures (build rows only).
_FAIL_OUTCOMES = {"failed", "tests_failed", "no_commits"}
# Outcomes that are not an error (no last_error).
_OK_OUTCOMES = {"ok", "built", "pass", "success", "skipped"}

# Grade-lane rubric thresholds (minimum success rate).
_A = 0.70
_B = 0.45
_C = 0.25
_D = 0.10

# Problem-flag keywords scanned from a row's reason text.
_PROBLEM_KEYWORDS = {
    "empty_reply": ("empty reply", "empty", "no response"),
    "rate_limit": ("rate limit", "ratelimit", "rate-limited"),
    "denied_exec": ("denied exec", "denied", "execution denied"),
    "probe_only": ("probe only", "probe-only", "probeonly"),
}


def _as_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def grade_lane(stats):
    """Return a letter grade chip for a lane.

    ``stats`` keys: ``attempts_reached``, ``built``, ``success`` (0-1 or None),
    ``verdict_pass``, ``verdict_n``, ``empty_reply``, ``rate_limit``,
    ``denied_exec``, ``probe_only`` (booleans unless noted).

    Rubric (aligns with PROPOSAL.md section 2a):
      - attempts_reached < 3        -> "U" (insufficient data)
      - success >= 70%              -> A
      - success >= 45%              -> B
      - success >= 25%              -> C
      - success >= 10%              -> D
      - otherwise                   -> F
      - 0 built with >= 3 attempts  -> always F
    Modifiers (never on F):
      - "+" when verdicts are reliable (verdict_n >= attempts and verdict_pass)
        and there are no problems.
      - "-" when there are problems: empty_reply, rate_limit, denied_exec or
        probe_only.

    Returns one of "A"/"A+"/"A-"/"B"/"B+"/"B-"/"C"/"C+"/"C-"/"D"/"D+"/"D-"/
    "F"/"U".
    """
    attempts = _as_int(stats.get("attempts_reached"), 0)
    built = _as_int(stats.get("built"), 0)
    success = stats.get("success")
    verdict_pass = bool(stats.get("verdict_pass"))
    verdict_n = _as_int(stats.get("verdict_n"), 0)
    empty_reply = bool(stats.get("empty_reply"))
    rate_limit = bool(stats.get("rate_limit"))
    denied_exec = bool(stats.get("denied_exec"))
    probe_only = bool(stats.get("probe_only"))

    if attempts < 3:
        return "U"

    rate = max(0.0, min(1.0, _as_float(success, 0.0)))

    if rate >= _A:
        grade = "A"
    elif rate >= _B:
        grade = "B"
    elif rate >= _C:
        grade = "C"
    elif rate >= _D:
        grade = "D"
    else:
        grade = "F"

    # Zero builds with enough attempts is a hard F.
    if built == 0 and attempts >= 3:
        grade = "F"

    modifier = ""
    if grade != "F":
        problems = empty_reply or rate_limit or denied_exec or probe_only
        reliable = verdict_n >= attempts and verdict_pass
        if reliable and not problems:
            modifier = "+"
        elif problems:
            modifier = "-"

    return grade + modifier


def _parse_ts(ts):
    """Parse a PT-local ``YYYY-MM-DD HH:MM:SS`` string to a POSIX epoch.

    Returns None when the value is missing or unparseable.
    """
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PT)
    return dt.timestamp()


def _in_window(ts_epoch, now, window_s):
    if ts_epoch is None:
        return False
    return now - window_s <= ts_epoch <= now


def _empty_stats():
    return {
        "attempts_reached": 0,
        "built": 0,
        "verdict_pass": True,
        "verdict_n": 0,
        "verdict_pass_count": 0,
        "empty_reply": False,
        "rate_limit": False,
        "denied_exec": False,
        "probe_only": False,
        "last_error": "",
        "last_error_ts": None,
    }


def _load_scrub_line():
    """Return scrub_line from tools/workboard/scrub.py when importable, else None."""
    for name in ("scrub", "tools.workboard.scrub"):
        try:
            module = __import__(name, fromlist=["scrub_line"])
        except ImportError:
            continue
        fn = getattr(module, "scrub_line", None)
        if callable(fn):
            return fn
    return None


_scrub_line = _load_scrub_line()


def _scrub_reason(reason):
    """Scrub a row's reason for display. Never returns a raw secret; '' when
    there is nothing safe to show."""
    if not isinstance(reason, str) or not reason:
        return ""
    if _scrub_line is not None:
        cleaned = _scrub_line(reason)
        if isinstance(cleaned, str) and cleaned:
            return cleaned
        return ""
    # Fallback: drop obvious secret words and mask short sk- keys.
    cleaned = reason
    for word in ("secret", "password", "token", "apikey", "authorization"):
        if word in cleaned.lower():
            return ""
    import re

    cleaned = re.sub(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{4,}", "[MASKED]", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:140]


def _flag_problems(stats, reason):
    """Derive problem flags (empty_reply, rate_limit, denied_exec, probe_only)
    from a row's reason text."""
    r = (reason or "").lower()
    for flag, keywords in _PROBLEM_KEYWORDS.items():
        if any(kw in r for kw in keywords):
            stats[flag] = True


def build_grades(rows, lanes, probation, now, window_s=86400):
    """Build grade-chip rows for every lane.

    ``rows`` are freetier-grades.csv dicts (ts, job, step, lane, outcome,
    reason, gate_verdict, ...). ``ts`` may be a ``YYYY-MM-DD HH:MM:SS``
    PT-local string; it is parsed explicitly. Only rows within the last
    ``window_s`` seconds from ``now`` (epoch) count.

    Build rows (step == "build") count as attempts/built; gate rows
    (step == "gate", or a gate_verdict field) contribute verdict data only and
    are never counted as build attempts. ``last_error`` is the most recent
    scrubbed non-ok build reason for that lane (or "").

    ``lanes`` is [{"lane","model","provider","enabled","disabled_reason"}].
    ``probation`` is {"<lane>": {"state","probes_today","clean_streak"}} or {};
    missing/empty probation shows no badge.

    Returns [{"id","model","provider","grade","success_text","verdict_text",
    "last_error","probation","disabled","attempts","built","disabled_reason"}].
    A disabled lane keeps its disabled state and scrubbed disabled_reason from
    ``lanes``.
    """
    rows = list(rows or [])
    lanes = list(lanes or [])
    probation = dict(probation or {})
    now = _as_int(now, 0)
    window_s = _as_int(window_s, 86400)
    cutoff = now - window_s

    stats = {}
    for row in rows:
        lane = row.get("lane")
        if lane is None:
            continue
        if not _in_window(_parse_ts(row.get("ts")), now, window_s):
            continue
        s = stats.setdefault(lane, _empty_stats())
        step = (row.get("step") or "").lower()
        outcome = (row.get("outcome") or "").lower()
        gv = (row.get("gate_verdict") or "").lower()

        if step == "build":
            s["attempts_reached"] += 1
            if outcome in _BUILT_OUTCOMES:
                s["built"] += 1
            if outcome in _FAIL_OUTCOMES or outcome not in _OK_OUTCOMES:
                reason = row.get("reason") or ""
                ts_epoch = _parse_ts(row.get("ts"))
                if ts_epoch is not None and (
                    s["last_error_ts"] is None or ts_epoch >= s["last_error_ts"]
                ):
                    s["last_error"] = _scrub_reason(reason)
                    s["last_error_ts"] = ts_epoch
                _flag_problems(s, reason)
        elif step == "gate" or gv:
            # Gate rows contribute verdicts only, never build attempts.
            if gv:
                s["verdict_n"] += 1
                if gv == "pass":
                    s["verdict_pass_count"] += 1
                else:
                    s["verdict_pass"] = False
            elif outcome.startswith("pass"):
                s["verdict_n"] += 1
                s["verdict_pass_count"] += 1
            elif outcome == "fix needed":
                s["verdict_n"] += 1
                s["verdict_pass"] = False

    out = []
    for lane in lanes:
        lane_id = lane.get("lane")
        s = stats.get(lane_id, _empty_stats())
        attempts = s["attempts_reached"]
        built = s["built"]
        success = (built / attempts) if attempts else None

        grade = grade_lane({
            "attempts_reached": attempts,
            "built": built,
            "success": success,
            "verdict_pass": s["verdict_pass"],
            "verdict_n": s["verdict_n"],
            "empty_reply": s["empty_reply"],
            "rate_limit": s["rate_limit"],
            "denied_exec": s["denied_exec"],
            "probe_only": s["probe_only"],
        })

        if attempts == 0:
            success_text = "no attempts"
        else:
            pct = int(round(100.0 * built / attempts))
            success_text = f"{built}/{attempts} built ({pct}%)"

        if s["verdict_n"] == 0:
            verdict_text = "\u2014"
        else:
            verdict_text = f"{s['verdict_pass_count']}/{s['verdict_n']} pass"

        p = probation.get(lane_id, {}) or {}
        enabled = bool(lane.get("enabled", True))
        disabled_reason = _scrub_reason(lane.get("disabled_reason") or "") if not enabled else ""

        out.append({
            "id": lane_id,
            "model": lane.get("model", ""),
            "provider": lane.get("provider", ""),
            "grade": grade,
            "success_text": success_text,
            "verdict_text": verdict_text,
            "last_error": s["last_error"],
            "probation": p.get("state") == "probation",
            "disabled": not enabled,
            "attempts": attempts,
            "built": built,
            "disabled_reason": disabled_reason,
        })

    return out
