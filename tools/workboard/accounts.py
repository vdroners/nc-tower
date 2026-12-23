#!/usr/bin/env python3
"""Work board ``accounts[]`` block (WP-D3).

Accounts: p1, p2, codex, cursor, supergrok, free, plus codex_p2, google_agy and
agy_p2 when the lane policy or a live lock shows that profile. Derived from
inputs the collector already read. The file reads here are the checked-in rate
table, the per-account overage approval files, the dispatcher's lane policy
(slot settings) and the slot locks next to the approvals dir (which carry the
Codex and Antigravity profiles). All are bounded reads.

Real figures (``usage``, ``cost.today_usd/week_usd/overage_usd``) and the
labelled API-equivalent ``cost.estimate_usd`` are separate keys and never
substitute for each other. Unknown is ``None``, never 0 (traps 15, 16, WT-15).
"""

import importlib.util
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import locks
import scrub

PT = ZoneInfo("America/Los_Angeles")
DAY_S = 86400
OVERAGE_MAX_S = 12 * 3600
EXPIRING_S = 15 * 60
ESTIMATE_LABEL = "estimate"
BASIS_VALUES = ("api_equiv", "estimate", "free", "unknown")
OVERAGE_STATES = ("never", "off", "on", "expiring")
RATES_PATH = Path(__file__).resolve().parent / "rates.json"
POLICY_PATH = None  # override; default is under the home that holds the jobs dir
POLICY_MAX_BYTES = 1_048_576

ACCOUNTS = (
    {"id": "p1", "label": "Claude p1", "plan": "Team", "lanes": ("claude_p1",), "capable": False},
    {"id": "p2", "label": "Claude p2", "plan": "Pro", "lanes": ("claude_p2",), "capable": True},
    {"id": "codex", "label": "Codex", "plan": "Codex", "lanes": ("codex",), "capable": True},
    # capable None: whether profile 2 may use overage is not reported anywhere read here.
    {"id": "codex_p2", "label": "Codex p2", "plan": "Codex", "lanes": ("codex_p2",), "capable": None},
    {"id": "google_agy", "label": "Antigravity", "plan": "Antigravity", "lanes": ("google_agy",),
     "capable": None},
    {"id": "agy_p2", "label": "Antigravity p2", "plan": "Antigravity", "lanes": ("agy_p2",), "capable": None},
    {"id": "cursor", "label": "Cursor", "plan": "Cursor", "lanes": ("cursor",), "capable": True},
    {"id": "supergrok", "label": "SuperGrok", "plan": "SuperGrok",
     "lanes": ("supergrok", "supergrok_p1"), "capable": False},
    {"id": "free", "label": "Free lanes", "plan": "Free", "lanes": (), "capable": False},
)
_ITEM_ACCOUNT = {"claude p1": "p1", "claude p2": "p2", "supergrok": "supergrok",
                 "codex": "codex", "cursor": "cursor", "free lane": "free"}
_PROVIDER = {"p1": "claude-p1", "p2": "claude-p2", "codex": "codex",
             "cursor": "cursor", "supergrok": "grok"}
# Stages of a job that finished successfully. ``verifying`` is a finished build
# (or passed review) waiting for review, merge or handback.
_ENDED_OK = ("verifying", "merged", "deployed")
# Stages of a job that ended in failure. Stalled and orphaned jobs have not ended.
_ENDED_FAILED = ("failed", "fix_needed")
# Accounts known only from the lane policy and locks: finished jobs do not name them.
_LOCK_ONLY = ("codex_p2", "google_agy", "agy_p2")


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat() if epoch is not None else None


def _parse_time(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) else None
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=PT)).timestamp()


def load_rates(path=None):
    """Rate table or ``{}`` when missing or malformed (estimate then null)."""
    try:
        with open(path or RATES_PATH, "rb") as handle:
            data = json.loads(handle.read(65536))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("models"), dict) else {}


def _rate_for(rates, model):
    if not isinstance(model, str):
        return None
    models = rates.get("models") or {}
    best = None
    for prefix, row in models.items():
        if model.lower().startswith(prefix.lower()) and isinstance(row, dict) \
                and (best is None or len(prefix) > len(best[0])):
            best = (prefix, row)
    if best is None:
        return None
    rate_in, rate_out = _num(best[1].get("in")), _num(best[1].get("out"))
    return (rate_in, rate_out) if rate_in is not None and rate_out is not None else None


