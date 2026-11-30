#!/usr/bin/env python3
"""
Usage ledger rows for finished runs (work board plan 6.2 / 13.8).

Run records are JSON dicts written by the launchers to
`~/claude-jobs/runs/<run_id>.json`. This module turns one finished run record
into a single flat ledger row and appends those rows idempotently to a JSONL
file. Python 3 stdlib only; never raises on bad input.
"""

import json
import os

# Token bucket names summed per row / per totals group.
_TOKEN_FIELDS = ("in", "out", "cache_read", "reasoning")


def _is_str(v):
    return isinstance(v, str)


def _as_int(v):
    """Int-ish value, or 0 for anything missing/wrong-typed."""
    if isinstance(v, bool):
        return 0
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return 0


def _as_bool(v):
    return v is True


def ledger_key(rec):
    """Stable key for a run record: run_id, else 'log:' + log (never job name)."""
    if not isinstance(rec, dict):
        return ""
    run_id = rec.get("run_id")
    if _is_str(run_id) and run_id:
        return run_id
    log = rec.get("log")
    if _is_str(log) and log:
        return "log:" + log
    return ""


def _sum_tokens(rec):
    """Sum token buckets over all provider blocks; returns (sums, partial)."""
    tokens = rec.get("tokens")
    sums = {f: 0 for f in _TOKEN_FIELDS}
    if not isinstance(tokens, dict) or not tokens:
        return sums, True
    partial = False
    for block in tokens.values():
        if not isinstance(block, dict):
            continue
        if _as_bool(block.get("partial")):
            partial = True
        for f in _TOKEN_FIELDS:
            sums[f] += _as_int(block.get(f))
    return sums, partial


def _cost_kind(rec):
    if rec.get("builder") == "openclaw":
        return "free"
    cost = rec.get("cost_usd")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        return "api_equiv"
    return "estimate"


def _outcome(rec):
    status = rec.get("status")
    if not _is_str(status):
        status = None
    kind = rec.get("kind")
    if not _is_str(kind):
        kind = None
    commits = rec.get("commits_on_branch")
    if isinstance(commits, bool) or not isinstance(commits, int):
        commits = 0

    if status == "ok":
        if kind == "build":
            return "ok" if commits > 0 else "no_commits"
        return "ok"
    return status or "unknown"


def ledger_row(rec):
    """One ledger row per finished run record, or None if the record cannot be
    keyed (no run_id and no log) or has not ended (no ended_at and no status).
    Never raises on bad input; wrong types are treated as missing."""
    if not isinstance(rec, dict):
        return None
    if not ledger_key(rec):
        return None

    ended_at = rec.get("ended_at")
    has_ended = _is_str(ended_at) and bool(ended_at)
    status = rec.get("status")
    has_status = _is_str(status) and bool(status)
    if not has_ended and not has_status:
        return None

    sums, partial = _sum_tokens(rec)
    started_at = rec.get("started_at")
    run_id = rec.get("run_id")

    return {
        "run_id": run_id if _is_str(run_id) else None,
        "item": rec.get("item") if _is_str(rec.get("item")) else None,
        "attempt": _as_int(rec.get("attempt")) or None,
        "kind": rec.get("kind") if _is_str(rec.get("kind")) else None,
        "builder": rec.get("builder") if _is_str(rec.get("builder")) else None,
        "model": rec.get("model") if _is_str(rec.get("model")) else None,
        "provider": rec.get("provider") if _is_str(rec.get("provider")) else None,
        "started": started_at if _is_str(started_at) else None,
        "ended": ended_at if _is_str(ended_at) else None,
        "status": status if _is_str(status) else None,
        "outcome": _outcome(rec),
        "tokens": sums,
        "cost_usd": rec.get("cost_usd")
        if isinstance(rec.get("cost_usd"), (int, float)) and not isinstance(rec.get("cost_usd"), bool)
        else None,
        "cost_kind": _cost_kind(rec),
        "partial": partial,
    }


def append_rows(path, records):
    """Idempotently append ledger rows for `records` to the JSONL file at
    `path`, keyed by ledger_key. Rows already present (same key) are skipped.
    Creates the file if missing. Returns the number of rows appended."""
    existing = set()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        old = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(old, dict):
                        key = old.get("key")
                        if _is_str(key) and key:
                            existing.add(key)
        except OSError:
            existing = set()

    appended = 0
    seen_now = set()
    with open(path, "a", encoding="utf-8") as f:
        for rec in records or []:
            row = ledger_row(rec)
            if row is None:
                continue
            key = ledger_key(rec)
            if key in existing or key in seen_now:
                continue
            row["key"] = key
            f.write(json.dumps(row, sort_keys=True) + "\n")
            existing.add(key)
            seen_now.add(key)
            appended += 1
    return appended


def totals(rows, by="builder"):
    """Group ledger rows by the field named by `by` (builder/provider/model)
    and sum jobs, ok outcomes, tokens and cost per group."""
    out = {}
    if not isinstance(rows, (list, tuple)):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = row.get(by)
        if not _is_str(key):
            key = "?"
        g = out.setdefault(
            key,
            {"jobs": 0, "ok": 0, "tokens": {f: 0 for f in _TOKEN_FIELDS}, "cost_usd": 0.0, "partial": False},
        )
        g["jobs"] += 1
        if row.get("outcome") == "ok":
            g["ok"] += 1
        toks = row.get("tokens")
        if isinstance(toks, dict):
            for f in _TOKEN_FIELDS:
                g["tokens"][f] += _as_int(toks.get(f))
        cost = row.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            g["cost_usd"] += float(cost)
        if row.get("partial") is True:
            g["partial"] = True
    return out
