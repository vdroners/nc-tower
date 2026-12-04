#!/usr/bin/env python3
"""
Work board WP-D1: free-route blocks derived from the ftq state files.

Pure functions over already-loaded JSON. Nothing here opens a file, reads the
environment, or writes. Every free-text field goes through
``freetier._public`` (scrub + 140-character cap).

The rules mirror ``~/claw/freetier/model_tank.py`` so the UI never
reimplements policy: a lane is ranked after ``TIER_WINDOW`` jobs, goes into a
12 h timeout (and a probe) after 2 consecutive real failures (a failed probe
goes straight back into timeout), and is disabled on the 3rd timeout inside
7 days. Probation is lifted after ``RESTORE_STREAK`` consecutive passes.

A block whose source file is missing (None) is left out of the result. It is
never shown as an empty or zero block.

Run from repo root: python3 -m unittest tools/workboard/tests/test_freetier_testing.py
"""

try:
    from tools.workboard import freetier as _ft
except ImportError:  # pragma: no cover - run with tools/workboard on sys.path
    import freetier as _ft  # type: ignore

TIER_WINDOW = 10
FAILS_TO_TIMEOUT = 2
TIMEOUTS_TO_DISABLE = 3
TIMEOUT_WINDOW_S = 7 * 86400
RESTORE_STREAK = 5

MAX_TIERS = 40
MAX_CASCADE = 20
MAX_TIMEOUTS = 40
MAX_TESTING = 40
MAX_RESETS = 30
MAX_QUEUE_NEXT = 10
MAX_LADDER_JOBS = 20
MAX_HANDOFFS = 10

_JOB_KEEP = ("id", "state", "repo", "branch", "base", "current_lane")
_QUEUE_STATES_NEXT = ("pending", "blocked_input", "hold_ready", "needs_rebase", "needs_alfred",
                      "paid_wait")


def _iso(value):
    """Epoch float or wall-clock string to ISO-8601 (Pacific). None if unreadable."""
    stamp = _ft._parse_epoch(value)
    if stamp is None:
        return None
    return _ft._generated_at(stamp)


def _text(value, cap=_ft.CAP):
    return _ft._public(value, cap) if isinstance(value, str) else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _lane_name(value):
    return _text(value, 60) if isinstance(value, str) else None


def slim_queue(queue):
    """Keep only what the free-route view needs from the (multi-MB) ftq queue.

    Job bodies, histories, notes and test output are dropped here so the
    collector cache stays small. Terminal rows keep only id and state.
    """
    if not isinstance(queue, dict):
        return {}
    out = {"jobs": []}
    if isinstance(queue.get("paused"), bool):
        out["paused"] = queue["paused"]
    for job in _rows(queue.get("jobs")):
        row = {k: job[k] for k in _JOB_KEEP if isinstance(job.get(k), str)}
        state = job.get("state")
        if state in ("merged", "done"):
            row = {k: row[k] for k in ("id", "state") if k in row}
        else:
            run = job.get("run")
            if isinstance(run, dict):
                row["run"] = {k: run[k] for k in ("kind", "lane", "provider", "started")
                              if isinstance(run.get(k), str)}
                hand = [{k: h[k] for k in ("t", "lane", "kind") if isinstance(h.get(k), str)}
                        for h in _rows(job.get("handoffs"))][-MAX_HANDOFFS:]
                row["handoffs"] = hand
            for key in ("last_error", "notes", "why"):
                if isinstance(job.get(key), str) and job[key].strip():
                    row["reason"] = job[key].strip()[:200]
                    break
        out["jobs"].append(row)
    return out


def _tiers(test_queue, now):
    if not isinstance(test_queue, dict) or not isinstance(test_queue.get("tier"), list):
        return None
    rows = []
    for row in _rows(test_queue["tier"]):
        lane = _lane_name(row.get("lane"))
        if not lane:
            continue
        rate = _ft._as_float(row.get("rate"))
        rows.append({
            "lane": lane,
            "rate": rate,
            "passes": _ft._as_int(row.get("passes")),
            "jobs": _ft._as_int(row.get("jobs")),
            "model": _text(row.get("model")),
            "enabled": row.get("enabled") is not False,
        })
    # Best rate first. Ties keep the file order (sort is stable).
    rows.sort(key=lambda r: -(r["rate"] if r["rate"] is not None else -1.0))
    for rank, row in enumerate(rows[:MAX_TIERS], 1):
        row["rank"] = rank
    return rows[:MAX_TIERS]


def _cascade(rows, now):
    if rows is None:
        return None
    out = []
    for row in _rows(rows)[-MAX_CASCADE:]:
        reset = _ft._as_float(row.get("reset_s"))
        out.append({
            "t": _iso(row.get("t")),
            "event": _text(row.get("event"), 40),
            "action": _text(row.get("action"), 40),
            "lane": _lane_name(row.get("lane")),
            "job": _text(row.get("job"), 80),
            "kind": _text(row.get("kind"), 40),
            "reset_s": reset,
            "source": _text(row.get("source"), 40),
            "reason": _text(row.get("reason")),
        })
    return out


