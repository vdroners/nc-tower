#!/usr/bin/env python3
"""
Work board FT1: free-tier view-model.

Callers pass already-loaded lanes, queue, cooldown, quota, lane-day counts,
grade rows, catalog, and digest. This module does not read environment
variables, prompts, or credentials, and it never writes the queue. A
``needs_rebase`` or ``needs_alfred`` row is a hold. When that row's branch
is already contained in the job's base ref, the view shows ``merged``
instead. That check is one read-only git query and leaves the hold in
place when git cannot answer.

Every string it returns is scrubbed and capped at 140 characters. When
``scrub.scrub_line`` is importable it does that work. Otherwise a drop-word
filter (whole word, case-insensitive: secret, password, token, apikey,
authorization) and the same cap are used. ``sk-`` key material is masked
either way so a short planted key cannot leave the module raw.

Run from repo root: python3 -m unittest tools/workboard/tests/test_freetier.py
"""

import os
import re
import subprocess
import time
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - zoneinfo ships with the runtime we use
    ZoneInfo = None  # type: ignore

CAP = 140
PAID_MAX = 3
DEFAULT_OR_FLOOR = 100
ELLIPSIS = "\u2026"

_DATE_KEY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DROP_WORD = re.compile(
    r"\b(?:secret|password|token|apikey|authorization)\b",
    re.IGNORECASE,
)
# Short keys such as "sk-aaaa" are below scrub.py's 8-character mask, and a
# hyphen before "sk-" defeats its word-boundary lookbehind ("job-sk-aaaa").
_SK_LEAK = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{4,}", re.IGNORECASE)
_INT_TEXT = re.compile(r"-?\d+")
_FLOAT_TEXT = re.compile(r"-?\d+(?:\.\d+)?")

_GRADE_KEYS = ("built", "failed", "gate_pass", "gate_fix")
_FAIL_OUTCOMES = ("failed", "tests_failed", "no_commits")
_ESCALATION_STATES = ("paid_wait", "paid_running")
_HOLD_STATES = ("hold_ready", "needs_rebase", "needs_alfred")
# View-only. The queue file stays as the caller loaded it.
_ON_DEFAULT_HOLDS = ("needs_rebase", "needs_alfred")
_REF_NAME = re.compile(r"\A(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")

_scrub_line = None
_scrub_checked = False


def _load_scrub_line():
    """Return scrub_line when tools/workboard/scrub.py imports, else None."""
    global _scrub_line, _scrub_checked
    if _scrub_checked:
        return _scrub_line
    _scrub_checked = True
    for name in ("scrub", "tools.workboard.scrub"):
        try:
            module = __import__(name, fromlist=["scrub_line"])
        except ImportError:
            continue
        fn = getattr(module, "scrub_line", None)
        if callable(fn):
            _scrub_line = fn
            break
    return _scrub_line


def _cap(text, cap=CAP):
    if not isinstance(text, str):
        return None
    if cap < 1:
        return ""
    if len(text) > cap:
        if cap == 1:
            return ELLIPSIS[:1]
        return text[: cap - 1] + ELLIPSIS
    return text


def _fallback_line(text, cap=CAP):
    """Drop whole-word secrets and cap. Used only when scrub.py cannot be imported."""
    if not isinstance(text, str):
        return None
    if _DROP_WORD.search(text):
        return None
    collapsed = re.sub(r"[\n\r\t]+", " ", text)
    collapsed = re.sub(r" {2,}", " ", collapsed).strip()
    if not collapsed or _DROP_WORD.search(collapsed):
        return None
    return _cap(collapsed, cap)


def _public(text, cap=CAP):
    """Scrub one outgoing string. None means 'do not show this'."""
    if not isinstance(text, str):
        return None
    fn = _load_scrub_line()
    if fn is not None:
        try:
            cleaned = fn(text, cap)
        except Exception:
            cleaned = _fallback_line(text, cap)
    else:
        cleaned = _fallback_line(text, cap)
    if not isinstance(cleaned, str) or not cleaned:
        return None
    if _SK_LEAK.search(cleaned):
        cleaned = _SK_LEAK.sub("[MASKED]", cleaned)
    if _DROP_WORD.search(cleaned):
        return None
    return _cap(cleaned, cap)


