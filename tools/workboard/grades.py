#!/usr/bin/env python3
"""
Work board T3: free-lane grade chips.

Pure module. Callers pass already-parsed grade rows, lane records, probation
and ``now`` (POSIX seconds). This module does not open grade or lane files,
does not read the clock, and does not make network or subprocess calls.

Timestamps are parsed explicitly. A ``YYYY-MM-DD HH:MM:SS`` string is
America/Los_Angeles wall time (PT). A ``...Z`` string is UTC. A number is a
POSIX epoch. The window is the last ``window_s`` seconds ending at ``now``.

Run from repo root: python3 -m unittest tools/workboard/tests/test_grades.py
"""

import re
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - zoneinfo ships with the runtime we use
    ZoneInfo = None

try:
    PT = ZoneInfo("America/Los_Angeles") if ZoneInfo else None
except Exception:  # pragma: no cover - tz database missing
    PT = None

# Build outcomes that reached a model and produced a build.
_BUILT_OUTCOMES = {"built", "ok", "success"}
# Build rows that never reached a model. They stay out of the success rate
# and are reported through last_error (and rate_limit for a wait).
_EXCLUDED_OUTCOMES = {"provider_wait", "harness_refused", "blocked_input"}
# Reasons that are not an error text.
_OK_TEXT = {"ok", "built", "pass", "success", "skipped"}

_A = 0.70
_B = 0.45
_C = 0.25
_D = 0.10

_PROBLEM_KEYWORDS = {
    "empty_reply": ("empty_reply", "empty reply", "empty-reply"),
    "rate_limit": ("rate_limit", "rate limit", "ratelimit", "rate-limited", "throttled"),
    "denied_exec": ("denied_exec", "denied exec", "denied_execs", "aborted_denied_execs"),
    "probe_only": ("probe_only", "probe only", "probe-only"),
}

_PT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
_EPOCH_TEXT = re.compile(r"^\d+(?:\.\d+)?$")