def _recent_timeouts(rec, now):
    return [t for t in (_ft._as_float(x) for x in (rec.get("timeouts") or []))
            if t is not None and now - t < TIMEOUT_WINDOW_S]


def _timeout_rows(timeouts, probation, now):
    if not isinstance(timeouts, dict):
        return None
    prob = _dict(_dict(probation).get("lanes"))
    out = []
    for lane, rec in sorted(_dict(timeouts.get("lanes")).items()):
        if not isinstance(rec, dict) or not isinstance(lane, str):
            continue
        until = _ft._as_float(rec.get("timeout_until"))
        fails = _ft._as_int(rec.get("consec_fail")) or 0
        probe = rec.get("probe_pending") is True
        disabled = rec.get("disabled") is True
        if not (probe or disabled or fails or (until and until > now)):
            continue
        out.append({
            "lane": _lane_name(lane),
            "until": _iso(until) if until else None,
            "remaining_s": max(0, int(until - now)) if until and until > now else 0,
            "probe_pending": probe,
            "disabled": disabled,
            "consec_fail": fails,
            "last_kind": _text(_dict(prob.get(lane)).get("last_kind"), 40),
        })
    return out[:MAX_TIMEOUTS]


def _resets(cache, now):
    if not isinstance(cache, dict):
        return None
    out = []
    for key, rec in cache.items():
        if not isinstance(rec, dict) or not isinstance(key, str):
            continue
        until = _ft._as_float(rec.get("until"))
        out.append({
            "key": _text(key, 80),
            "kind": _text(rec.get("kind"), 40),
            "until": _iso(until) if until else None,
            "remaining_s": max(0, int(until - now)) if until else None,
            "source": _text(rec.get("source"), 40),
        })
    out.sort(key=lambda r: (r["until"] is None, r["until"] or ""))
    return out[:MAX_RESETS]


def _queue_block(queue):
    jobs = queue.get("jobs") if isinstance(queue, dict) else None
    if not isinstance(jobs, list):
        return None
    counts, nxt = {}, []
    for job in _rows(jobs):
        state = job.get("state") if isinstance(job.get("state"), str) else "unknown"
        counts[state] = counts.get(state, 0) + 1
        if state in _QUEUE_STATES_NEXT and len(nxt) < MAX_QUEUE_NEXT:
            nxt.append({"id": _text(job.get("id"), 80), "state": _text(state, 40),
                        "reason": _text(job.get("reason"))})
    return {"counts": counts, "next": nxt}


def _testing(test_queue, probation, timeouts, tiers, now):
    """One row per lane that is being tested, on probation, in timeout, or probe-pending."""
    order = test_queue.get("order") if isinstance(test_queue, dict) else None
    tier_by = {t["lane"]: t for t in (tiers or [])}
    prob = _dict(_dict(probation).get("lanes"))
    tmo = _dict(_dict(timeouts).get("lanes"))
    lanes = []
    for lane in (order if isinstance(order, list) else []):
        if isinstance(lane, str) and lane not in lanes:
            lanes.append(lane)
    for lane, row in tier_by.items():
        if (row["jobs"] or 0) < TIER_WINDOW or not row["enabled"]:
            if lane not in lanes:
                lanes.append(lane)
    for lane, rec in prob.items():
        if isinstance(lane, str) and isinstance(rec, dict) and lane not in lanes:
            streak = _ft._as_int(rec.get("consec_ok")) or 0
            if streak < RESTORE_STREAK and (lane in tier_by or lane in tmo):
                lanes.append(lane)
    for lane, rec in tmo.items():
        if isinstance(lane, str) and isinstance(rec, dict) and lane not in lanes:
            if rec.get("probe_pending") is True or rec.get("disabled") is True:
                lanes.append(lane)
    out = []
    for lane in lanes:
        tier, trec, prec = tier_by.get(lane), _dict(tmo.get(lane)), _dict(prob.get(lane))
        recent = _recent_timeouts(trec, now)
        until = _ft._as_float(trec.get("timeout_until"))
        in_timeout = bool(until and until > now)
        probe = trec.get("probe_pending") is True
        fails = _ft._as_int(trec.get("consec_fail")) or 0
        streak = _ft._as_int(prec.get("consec_ok"))
        disabled = trec.get("disabled") is True or bool(tier and not tier["enabled"])
        on_prob = lane in prob and (streak or 0) < RESTORE_STREAK
        if disabled:
            state = "disabled"
        elif in_timeout:
            state = "timeout"
        elif probe:
            state = "probe_pending"
        elif on_prob and lane not in (order or []):
            state = "probation"
        else:
            state = "testing"
        done = (tier["jobs"] if tier and tier["jobs"] is not None else 0)
        passes = tier["passes"] if tier else None
        fails_total = (done - passes) if passes is not None else None
        out.append({
            "lane": _lane_name(lane),
            "model": tier["model"] if tier else None,
            "state": state,
            "jobs_done": done,
            "jobs_target": TIER_WINDOW,
            "passes": passes,
            "fails": fails_total,
            "distance": {
                "to_ranked": max(0, TIER_WINDOW - done),
                # A pending probe fails straight into timeout: one failure left.
                "to_timeout": None if disabled or in_timeout else (
                    1 if probe else max(0, FAILS_TO_TIMEOUT - fails)),
                "to_disabled": None if disabled else max(0, TIMEOUTS_TO_DISABLE - len(recent)),
            },
            "probe_pending": probe,
            "probe_job": _text(prec.get("probe_job"), 80),
            "timeout_until": _iso(until) if in_timeout else None,
            "consec_fail": fails,
            "consec_ok": streak,
            "timeouts_in_7d": len(recent),
        })
    return out[:MAX_TESTING]


