#!/usr/bin/env python3
"""
Work board collector: percent complete (plan 3.4).

Pure module: receives parsed checklist rows and an ``is_ancestor(hash)``
callback. It never runs git and never opens files itself.

Run from repo root: python3 -m unittest tools/workboard/tests/test_percent.py
"""

import re

# Full token only: abc1234x is not a hash.
HASH_RE = re.compile(r"\b[0-9a-f]{7,40}\b")

# Plan 3.4 phase estimates (percent).
_PHASE_ESTIMATES = {
    "queued": 0,
    "verifying": 75,
    "gate": 80,
    "fix_needed": 70,
    "merge_test": 90,
    "merged": 95,
    "deployed": 100,
}

_BUILDING_BASE = 10
_BUILDING_SPAN = 60
_BUILDING_CAP = 70


def _hashes_in(text):
    """Return every full hex token in ``text`` (7-40 chars)."""
    if not isinstance(text, str):
        return []
    return HASH_RE.findall(text)


def verified_percent(rows, is_ancestor):
    """Percent of checklist rows that are done AND carry a verified hash.

    ``rows`` is a list of ``{"done": bool, "text": str}`` dicts. A row counts
    only when it is done, carries a ``[0-9a-f]{7,40}`` token, and
    ``is_ancestor(hash)`` is truthy. Done rows without a verified hash are
    reported as ``claimed_unverified`` (amber), never counted.
    """
    rows = list(rows or [])
    total = len(rows)
    verified = 0
    claimed_unverified = 0

    for row in rows:
        if not row.get("done"):
            # Not-done rows are never checked against the callback.
            continue
        hashes = _hashes_in(row.get("text", ""))
        ok = False
        for h in hashes:
            try:
                if is_ancestor(h):
                    ok = True
                    break
            except Exception:
                # A raising callback means "not verified" for that hash.
                continue
        if ok:
            verified += 1
        else:
            claimed_unverified += 1

    percent = (verified * 100) // total if total else 0
    return {
        "percent": percent,
        "kind": "verified",
        "total": total,
        "verified": verified,
        "claimed_unverified": claimed_unverified,
    }


def phase_percent(stage, turns=None, max_turns=None):
    """Phase estimate shown as ``~NN% est.`` when no checklist is present."""
    if stage == "building":
        try:
            max_turns = int(max_turns or 0)
        except (TypeError, ValueError):
            max_turns = 0
        if max_turns <= 0:
            percent = _BUILDING_BASE
        else:
            try:
                turns = int(turns or 0)
            except (TypeError, ValueError):
                turns = 0
            percent = _BUILDING_BASE + (_BUILDING_SPAN * turns) // max_turns
            if percent > _BUILDING_CAP:
                percent = _BUILDING_CAP
    else:
        percent = _PHASE_ESTIMATES.get(stage, 0)

    return {
        "percent": percent,
        "kind": "estimate",
        "label": "~%d%% est." % percent,
    }


def percent_for(stage, rows=None, is_ancestor=None, turns=None, max_turns=None):
    """Verified percent when rows are present, otherwise the phase estimate."""
    if rows:
        return verified_percent(rows, is_ancestor)
    return phase_percent(stage, turns=turns, max_turns=max_turns)