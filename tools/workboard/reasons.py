#!/usr/bin/env python3
"""
Work board problem causes ("Problems and escalations with reasons").

Classifies failure rows (grade CSV row, queue job, or done.log entry) into a fixed
set of causes so the work board can show "what went wrong" and "what Alfred does
next" per cause group.

PURE module: Python 3 stdlib only, no file I/O, no clock, no subprocess, no network.
`now` is always passed in (epoch seconds); item timestamps are epoch seconds too.

CAUSES = ("rate_limit", "request_too_large", "denied_exec", "empty_reply", "no_commits", "tests_failed",
          "merge_conflict", "merge_test_failed", "gate_failed", "gate_fix_needed", "timeout", "blocked_input",
          "incomplete_unverified", "provider_error", "unknown")

def classify(row):
    # row: dict with any of "outcome", "reason", "status", "note", "gate_verdict", "step".
    # -> {"cause", "label", "next_step"}. Anything unmatched -> cause "unknown" with label
    # "unclassified: <outcome>/<reason>" (never dropped, never "ok").
def group(items, now):
    # items: list of {"job", "ts_epoch", "row": {...}, "review_path": str|None}
    # -> list of {"cause", "label", "count", "jobs", "oldest_age_text", "newest_age_text",
    #             "next_step", "review_paths"} sorted by severity then count; the same
    #             job+cause is deduped (counted once). Missing/unreadable ts -> "age unknown".
"""

CAUSES = (
    "rate_limit", "request_too_large", "denied_exec", "empty_reply", "no_commits", "tests_failed",
    "merge_conflict", "merge_test_failed", "gate_failed", "gate_fix_needed", "timeout", "blocked_input",
    "incomplete_unverified", "provider_error", "unknown",
)

# Most severe first; group() lists causes in this order, ties by job count (desc).
SEVERITY = {
    "blocked_input": 0, "merge_conflict": 1, "merge_test_failed": 2, "tests_failed": 3,
    "gate_failed": 4, "gate_fix_needed": 5, "denied_exec": 6, "request_too_large": 7,
    "unknown": 8, "timeout": 9, "provider_error": 10, "empty_reply": 11, "rate_limit": 12,
    "no_commits": 13, "incomplete_unverified": 14,
}

LABELS = {
    "rate_limit": "provider rate limit",
    "request_too_large": "request too large (context overflow)",
    "denied_exec": "sandbox denied exec",
    "empty_reply": "empty reply from model",
    "no_commits": "no commits produced",
    "tests_failed": "tests failed",
    "merge_conflict": "merge conflict",
    "merge_test_failed": "merge tests failed",
    "gate_failed": "gate failed",
    "gate_fix_needed": "gate fix needed",
    "timeout": "timeout",
    "blocked_input": "blocked on missing input",
    "incomplete_unverified": "built but incomplete, unverified",
    "provider_error": "provider error",
    "unknown": "unclassified",
}

NEXT_STEPS = {
    "rate_limit": "waits for the provider; no action",
    "request_too_large": "lane needs the lite profile (P6a)",
    "denied_exec": "check the sandbox command and rerun the step",
    "empty_reply": "rerun the step on the same lane",
    "no_commits": "inspect the builder log; rerun or reassign the job",
    "tests_failed": "fix the failing tests, then rerun the suite",
    "merge_conflict": "rebase or rebuild on current main",
    "merge_test_failed": "rerun the merge suite after the conflict fix",
    "gate_failed": "check the gate verdict, then retry the round",
    "gate_fix_needed": "fix round on the best free lane (A3)",
    "timeout": "rerun the step with a longer window",
    "blocked_input": "supply the missing input to unblock the job",
    "incomplete_unverified": "verify the build before trusting it",
    "provider_error": "retry later or switch provider",
    "unknown": "triage manually; add a classifier rule if the pattern repeats",
}

_FIELDS = ("outcome", "reason", "status", "note", "gate_verdict", "step")


def _field(row, name):
    value = row.get(name) if isinstance(row, dict) else None
    return value.strip() if isinstance(value, str) else ""


def _norm(text):
    """Lowercase and normalize separators so 'FIX NEEDED' == 'fix_needed' == 'fix-needed'."""
    return text.lower().replace("-", "_").replace(" ", "_")


