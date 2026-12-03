# -*- coding: utf-8 -*-
"""
tools/workboard/reasons.py
Pure module for classifying job/row causes and grouping them with age text and severity ordering.
"""

from datetime import datetime, timezone

CAUSES = (
    "rate_limit",
    "request_too_large",
    "denied_exec",
    "empty_reply",
    "no_commits",
    "tests_failed",
    "merge_conflict",
    "merge_test_failed",
    "gate_failed",
    "gate_fix_needed",
    "timeout",
    "blocked_input",
    "incomplete_unverified",
    "provider_error",
    "unknown",
)

# Severity ordering: lower index means higher severity / priority
CAUSE_SEVERITY = {
    "merge_conflict": 0,
    "merge_test_failed": 1,
    "gate_failed": 2,
    "gate_fix_needed": 3,
    "tests_failed": 4,
    "denied_exec": 5,
    "rate_limit": 6,
    "request_too_large": 7,
    "timeout": 8,
    "provider_error": 9,
    "empty_reply": 10,
    "no_commits": 11,
    "blocked_input": 12,
    "incomplete_unverified": 13,
    "unknown": 14,
}

NEXT_STEPS = {
    "rate_limit": "waits for the provider; no action",
    "request_too_large": "lane needs the lite profile (P6a)",
    "denied_exec": "review denied command execution in job sandbox",
    "empty_reply": "retry job or inspect model output",
    "no_commits": "check builder progress or logs",
    "tests_failed": "fix failing tests in repo",
    "merge_conflict": "rebase or rebuild on current main",
    "merge_test_failed": "fix merge integration test failures",
    "gate_failed": "fix gate verification issues",
    "gate_fix_needed": "fix round on the best free lane (A3)",
    "timeout": "extend timeout or split work",
    "blocked_input": "verify input parameters and constraints",
    "incomplete_unverified": "complete verification checks",
    "provider_error": "check provider status and retry",
    "unknown": "inspect row details manually",
}


def classify(row):
    """
    row: dict with any of "outcome", "reason", "status", "note", "gate_verdict", "step"
    Returns {"cause", "label", "next_step"}.
    """
    if not isinstance(row, dict):
        row = {}

    outcome = str(row.get("outcome") or "").lower()
    reason = str(row.get("reason") or "").lower()
    status = str(row.get("status") or "").lower()
    note = str(row.get("note") or "").lower()
    gate_verdict = str(row.get("gate_verdict") or "").lower()
    step = str(row.get("step") or "").lower()

    combined = f"{outcome} {reason} {status} {note} {gate_verdict} {step}"

    cause = "unknown"
    label = ""

    # Check for rate limit / throttled / provider_wait
    if any(k in combined for k in ("rate_limit", "throttled", "provider_wait", "rate limit")):
        cause = "rate_limit"
        label = "Rate limited or throttled by provider"
    elif any(k in combined for k in ("context_overflow", "413", "request_too_large", "payload too large")):
        cause = "request_too_large"
        label = "Request too large or context overflow"
    elif any(k in combined for k in ("denied_exec", "aborted_denied_execs", "denied command")):
        cause = "denied_exec"
        label = "Denied command execution"
    elif any(k in combined for k in ("empty_reply", "empty response", "no response content")):
        cause = "empty_reply"
        label = "Empty reply from model"
    elif any(k in combined for k in ("no_commits", "no commits", "zero commits")):
        cause = "no_commits"
        label = "No commits produced"
    elif any(k in combined for k in ("tests_failed", "test failed", "pytest failed", "phpunit failed")):
        cause = "tests_failed"
        label = "Tests failed"
    elif any(k in combined for k in ("merge_conflict", "merge conflict", "conflict")):
        cause = "merge_conflict"
        label = "Merge conflict"
    elif any(k in combined for k in ("merge_test_failed", "merge test failed")):
        cause = "merge_test_failed"
        label = "Merge test failed"
    elif any(k in combined for k in ("gate_failed", "gate failed", "gate_verdict: fail")):
        cause = "gate_failed"
        label = "Gate verification failed"
    elif any(k in combined for k in ("gate_fix_needed", "fix needed", "fix_needed")):
        cause = "gate_fix_needed"
        label = "Gate fix needed"
    elif any(k in combined for k in ("timeout", "timed out", "deadline exceeded")):
        cause = "timeout"
        label = "Execution timeout"
    elif any(k in combined for k in ("blocked_input", "blocked input", "input blocked")):
        cause = "blocked_input"
        label = "Blocked input"
    elif any(k in combined for k in ("incomplete_unverified", "incomplete", "unverified", "built/incomplete_unverified")):
        cause = "incomplete_unverified"
        label = "Incomplete or unverified build"
    elif any(k in combined for k in ("provider_error", "provider error", "api error", "gateway error")):
        cause = "provider_error"
        label = "Provider error"

    if cause == "unknown":
        raw_parts = [p for p in (row.get("outcome"), row.get("reason"), row.get("status")) if p]
        raw_str = "/".join(str(p) for p in raw_parts) if raw_parts else "unspecified"
        label = f"unclassified: {raw_str}"

    return {
        "cause": cause,
        "label": label,
        "next_step": NEXT_STEPS.get(cause, NEXT_STEPS["unknown"]),
    }