_APPROVAL_READER = Path(__file__).resolve().parent / "launcher" / "overage_approval.py"
_APPROVAL_ALIAS = "_wb_overage_approval"


def _approval_reader():
    """tools/workboard/launcher/overage_approval.py, the one reader the launch guards use.

    Loaded by path next to this file (same style as runner._load_py), so it does
    not depend on PYTHONPATH. A failed load is not cached and raises.
    """
    module = sys.modules.get(_APPROVAL_ALIAS)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(_APPROVAL_ALIAS, _APPROVAL_READER)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {_APPROVAL_READER}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_APPROVAL_ALIAS] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(_APPROVAL_ALIAS, None)
        raise
    return module


def overage_state(account, capable, approvals_dir, now):
    """``{capable, state, until, remaining_s}``; fails closed.

    p1 (or any non-capable account) is ``never`` and its approval file is not
    even read. Otherwise the launch guards' reader (overage_approval.check)
    decides: approved is ``on``, or ``expiring`` within EXPIRING_S of its until;
    any refusal, and any load or reader error, is ``off`` (WT-14: the board shows
    exactly what the guards honour).
    """
    never = {"capable": False, "state": "never", "until": None, "remaining_s": None}
    if account == "p1" or not capable:
        return never
    off = {"capable": True, "state": "off", "until": None, "remaining_s": None}
    if approvals_dir is None:
        return off
    try:
        ok, _why, until = _approval_reader().check(account, now=now, approvals_dir=os.fspath(approvals_dir))
    except Exception:
        return off
    if ok is not True or isinstance(until, bool) or not isinstance(until, (int, float)) \
            or not math.isfinite(until) or until <= now or until - now > OVERAGE_MAX_S:
        return off
    remaining = int(math.ceil(until - now))
    state = "expiring" if remaining <= EXPIRING_S else "on"
    return {"capable": True, "state": state, "until": _iso(until), "remaining_s": remaining}


def _slot_count(slots):
    """Jobs one lane may hold at once: ``total``, else build + review; None if unknown."""
    if not isinstance(slots, dict):
        return None
    keys = ("total",) if "total" in slots else ("build", "review")
    values = [slots.get(key) for key in keys]
    if any(type(value) is not int or value < 0 for value in values):
        return None
    return sum(values)


def _lanes(jobs_dir):
    """The dispatcher policy's ``lanes`` mapping, or ``{}`` when unreadable."""
    path = POLICY_PATH
    if path is None and jobs_dir is not None:
        path = Path(jobs_dir).parent / ".config" / "dispatcher" / "policy.yaml"
    if path is None:
        return {}
    try:
        import yaml

        with open(path, "rb") as handle:
            raw = handle.read(POLICY_MAX_BYTES + 1)
        if len(raw) > POLICY_MAX_BYTES:
            return {}
        lanes = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))["lanes"]
        return {name: lane for name, lane in lanes.items() if isinstance(lane, dict)}
    except Exception:  # missing module, file or shape: nothing is reported
        return {}


def _limit(lanes, names):
    """Summed slot limit of an account's lanes, or None if any is unknown."""
    counts = [_slot_count((lanes.get(name) or {}).get("slots")) for name in names]
    return sum(counts) if counts and None not in counts else None


def _lock_running(jobs_dir):
    """Live locks per lock-only account, or ``{}`` with no jobs dir.

    Profile 2 tags are ``codex:p2:<job>`` and ``agy:p2:<job>``; ``agy:<job>`` is
    Antigravity profile 1.
    """
    if jobs_dir is None or not Path(jobs_dir).is_dir():
        return {}
    counts = dict.fromkeys(_LOCK_ONLY, 0)
    for slot in locks.read_slots(os.fspath(jobs_dir)):
        second = str(slot["job"]).startswith("p2:")
        key = None
        if slot["builder"] == "codex":
            key = "codex_p2" if second else None
        elif slot["builder"] == "agy":
            key = "agy_p2" if second else "google_agy"
        if key and slot["alive"]:
            counts[key] += 1
    return counts