def _as_int(value):
    """Int, integral float, or a base-10 string. Bool is not an int here."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        if value.is_integer():
            return int(value)
        return None
    if isinstance(value, str) and _INT_TEXT.fullmatch(value.strip()):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _as_float(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (value != value or abs(value) == float("inf")):
            return None
        return float(value)
    if isinstance(value, str) and _FLOAT_TEXT.fullmatch(value.strip()):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _clock(now):
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        return time.time()
    if isinstance(now, float) and (now != now or abs(now) == float("inf")):
        return time.time()
    return float(now)


def _pacific():
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo("America/Los_Angeles")
    except Exception:
        return None


def _generated_at(now):
    """ISO-8601 with a numeric offset. Pacific time when the zone database loads."""
    zone = _pacific()
    try:
        if zone is not None:
            stamp = datetime.fromtimestamp(now, zone)
        else:
            stamp = datetime.fromtimestamp(now, timezone.utc)
        return stamp.isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return datetime.fromtimestamp(time.time(), timezone.utc).isoformat(timespec="seconds")


def _parse_epoch(value):
    """Parse catalog.at. Naive wall times are America/Los_Angeles."""
    if isinstance(value, bool) or value is None:
        return None
    number = _as_float(value)
    if number is not None and not isinstance(value, str):
        return number
    if isinstance(value, str) and _FLOAT_TEXT.fullmatch(value.strip()):
        return _as_float(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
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
        parsed = parsed.replace(tzinfo=zone or timezone.utc)
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def _pt_date(now):
    zone = _pacific()
    try:
        if zone is not None:
            return datetime.fromtimestamp(now, zone).strftime("%Y-%m-%d")
        return datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _day_bucket(lane_day, now):
    """Today's {lane: count} map, or None when lane_day was not provided.

    A map keyed by YYYY-MM-DD is historical. 'Today' is the Pacific date of
    ``now`` (ftq writes lane-day.json in local time, and this host is Pacific).
    Any other dict is treated as today's flat counts.
    """
    if not isinstance(lane_day, dict):
        return None
    dated = False
    for key, value in lane_day.items():
        if isinstance(key, str) and _DATE_KEY.fullmatch(key) and isinstance(value, dict):
            dated = True
            break
    if not dated:
        return lane_day
    today = _pt_date(now)
    if today is None:
        return None
    bucket = lane_day.get(today)
    return bucket if isinstance(bucket, dict) else {}


def _day_used(bucket, lane_id):
    if bucket is None or not isinstance(lane_id, str):
        return None
    if lane_id not in bucket:
        return 0
    used = _as_int(bucket.get(lane_id))
    if used is None:
        return None
    return used if used > 0 else 0


def _or_floor(lanes_cfg):
    floor = None
    if isinstance(lanes_cfg, dict):
        providers = lanes_cfg.get("providers")
        if isinstance(providers, dict):
            openrouter = providers.get("openrouter")
            if isinstance(openrouter, dict):
                floor = _as_int(openrouter.get("daily_floor"))
    return DEFAULT_OR_FLOOR if floor is None else floor


def _or_quota(or_quota):
    if not isinstance(or_quota, dict):
        return None, None
    return _as_int(or_quota.get("remaining")), _as_int(or_quota.get("limit"))


def _cooldowns(cooldown, now):
    """(remaining_by_provider, public rows). Expired and non-numeric stamps are skipped."""
    remaining = {}
    rows = []
    if not isinstance(cooldown, dict):
        return remaining, rows
    for provider, stamp in cooldown.items():
        if not isinstance(provider, str) or not provider:
            continue
        ts = _as_float(stamp)
        if ts is None:
            continue
        left = max(0, int(ts - now))
        if left <= 0:
            continue
        remaining[provider] = left
        label = _public(provider)
        if label:
            rows.append({"id": label, "remaining_s": left})
    rows.sort(key=lambda row: row["id"])
    return remaining, rows


def _outcome(row):
    outcome = row.get("outcome") if isinstance(row, dict) else None
    if not isinstance(outcome, str):
        return ""
    return outcome.strip()


def grade_summary(rows, lane_id):
    """Count build and gate outcomes for one lane. Every row counts; there is no time window.

    built: step build and outcome built.
    failed: step build and outcome failed, tests_failed, or no_commits.
    gate_pass: step gate and outcome starts with PASS.
    gate_fix: step gate and outcome FIX NEEDED.
    """
    counts = {key: 0 for key in _GRADE_KEYS}
    if not isinstance(rows, (list, tuple)) or not isinstance(lane_id, str):
        return counts
    for row in rows:
        if not isinstance(row, dict) or row.get("lane") != lane_id:
            continue
        step = row.get("step")
        outcome = _outcome(row)
        if step == "build":
            if outcome == "built":
                counts["built"] += 1
            elif outcome in _FAIL_OUTCOMES:
                counts["failed"] += 1
        elif step == "gate":
            if outcome.startswith("PASS"):
                counts["gate_pass"] += 1
            elif outcome == "FIX NEEDED":
                counts["gate_fix"] += 1
    return counts


def _grade_counts(grades, lane_id):
    if isinstance(grades, dict) and any(key in grades for key in _GRADE_KEYS):
        counts = {}
        for key in _GRADE_KEYS:
            number = _as_int(grades.get(key))
            counts[key] = number if number is not None and number > 0 else 0
        return counts
    if isinstance(grades, (list, tuple)):
        return grade_summary(grades, lane_id)
    return {key: 0 for key in _GRADE_KEYS}


def _status(enabled, cooldown_s, day_used, day_cap, kind):
    """First match wins: disabled, cooldown, day-capped, reviewing, building, idle."""
    if not enabled:
        return "disabled"
    if isinstance(cooldown_s, int) and not isinstance(cooldown_s, bool) and cooldown_s > 0:
        return "cooldown"
    if (
        isinstance(day_cap, int)
        and not isinstance(day_cap, bool)
        and day_cap >= 0
        and isinstance(day_used, int)
        and not isinstance(day_used, bool)
        and day_used >= day_cap
    ):
        return "day-capped"
    if kind == "gate":
        return "reviewing"
    if kind == "build":
        return "building"
    return "idle"


def _lane_text(lane, key):
    raw = lane.get(key) if isinstance(lane, dict) else None
    if not isinstance(raw, str):
        return ""
    cleaned = _public(raw)
    return cleaned or ""


def _enabled(lane):
    """Match ftq: a missing ``enabled`` key means the lane is on."""
    if not isinstance(lane, dict) or "enabled" not in lane:
        return True
    return bool(lane.get("enabled"))


def _trial(lane):
    if not isinstance(lane, dict):
        return False
    return bool(lane.get("trial", False))


def lane_row(lane, job=None, kind=None, day_used=None, cooldown_s=0, grades=None):
    """One lane object, or None when the lane has no usable id.

    ``job`` is a raw job id (scrubbed here). ``kind`` is ``build``, ``gate``, or
    anything else (treated as no running build/gate). ``grades`` is either a
    grade_summary dict or the raw grade rows for this lane's id.
    """
    if not isinstance(lane, dict):
        return None
    raw_id = lane.get("lane")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    lane_id = _public(raw_id.strip())
    if not lane_id:
        return None

    enabled = _enabled(lane)
    trial = _trial(lane)

    if kind not in ("build", "gate"):
        kind = None
        job_out = None
    else:
        job_out = _public(job) if isinstance(job, str) else None
        if not job_out:
            job_out = None

    day_cap = _as_int(lane.get("max_jobs_per_day"))
    if day_cap is not None and day_cap < 0:
        day_cap = None
    used = _as_int(day_used) if day_used is not None else None
    if used is not None and used < 0:
        used = 0
    cool = _as_int(cooldown_s)
    cool = cool if cool is not None and cool > 0 else 0

    counts = _grade_counts(grades, raw_id.strip())
    row = {
        "id": lane_id,
        "model": _lane_text(lane, "model"),
        "provider": _lane_text(lane, "provider"),
        "family": _lane_text(lane, "family"),
        "trial": trial,
        "enabled": enabled,
        "status": _status(enabled, cool, used, day_cap, kind),
        "job": job_out,
        "kind": kind,
        "day_used": used,
        "day_cap": day_cap,
        "built": counts["built"],
        "failed": counts["failed"],
        "gate_pass": counts["gate_pass"],
        "gate_fix": counts["gate_fix"],
    }
    return row


def _ref_name(value):
    """A branch or base name git may resolve. Rejects options and ``..``."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or not _REF_NAME.match(name):
        return None
    return name