def _as_int(value, default=0):
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_rate(value):
    """Return a success rate in 0..1, or None when the value is not a rate."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return None
    if rate != rate or rate in (float("inf"), float("-inf")):
        return None
    if rate < 0 or rate > 1:
        return None
    return rate


def _as_epoch(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            return float(text)
        except ValueError:
            return None
    return None


def grade_lane(stats):
    """Return a letter grade for one lane.

    ``stats`` keys: ``attempts_reached``, ``built``, ``success`` (0-1 or
    None), ``verdict_pass``, ``verdict_n``, ``empty_reply``, ``rate_limit``,
    ``denied_exec``, ``probe_only``. Counts are numbers. The problem keys and
    ``verdict_pass`` are booleans.

    Rubric, aligned with PROPOSAL.md section 2a (builder grades):

    - ``attempts_reached`` below 3 is ``U`` (not enough reached attempts).
    - 0 built with 3 or more reached attempts is ``F``.
    - Otherwise the letter follows the success rate:
      A at or above 70%, B at or above 45%, C at or above 25%,
      D at or above 10%, F below that.
    - A missing or non-finite success rate is ``U``, not a zero.
    - ``+`` when every real verdict passed, there are at least as many
      verdicts as reached attempts, and no problem flag is set.
    - ``-`` when a problem flag is set (empty reply, rate limit, denied
      exec, probe only).
    - ``F`` and ``U`` take no modifier.

    The rate is reached builds divided by attempts that reached a model.
    Waits, harness refusals, and secret-scan blocks are not part of that
    rate; ``build_grades`` leaves them out of ``attempts_reached``.
    """
    if not isinstance(stats, dict):
        return "U"
    attempts = _as_int(stats.get("attempts_reached"), 0)
    built = _as_int(stats.get("built"), 0)
    if attempts < 3:
        return "U"
    if built == 0:
        return "F"

    rate = _as_rate(stats.get("success"))
    if rate is None:
        return "U"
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

    problems = any(bool(stats.get(name)) for name in (
        "empty_reply", "rate_limit", "denied_exec", "probe_only",
    ))
    verdict_n = _as_int(stats.get("verdict_n"), 0)
    reliable = bool(stats.get("verdict_pass")) and verdict_n >= attempts
    if problems:
        return grade + "-"
    if reliable:
        return grade + "+"
    return grade


def _parse_ts(ts):
    """Return a POSIX epoch, or None when ``ts`` cannot be placed.

    PT wall-clock strings stay unlabeled as UTC. When the PT zone is
    unavailable those strings are unreadable (None), not shifted.
    """
    if isinstance(ts, bool):
        return None
    if isinstance(ts, (int, float)):
        if ts != ts or ts in (float("inf"), float("-inf")):
            return None
        return float(ts)
    if not isinstance(ts, str):
        return None
    text = ts.strip()
    if not text:
        return None
    if text.endswith("Z"):
        try:
            dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
        return dt.replace(tzinfo=timezone.utc).timestamp()
    if _EPOCH_TEXT.match(text):
        return float(text)
    for fmt in _PT_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if PT is None:
            return None
        return dt.replace(tzinfo=PT).timestamp()
    return None


def _in_window(ts_epoch, now, window_s):
    if ts_epoch is None or now is None:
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
        "bad_ts": 0,
        "outside": 0,
        "in_window": 0,
        "excluded": 0,
    }


def _load_scrub_line():
    """Return scrub_line when the work-board scrubber imports, else None."""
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
    """Return display text for a reason. A secret becomes ``reason withheld``."""
    if not isinstance(reason, str):
        return ""
    raw = reason.strip()
    if not raw:
        return ""
    if _scrub_line is not None:
        cleaned = _scrub_line(raw)
        if isinstance(cleaned, str) and cleaned.strip():
            return cleaned.strip()
        return "reason withheld"
    lowered = raw.lower()
    for word in ("secret", "password", "token", "apikey", "authorization"):
        if word in lowered:
            return "reason withheld"
    cleaned = re.sub(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{4,}", "[MASKED]", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or "sk-" in cleaned.lower():
        return "reason withheld"
    return cleaned[:140]


def _flag_problems(stats, outcome, reason):
    blob = "%s %s" % (outcome or "", reason or "")
    lowered = blob.lower()
    folded = lowered.replace("-", "_").replace(" ", "_")
    for flag, keywords in _PROBLEM_KEYWORDS.items():
        for word in keywords:
            if word in lowered or word.replace("-", "_").replace(" ", "_") in folded:
                stats[flag] = True
                break


def _verdict_kind(text):
    """Classify a gate label. PASS and PASS WITH NOTES pass. FIX NEEDED does not.

    GATE_FAILED and NO_VERDICT are not real verdicts.
    """
    if not isinstance(text, str):
        return None
    label = text.strip().lower()
    if not label:
        return None
    if label == "pass" or label.startswith("pass "):
        return "pass"
    if label in ("fix needed", "fix_needed", "fail", "failed"):
        return "fix"
    return None


def _note_error(stats, outcome, reason, ts_epoch):
    """Remember the newest non-ok reason. Never store a secret or the word ok."""
    raw = reason.strip() if isinstance(reason, str) else ""
    if not raw or raw.lower() in _OK_TEXT:
        raw = outcome or ""
    if not raw or raw.lower() in _OK_TEXT or raw.lower().startswith("pass"):
        return
    text = _scrub_reason(raw)
    if not text:
        return
    if stats["last_error_ts"] is None or ts_epoch >= stats["last_error_ts"]:
        stats["last_error"] = text
        stats["last_error_ts"] = ts_epoch


def _success_text(stats):
    attempts = stats["attempts_reached"]
    if attempts:
        pct = int(round(100.0 * stats["built"] / attempts))
        return "%d/%d built (%d%%)" % (stats["built"], attempts, pct)
    if stats["bad_ts"] and stats["in_window"] == 0:
        return "unknown (bad timestamp)"
    if stats["in_window"] == 0 and stats["outside"]:
        return "no attempts in window"
    if stats["excluded"]:
        return "no attempts reached"
    return "no attempts"


def _lane_text(lane, key):
    value = lane.get(key) if isinstance(lane, dict) else None
    if not isinstance(value, str):
        return ""
    return value.strip()


def _disabled_reason(lane, enabled):
    if enabled or not isinstance(lane, dict):
        return ""
    raw = lane.get("disabled_reason")
    if not isinstance(raw, str) or not raw.strip():
        raw = lane.get("disabled_note") if isinstance(lane.get("disabled_note"), str) else ""
    return _scrub_reason(raw)


def build_grades(rows, lanes, probation, now, window_s=86400):
    """Build one grade chip per lane.

    ``rows`` are freetier-grades.csv dicts (``ts``, ``job``, ``step``,
    ``lane``, ``outcome``, ``reason``, ``gate_verdict``, ...). Only rows in
    the last ``window_s`` seconds before ``now`` count. ``now`` is a POSIX
    epoch. A missing or unreadable ``now`` does not become "no attempts".

    Build success counts step ``build`` only. ``built`` (and the test alias
    ``ok``) is a build. ``provider_wait``, ``harness_refused``, and
    ``blocked_input`` did not reach a model: they are excluded from the
    rate and kept as ``last_error``. ``context_overflow`` did reach the
    model and counts as a miss. Gate rows contribute verdicts only.
    PASS and PASS WITH NOTES pass. FIX NEEDED does not. GATE_FAILED and
    NO_VERDICT are not verdicts. Merge and paid rows are ignored, including
    a merge row that copies ``gate_verdict``.

    ``lanes`` is a list of ``lane``, ``model``, ``provider``, ``enabled``,
    ``disabled_reason``. A missing ``enabled`` means the lane is on. Flint
    and the other held lanes store the reason in ``disabled_note`` when
    ``disabled_reason`` is absent; that text is kept. ``probation`` is
    ``{"<lane>": {"state", "probes_today", "clean_streak"}}`` or empty.
    Only state ``probation`` sets the badge. A missing map shows no badge.

    Returns a list of dicts with ``id``, ``model``, ``provider``, ``grade``,
    ``success_text``, ``verdict_text``, ``last_error``, ``probation``,
    ``disabled``, ``attempts``, ``built``, and ``disabled_reason``.
    ``last_error`` is the newest non-ok reason for that lane, scrubbed, or
    ``""`` when there is none.
    """
    if rows is None:
        rows = []
    elif not isinstance(rows, (list, tuple)):
        rows = []
        bad_rows = True
    else:
        bad_rows = False
    if lanes is None:
        lanes = []
    elif not isinstance(lanes, (list, tuple)):
        return []
    if not isinstance(probation, dict):
        probation = {}

    epoch = _as_epoch(now)
    if window_s is None:
        window = 86400
    else:
        window = _as_int(window_s, -1)
    clock_ok = epoch is not None and window >= 0

    stats = {}
    if clock_ok and not bad_rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            lane = row.get("lane")
            if not isinstance(lane, str) or not lane:
                continue
            bucket = stats.setdefault(lane, _empty_stats())
            ts_epoch = _parse_ts(row.get("ts"))
            if ts_epoch is None:
                bucket["bad_ts"] += 1
                continue
            if not _in_window(ts_epoch, epoch, window):
                bucket["outside"] += 1
                continue
            bucket["in_window"] += 1
            step = row.get("step") if isinstance(row.get("step"), str) else ""
            step = step.strip().lower()
            outcome = row.get("outcome") if isinstance(row.get("outcome"), str) else ""
            outcome = outcome.strip().lower()
            reason = row.get("reason") if isinstance(row.get("reason"), str) else ""
            gate = row.get("gate_verdict") if isinstance(row.get("gate_verdict"), str) else ""

            if step == "build":
                _flag_problems(bucket, outcome, reason)
                if outcome in _EXCLUDED_OUTCOMES:
                    bucket["excluded"] += 1
                    _note_error(bucket, outcome, reason, ts_epoch)
                    continue
                bucket["attempts_reached"] += 1
                if outcome in _BUILT_OUTCOMES:
                    bucket["built"] += 1
                else:
                    _note_error(bucket, outcome, reason, ts_epoch)
            elif step == "gate":
                _flag_problems(bucket, outcome, reason)
                kind = _verdict_kind(gate or outcome)
                if kind == "pass":
                    bucket["verdict_n"] += 1
                    bucket["verdict_pass_count"] += 1
                elif kind == "fix":
                    bucket["verdict_n"] += 1
                    bucket["verdict_pass"] = False
                else:
                    _note_error(bucket, outcome, reason, ts_epoch)

    out = []
    for lane in lanes:
        if not isinstance(lane, dict):
            continue
        lane_id = lane.get("lane")
        if not isinstance(lane_id, str):
            lane_id = ""
        bucket = stats.get(lane_id, _empty_stats())
        attempts = bucket["attempts_reached"]
        built = bucket["built"]
        if not clock_ok or bad_rows:
            grade = "U"
            success_text = "unknown (bad clock)" if not clock_ok else "unknown (bad rows)"
            verdict_text = "\u2014"
            last_error = ""
        else:
            success = (built / attempts) if attempts else None
            grade = grade_lane({
                "attempts_reached": attempts,
                "built": built,
                "success": success,
                "verdict_pass": bucket["verdict_pass"],
                "verdict_n": bucket["verdict_n"],
                "empty_reply": bucket["empty_reply"],
                "rate_limit": bucket["rate_limit"],
                "denied_exec": bucket["denied_exec"],
                "probe_only": bucket["probe_only"],
            })
            success_text = _success_text(bucket)
            if bucket["verdict_n"] == 0:
                verdict_text = "\u2014"
            else:
                verdict_text = "%d/%d pass" % (bucket["verdict_pass_count"], bucket["verdict_n"])
            last_error = bucket["last_error"]

        record = probation.get(lane_id)
        on_probation = isinstance(record, dict) and record.get("state") == "probation"
        enabled = True if "enabled" not in lane else bool(lane.get("enabled"))
        out.append({
            "id": lane_id,
            "model": _lane_text(lane, "model"),
            "provider": _lane_text(lane, "provider"),
            "grade": grade,
            "success_text": success_text,
            "verdict_text": verdict_text,
            "last_error": last_error,
            "probation": on_probation,
            "disabled": not enabled,
            "attempts": attempts if clock_ok and not bad_rows else 0,
            "built": built if clock_ok and not bad_rows else 0,
            "disabled_reason": _disabled_reason(lane, enabled),
        })
    return out