def _reset_iso(text, now):
    """Cursor's ``Sat Dec 5 09:31 PT`` as ISO; other text is returned unchanged.

    A note after ``PT`` (the collector's real value has one) is dropped.

    The text has no year: take the nearest one whose weekday matches.
    """
    found = re.fullmatch(r"([A-Z][a-z]{2}) ([A-Z][a-z]{2} \d{1,2} \d{1,2}:\d{2}) PT(?:\s.*)?", text.strip())
    if not found:
        return text
    year = datetime.fromtimestamp(now, PT).year
    matches = []
    for candidate in (year - 1, year, year + 1):
        try:
            parsed = datetime.strptime(f"{candidate} {found[2]}", "%Y %b %d %H:%M").replace(tzinfo=PT)
        except ValueError:
            continue
        if parsed.strftime("%a") == found[1]:
            matches.append(parsed.timestamp())
    return _iso(min(matches, key=lambda stamp: abs(stamp - now))) if matches else text


def _expire(window, now):
    """A reading taken before a reset that has passed says nothing about now."""
    reset = _parse_time(window["resets_at"])
    if reset is not None and reset <= now:
        window.update(pct=None, stale=True)
    return window


def _window(label, pct, resets_at, source, stale):
    value = None if pct is None else round(pct, 1)  # already 0-100
    return {"label": label, "pct": None if stale else value, "resets_at": resets_at,
            "source": source, "stale": bool(stale or value is None)}


def _windows(account, claude, pools, now):
    if account in ("p1", "p2"):
        profile = ((claude or {}).get("profiles") or {}).get(account)
        if not isinstance(profile, dict):
            return [_window(label, None, None, None, True) for label in ("5 h", "7 d")]
        stale = bool(profile.get("stale"))
        resets = profile.get("resets") or {}
        return [_window(label, None if _num(profile.get(key)) is None else _num(profile.get(key)) * 100,
                        resets.get(key), "usage-probe", stale)
                for label, key in (("5 h", "five_hour"), ("7 d", "seven_day"))]
    if account == "cursor":
        pool = next((p for p in pools or [] if isinstance(p, dict) and p.get("id") == "cursor-pool"), None)
        if pool is None:
            return [_window("pool", None, None, None, True)]
        pct = _num(pool.get("pct"))
        resets = pool.get("resets")
        resets = _reset_iso(scrub.scrub_line(resets), now) if isinstance(resets, str) else None
        win = {"label": "pool", "pct": pct, "resets_at": resets, "source": "cursor-pool",
               "stale": bool(pool.get("stale")) or pct is None}
        return [win]
    if account in ("codex", "supergrok", *_LOCK_ONLY):
        return [_window("usage", None, None, None, True)]
    return []


def _items_by_account(items, now):
    today = datetime.fromtimestamp(now, PT).date()
    week_start = today.toordinal() - today.weekday()
    groups = {spec["id"]: [] for spec in ACCOUNTS}
    for item in items or []:
        key = _ITEM_ACCOUNT.get(item.get("account")) if isinstance(item, dict) else None
        started = _parse_time(item.get("started_at")) if key else None
        if key is None or started is None or started > now:
            continue
        # A profile 2 job (``p2:`` slot name) is only visible while it runs, so it
        # must not be counted under profile 1.
        if key == "codex" and str(item.get("id")).startswith("p2:"):
            continue
        date = datetime.fromtimestamp(started, PT).date()
        in_week = date.toordinal() >= week_start
        # A job started Sunday night can still finish today.
        if in_week or _finished_today(item, now):
            groups[key].append((date == today, in_week, item))
    return groups


def _finished_ok(item):
    """Landed or review-passed jobs are ok; unverified ticks only veto an unreviewed build."""
    stage = item.get("stage")
    if stage not in _ENDED_OK or item.get("problem"):
        return False
    return stage != "verifying" or item.get("verdict") == "PASS" or not item.get("claimed_unverified")


def _finished_today(item, now):
    started, elapsed = _parse_time(item.get("started_at")), _num(item.get("elapsed_s"))
    if elapsed is None or not (_finished_ok(item) or item.get("stage") in _ENDED_FAILED):
        return False
    return datetime.fromtimestamp(started + elapsed, PT).date() == datetime.fromtimestamp(now, PT).date()