def _summary(lanes, tiers, testing, timeouts, resets, now):
    active = sum(1 for lane in lanes if isinstance(lane, dict) and lane.get("job"))
    cand = []
    for row in (resets or []):
        if row.get("until") and (row.get("remaining_s") or 0) > 0:
            cand.append((row["remaining_s"], row.get("key"), row))
    for row in (timeouts or []):
        if row.get("until") and (row.get("remaining_s") or 0) > 0:
            cand.append((row["remaining_s"], row.get("lane"), dict(row, source="timeout")))
    nxt = None
    if cand:
        remaining, name, row = min(cand, key=lambda c: c[0])
        nxt = {"provider": name, "until": row["until"], "remaining_s": remaining,
               "source": row.get("source")}
    top = next((t for t in (tiers or []) if t["enabled"]), None)
    return {
        "active": active,
        "testing": sum(1 for r in testing if r["state"] in ("testing", "probation", "probe_pending")),
        "timeout": sum(1 for r in testing if r["state"] == "timeout"),
        "next_reset": nxt,
        "top_ranked": ({"lane": top["lane"], "model": top["model"], "rate": top["rate"]}
                       if top else None),
    }


def _ladder(tiers, testing, queue, cascade_rows, now):
    state_by = {r["lane"]: r["state"] for r in testing}
    jobs = []
    running = {}
    for job in _rows(_dict(queue).get("jobs")):
        run = job.get("run")
        if not isinstance(run, dict) or run.get("kind") not in ("build", "gate"):
            continue
        lane = _lane_name(run.get("lane"))
        if lane:
            running.setdefault(lane, job.get("id"))
        if len(jobs) < MAX_LADDER_JOBS:
            jobs.append((job, lane))
    rungs = []
    for t in tiers or []:
        lane = t["lane"]
        st = state_by.get(lane)
        status = ("running" if lane in running else
                  st if st in ("timeout", "disabled", "probe_pending", "probation") else
                  "ready")
        rungs.append({"lane": lane, "model": t["model"], "rank": t["rank"], "status": status})
    cas = [r for r in _rows(cascade_rows) if r.get("event") == "limit"]
    out_jobs = []
    for job, lane in jobs:
        mine = [r for r in cas if r.get("job") == job.get("id")][-MAX_HANDOFFS:]
        hand = []
        for i, row in enumerate(mine):
            frm = _lane_name(row.get("lane"))
            action = "wait" if row.get("action") == "wait" else "handoff"
            if action == "wait":
                to = frm
            else:
                later = [_lane_name(r.get("lane")) for r in mine[i + 1:]
                         if _lane_name(r.get("lane")) != frm]
                to = later[0] if later else lane
            hand.append({"from": frm, "to": to, "action": action,
                         "reason": _text(row.get("reason")), "t": _iso(row.get("t"))})
        out_jobs.append({"id": _text(job.get("id"), 80), "lane": lane, "handoffs": hand})
    return {"rungs": rungs, "jobs": out_jobs}


def build_blocks(test_queue, probation, timeouts, reset_cache, cascade_rows, queue, lanes, now=None):
    """Return the new freetier blocks. A None source leaves its block out.

    ``queue`` is the slimmed queue (``slim_queue``). ``lanes`` is the already
    built ``freetier.lanes`` list so busy counts match the lane rows.
    """
    now = _ft._clock(now)
    blocks = {}
    tiers = _tiers(test_queue, now)
    cascade = _cascade(cascade_rows, now)
    tmo_rows = _timeout_rows(timeouts, probation, now)
    resets = _resets(reset_cache, now)
    queue_block = _queue_block(queue)
    for name, value in (("tiers", tiers), ("cascade", cascade), ("timeouts", tmo_rows),
                        ("resets", resets), ("queue", queue_block)):
        if value is not None:
            blocks[name] = value
    if test_queue is not None or probation is not None or timeouts is not None:
        testing = _testing(test_queue, probation, timeouts, tiers, now)
        blocks["testing"] = testing
        blocks["summary"] = _summary(lanes, tiers, testing, tmo_rows, resets, now)
        if tiers is not None:
            blocks["ladder"] = _ladder(tiers, testing, queue, cascade_rows, now)
    return blocks