def _format_age(epoch_diff):
    if epoch_diff < 0:
      epoch_diff = 0
    if epoch_diff < 60:
        return f"{int(epoch_diff)}s ago"
    elif epoch_diff < 3600:
        return f"{int(epoch_diff // 60)}m ago"
    elif epoch_diff < 86400:
        return f"{int(epoch_diff // 3600)}h ago"
    else:
        return f"{int(epoch_diff // 86400)}d ago"


def group(items, now):
    """
    items: list of {"job", "ts_epoch", "row": {...}, "review_path": str|None}
    now: current epoch timestamp (or datetime/int/float)
    returns list sorted by severity then count; dedupes the same job+cause.
    """
    if hasattr(now, "timestamp"):
        now_epoch = now.timestamp()
    else:
        now_epoch = float(now)

    if not items:
        return []

    # Deduplicate same job + cause (keeping newest ts_epoch or first encountered)
    seen_job_cause = set()
    unique_items = []
    
    # Sort items by ts_epoch descending so newest come first for job lists
    sorted_items = sorted(items, key=lambda x: x.get("ts_epoch", 0), reverse=True)

    for item in sorted_items:
        job = item.get("job")
        row = item.get("row", {})
        classified = classify(row)
        cause = classified["cause"]
        key = (job, cause)
        if key in seen_job_cause:
            continue
        seen_job_cause.add(key)
        
        item_copy = dict(item)
        item_copy["_cause"] = cause
        item_copy["_classified"] = classified
        unique_items.append(item_copy)

    # Group by cause
    groups_map = {}
    for item in unique_items:
        cause = item["_cause"]
        if cause not in groups_map:
            groups_map[cause] = {
                "cause": cause,
                "label": item["_classified"]["label"],
                "next_step": item["_classified"]["next_step"],
                "jobs": [],
                "review_paths": set(),
                "ts_epochs": [],
            }
        g = groups_map[cause]
        job = item.get("job")
        if job and job not in g["jobs"]:
            g["jobs"].append(job)
        review_path = item.get("review_path")
        if review_path:
            g["review_paths"].add(review_path)
        ts = item.get("ts_epoch")
        if ts is not None:
            g["ts_epochs"].append(float(ts))

    result_groups = []
    for cause, g in groups_map.items():
        jobs = g["jobs"]
        ts_epochs = g["ts_epochs"]
        oldest_ts = min(ts_epochs) if ts_epochs else now_epoch
        newest_ts = max(ts_epochs) if ts_epochs else now_epoch

        oldest_age_text = _format_age(now_epoch - oldest_ts)
        newest_age_text = _format_age(now_epoch - newest_ts)

        review_paths = sorted(list(g["review_paths"]))

        result_groups.append({
            "cause": cause,
            "label": g["label"],
            "count": len(jobs),
            "jobs": jobs,
            "oldest_age_text": oldest_age_text,
            "newest_age_text": newest_age_text,
            "next_step": g["next_step"],
            "review_paths": review_paths,
        })

    # Sort groups by severity (ascending index), then by count (descending)
    def sort_key(group_obj):
        cause = group_obj["cause"]
        sev = CAUSE_SEVERITY.get(cause, 99)
        cnt = group_obj["count"]
        return (sev, -cnt)

    result_groups.sort(key=sort_key)
    return result_groups