def _sum(values):
    values = [v for v in values if v is not None]
    return math.fsum(values) if values else None


def _estimate(today_items, rates):
    """USD estimate for today's items, or None if any item cannot be priced."""
    parts = []
    for item in today_items:
        tokens = item.get("tokens") if isinstance(item.get("tokens"), dict) else {}
        t_in, t_out = tokens.get("in"), tokens.get("out")
        if t_in is None and t_out is None:
            continue
        rate = _rate_for(rates, item.get("model"))
        if rate is None or t_in is None or t_out is None:
            return None
        parts.append((t_in * rate[0] + t_out * rate[1]) / 1_000_000)
    return round(math.fsum(parts), 4) if parts else None


def build_accounts(now, claude=None, providers=None, pools=None, items=None,
                   running=None, approvals_dir=None, rates=None):
    """Return the account list. ``running`` maps account id -> live lock count."""
    rates = load_rates() if rates is None else rates
    running = running or {}
    groups = _items_by_account(items, now)
    by_provider = {p.get("id"): p for p in providers or [] if isinstance(p, dict)}
    jobs_dir = None if approvals_dir is None else Path(approvals_dir).parent
    lanes = _lanes(jobs_dir)
    locked = _lock_running(jobs_dir)
    used = {spec["id"]: int(running.get(spec["id"], 0)) for spec in ACCOUNTS}
    # The collector counts both Codex profiles as "codex".
    used["codex"] = max(0, used["codex"] - locked.get("codex_p2", 0))
    used.update({aid: locked.get(aid) for aid in _LOCK_ONLY})
    rows = []
    for spec in ACCOUNTS:
        aid = spec["id"]
        if aid in _LOCK_ONLY and aid not in lanes and not locked.get(aid):
            continue
        entries = groups[aid]
        today_items = [item for is_today, _, item in entries if is_today]
        windows = [_expire(w, now) for w in _windows(aid, claude, pools, now)]
        fresh = [w["pct"] for w in windows if w["pct"] is not None]
        t_in = _sum([(i.get("tokens") or {}).get("in") for i in today_items])
        t_out = _sum([(i.get("tokens") or {}).get("out") for i in today_items])
        tokens = {"in": int(t_in) if t_in is not None else None,
                  "out": int(t_out) if t_out is not None else None}
        counted = [i for is_today, _, i in entries if is_today or _finished_today(i, now)]
        jobs = {"today": len(counted),
                "ok": sum(_finished_ok(i) for i in counted),
                "failed": sum(bool(i.get("problem")) for i in counted)}
        if aid in _LOCK_ONLY:  # finished jobs do not record these profiles
            jobs = dict.fromkeys(jobs)
        estimate = None if aid == "free" else _estimate(today_items, rates)
        if aid == "free":
            basis = "free"
        elif estimate is not None:
            basis = "api_equiv"
        else:
            basis = "unknown"
        provider = by_provider.get(_PROVIDER.get(aid)) or {}
        state = provider.get("state") if isinstance(provider.get("state"), str) else "unknown"
        rows.append({
            "id": aid, "label": spec["label"], "plan": spec["plan"],
            "concurrency": {"used": used[aid], "max": _limit(lanes, spec["lanes"])},
            "windows": windows,
            "overage": None if spec["capable"] is None
            else overage_state(aid, spec["capable"], approvals_dir, now),
            "usage": {"pct": max(fresh) if fresh else None, "jobs": jobs["today"],
                      "tokens": (tokens["in"] or 0) + (tokens["out"] or 0)
                      if tokens["in"] is not None or tokens["out"] is not None else None,
                      "overage_usd": None},
            "cost": {"today_usd": _sum([i.get("cost_usd") for i in today_items]),
                     "week_usd": _sum([i.get("cost_usd") for _, in_week, i in entries if in_week]),
                     "overage_usd": None,
                     "estimate_usd": estimate, "estimate_label": ESTIMATE_LABEL,
                     "basis": basis, "as_of": rates.get("as_of") if isinstance(rates.get("as_of"), str) else None},
            "tokens": tokens, "jobs": jobs, "state": state,
        })
    return rows