def _branch_on_default(job):
    """True when ``branch`` is already contained in the job's base ref.

    Read-only. A missing repo, a bad ref, or any git failure returns False
    so the row stays a hold. This does not write the queue.
    """
    repo = job.get("repo")
    branch = _ref_name(job.get("branch"))
    base = _ref_name(job.get("base")) or "main"
    if branch is None or not isinstance(repo, str):
        return False
    repo = repo.strip()
    if not repo.startswith("/") or len(repo) > 512 or not os.path.isdir(repo):
        return False
    try:
        # Git compares this to the canonical worktree. A symlink or a
        # trailing slash would not match, and "*" would trust every path.
        repo = os.path.realpath(repo)
    except OSError:
        return False
    if not repo.startswith("/") or not os.path.isdir(repo):
        return False
    try:
        done = subprocess.run(
            [
                "git",
                "-c",
                "safe.directory=" + repo,
                "-C",
                repo,
                "merge-base",
                "--is-ancestor",
                branch,
                base,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "GIT_TERMINAL_PROMPT": "0",
                "HOME": os.environ.get("HOME", ""),
            },
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _view_state(job):
    """Queue state as the free-tier view should show it. Does not write."""
    state = job.get("state")
    if state in _ON_DEFAULT_HOLDS and _branch_on_default(job):
        return "merged"
    return state


def _running(queue):
    """lane -> {kind: first job id}, plus escalation and hold pairs in queue order."""
    by_lane = {}
    escalations = []
    holds = []
    jobs = queue.get("jobs") if isinstance(queue, dict) else None
    if not isinstance(jobs, list):
        return by_lane, escalations, holds
    for job in jobs:
        if not isinstance(job, dict):
            continue
        state = _view_state(job)
        if state in _ESCALATION_STATES:
            escalations.append((job.get("id"), state))
        elif state in _HOLD_STATES:
            holds.append((job.get("id"), state))
        run = job.get("run")
        if not isinstance(run, dict):
            continue
        lane = run.get("lane")
        kind = run.get("kind")
        if not isinstance(lane, str) or not lane or kind not in ("build", "gate"):
            continue
        slot = by_lane.setdefault(lane, {})
        if kind not in slot:
            slot[kind] = job.get("id")
    return by_lane, escalations, holds


def running_lane_count(queue):
    running, _, _ = _running(queue)
    return len(running)


def _pick_run(slot):
    """Gate wins over build when a lane is doing both, matching status order."""
    if not isinstance(slot, dict):
        return None, None
    if "gate" in slot:
        return slot.get("gate"), "gate"
    if "build" in slot:
        return slot.get("build"), "build"
    return None, None


def _named_pairs(pairs):
    out = []
    for raw_id, state in pairs:
        if not isinstance(state, str):
            continue
        clean_state = _public(state)
        clean_id = _public(raw_id) if isinstance(raw_id, str) else None
        if not clean_id or not clean_state:
            continue
        out.append({"id": clean_id, "state": clean_state})
    return out


def _catalog_label(item):
    if isinstance(item, str):
        raw = item
    elif isinstance(item, dict):
        raw = item.get("lane")
        if not isinstance(raw, str) or not raw.strip():
            raw = item.get("model")
        if not isinstance(raw, str):
            return None
    else:
        return None
    return _public(raw.strip())


def _catalog_list(value):
    if not isinstance(value, (list, tuple)):
        return []
    labels = []
    for item in value:
        label = _catalog_label(item)
        if label:
            labels.append(label)
    return labels


def _catalog_new(catalog):
    """Prefer a non-empty ``new`` list, otherwise ``added`` (catalog_check writes added)."""
    if not isinstance(catalog, dict):
        return []
    new = catalog.get("new")
    added = catalog.get("added")
    if isinstance(new, (list, tuple)) and len(new) > 0:
        return _catalog_list(new)
    if isinstance(added, (list, tuple)):
        return _catalog_list(added)
    if isinstance(new, (list, tuple)):
        return _catalog_list(new)
    return []


def _catalog(catalog, now):
    if not isinstance(catalog, dict):
        catalog = {}
    age = None
    if "at" in catalog:
        stamp = _parse_epoch(catalog.get("at"))
        if stamp is not None:
            try:
                age = max(0, int(now - stamp))
            except (OverflowError, ValueError):
                age = None
    return {
        "age_s": age,
        "new": _catalog_new(catalog),
        "dead": _catalog_list(catalog.get("dead")),
        "disabled": _catalog_list(catalog.get("disabled")),
        "proposed": _catalog_list(catalog.get("proposed")),
    }


def _digest(digest):
    if not isinstance(digest, dict):
        return None
    line = digest.get("line")
    clean_line = _public(line) if isinstance(line, str) else None
    at = digest.get("at")
    clean_at = _public(at) if isinstance(at, str) else ""
    if not clean_at and not clean_line:
        return None
    return {"at": clean_at or "", "line": clean_line or None}



def _lane_defs(lanes_cfg):
    if not isinstance(lanes_cfg, dict):
        return []
    lanes = lanes_cfg.get("lanes")
    if not isinstance(lanes, list):
        return []
    return [lane for lane in lanes if isinstance(lane, dict)]


def build_freetier(
    lanes_cfg,
    queue,
    cooldown,
    or_quota,
    lane_day,
    grades_rows,
    catalog,
    digest,
    now=None,
    *,
    paid_slots=None,
    paid_max=PAID_MAX,
    pause_flag=False,
):
    """Build the free-tier object from already-loaded data.

    ``or_floor`` comes from
    lanes_cfg.providers.openrouter.daily_floor when that is an int, else 100.
    """
    now = _clock(now)
    remaining_by, cooldown_rows = _cooldowns(cooldown, now)
    bucket = _day_bucket(lane_day, now)
    running, escalations, holds = _running(queue)
    paused = queue.get("paused") if isinstance(queue, dict) else None
    if pause_flag:
        paused = True
    elif not isinstance(paused, bool):
        paused = False if isinstance(queue, dict) and isinstance(queue.get("jobs"), list) else None
    or_remaining, or_limit = _or_quota(or_quota)
    rows = grades_rows if isinstance(grades_rows, (list, tuple)) else []

    lanes = []
    for lane in _lane_defs(lanes_cfg):
        raw_id = lane.get("lane")
        if not isinstance(raw_id, str):
            continue
        provider = lane.get("provider")
        cool = remaining_by.get(provider, 0) if isinstance(provider, str) else 0
        job, kind = _pick_run(running.get(raw_id))
        row = lane_row(
            lane,
            job=job,
            kind=kind,
            day_used=_day_used(bucket, raw_id),
            cooldown_s=cool,
            grades=grade_summary(rows, raw_id),
        )
        if row is not None:
            lanes.append(row)

    return {
        "generated_at": _generated_at(now),
        "or_remaining": or_remaining,
        "or_limit": or_limit,
        "or_floor": _or_floor(lanes_cfg),
        "paid_slots": paid_slots,
        "paid_max": paid_max,
        "paused": paused,
        "cooldowns": cooldown_rows,
        "lanes": lanes,
        "catalog": _catalog(catalog, now),
        "escalations": _named_pairs(escalations),
        "holds": _named_pairs(holds),
        "digest": _digest(digest),
    }