def classify(row):
    """Map one row to {"cause", "label", "next_step"}; unmatched rows stay visible as unknown."""
    fields = {name: _norm(_field(row, name)) for name in _FIELDS}
    joined = " ".join(fields[name] for name in _FIELDS)
    note = fields["note"]

    def has(*needles):
        return any(needle in joined for needle in needles)

    if "denied_exec" in fields["reason"] + " " + fields["outcome"]:
        cause = "denied_exec"
    elif has("empty_reply"):
        cause = "empty_reply"
    elif has("request_too_large", "context_overflow", "context_window") or "413" in note:
        cause = "request_too_large"
    elif has("rate_limit", "throttled", "provider_wait") or "429" in note:
        cause = "rate_limit"
    elif has("merge_conflict", "conflict"):
        cause = "merge_conflict"
    elif has("merge_test_failed"):
        cause = "merge_test_failed"
    elif has("tests_failed", "test_failed") or ("test" in joined and "fail" in joined):
        cause = "tests_failed"
    elif has("fix_needed"):
        cause = "gate_fix_needed"
    elif has("gate_failed"):
        cause = "gate_failed"
    elif has("no_commits"):
        cause = "no_commits"
    elif has("timeout", "timed_out"):
        cause = "timeout"
    elif has("blocked_input", "awaiting_input") or ("blocked" in joined and "input" in joined):
        cause = "blocked_input"
    elif has("incomplete_unverified") or ("incomplete" in joined and "unverified" in joined):
        cause = "incomplete_unverified"
    elif has("provider_error") or ("provider" in joined and "error" in joined):
        cause = "provider_error"
    else:
        outcome_raw = _field(row, "outcome")
        reason_raw = _field(row, "reason")
        return {
            "cause": "unknown",
            "label": "unclassified: {}/{}".format(outcome_raw or "-", reason_raw or "-"),
            "next_step": NEXT_STEPS["unknown"],
        }
    return {"cause": cause, "label": LABELS[cause], "next_step": NEXT_STEPS[cause]}


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _age_text(ts, now):
    """Human-readable age; missing or unreadable (future > 60 s) timestamps say 'age unknown'."""
    if ts is None or now is None:
        return "age unknown"
    delta = now - ts
    if delta < -60:
        return "age unknown"
    if delta < 0:
        delta = 0
    if delta < 60:
        return "just now"
    minutes = int(delta // 60)
    if minutes < 60:
        return "{} min ago".format(minutes)
    hours = minutes // 60
    mins = minutes % 60
    if hours < 24:
        if mins == 0:
            return "{} h ago".format(hours)
        return "{} h {} min ago".format(hours, mins)
    days = hours // 24
    hours = hours % 24
    if hours == 0:
        return "{} d ago".format(days)
    return "{} d {} h ago".format(days, hours)


def group(items, now):
    """Group classified items by cause, deduped per job+cause, sorted by severity then count."""
    if not isinstance(items, list):
        return []
    now_num = _num(now)
    buckets = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        row = item.get("row")
        result = classify(row if isinstance(row, dict) else {})
        job = item.get("job")
        if isinstance(job, str):
            job = job.strip() or "unknown"
        elif job is None:
            job = "unknown"
        else:
            job = str(job)
        review = item.get("review_path")
        review = review.strip() if isinstance(review, str) else ""
        buckets.setdefault(result["cause"], (result, []))[1].append(
            {"job": job, "ts": _num(item.get("ts_epoch")), "review": review}
        )
    grouped = []
    for cause, (result, entries) in buckets.items():
        newest_first = sorted(entries, key=lambda e: (e["ts"] is None, -(e["ts"] or 0.0)))
        jobs, review_paths = [], []
        for entry in newest_first:
            if entry["job"] not in jobs:
                jobs.append(entry["job"])
            if entry["review"] and entry["review"] not in review_paths:
                review_paths.append(entry["review"])
        stamps = [e["ts"] for e in entries if e["ts"] is not None]
        grouped.append({
            "cause": cause,
            "label": result["label"],
            "count": len(jobs),
            "jobs": jobs,
            "oldest_age_text": _age_text(min(stamps), now_num) if stamps else "age unknown",
            "newest_age_text": _age_text(max(stamps), now_num) if stamps else "age unknown",
            "next_step": result["next_step"],
            "review_paths": review_paths,
        })
    grouped.sort(key=lambda g: (SEVERITY.get(g["cause"], 99), -g["count"], g["cause"]))
    return grouped
