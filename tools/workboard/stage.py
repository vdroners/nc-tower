"""
Stage determination for Work Board collector.

Rules (plan §3.3):
| Stage | Rule |
|---|---|
| failed | done.log status=failed|error|maxturns|incomplete, claw json status=failed|throttled, or merge-test rc≠0 with new failures; plus "no code" guard |
| fix_needed | newest review VERDICT: FIX NEEDED and no newer build attempt started |
| stalled | running, and job log + runlog both unchanged for ≥ 10 min (Grok/Claude/Cursor) / ≥ 15 min (OpenClaw); backoff window shows waiting (rate limit) |
| orphaned | lock file holds a pid that is not alive |
| building | holds a slot lock (pid alive) as a build, or claw lock held by this job, or done.log has status=requeued and requeue loop alive |
| gate | revc1-<item> holds a slot / tmux window alive, or review file exists without a verdict yet |
| verifying | build finished ok, no review started yet, or stage marker verifying |
| merge_test | chain-<item> running, or reviews/mc-<item>.*.log growing; done = chain notify merge_test_done |
| merged | merged/<name>.merged, with / in the item or branch written as __ |
| deployed | stage marker deployed <version> and live info.xml version ≥ that version |
| queued / held | queue.json queued / held, or a not-yet-STARTed row in the active FU queue |
"""

from typing import Optional


def merged_filename(name: str) -> Optional[str]:
    """Marker basename. ``feat/lw-lock-release`` matches ``feat__lw-lock-release.merged``."""
    if not isinstance(name, str):
        return None
    text = name.strip()
    if not text or text in (".", "..") or "\x00" in text:
        return None
    safe = text.replace("/", "__")
    if not safe or safe in (".", ".."):
        return None
    return safe + ".merged"


def version_ge(a: str, b: str) -> bool:
    """Compare dotted version strings: return True if a >= b.
    Returns False for bad input.
    """
    if not a or not b:
        return False
    try:
        a_parts = [int(x) for x in a.split(".")]
        b_parts = [int(x) for x in b.split(".")]
        # Pad shorter list with zeros
        max_len = max(len(a_parts), len(b_parts))
        a_parts = a_parts + [0] * (max_len - len(a_parts))
        b_parts = b_parts + [0] * (max_len - len(b_parts))
        return a_parts >= b_parts
    except (ValueError, AttributeError):
        return False


def stage_for(f: dict) -> dict:
    """Determine stage for a job given already-parsed facts.
    
    Returns {"stage": <one of the stages>, "problem": str|None, "detail": str|None}.
    Rows are checked top to bottom; first match wins.
    """
    # Check required stages in order
    
    # 1. failed
    # done.log status=failed|error|maxturns|incomplete
    # claw json status=failed|throttled
    # merge-test rc≠0 with new failures
    # no-code guard: build_ok true and commits_not_on_main == 0
    
    done_status = f.get("done_status")
    claw_status = f.get("claw_status")
    merge_test_rc = f.get("merge_test_rc")
    merge_test_new_failures = f.get("merge_test_new_failures")
    build_ok = f.get("build_ok")
    commits_not_on_main = f.get("commits_not_on_main")
    
    # Check failure statuses
    if done_status:
        if isinstance(done_status, str):
            failed_statuses = {"failed", "error", "maxturns", "incomplete"}
            for s in failed_statuses:
                if done_status.startswith(s):
                    return {"stage": "failed", "problem": "failed", "detail": None}
    
    # Check claw status
    if claw_status:
        if isinstance(claw_status, str):
            if claw_status in ("failed", "throttled"):
                return {"stage": "failed", "problem": "failed", "detail": claw_status}
    
    # Check merge-test failure
    if isinstance(merge_test_rc, int) and merge_test_rc != 0:
        if merge_test_new_failures and isinstance(merge_test_new_failures, int) and merge_test_new_failures > 0:
            return {"stage": "failed", "problem": "failed", "detail": "merge test"}
    
    # Merged and deployed win over the no-code guard. A build that is neither
    # still fails when it landed no commits.
    if f.get("merged_marker") or f.get("branch_merged"):
        return {"stage": "merged", "problem": None, "detail": None}
    deployed_version = f.get("deployed_version")
    live_version = f.get("live_version")
    if deployed_version and live_version and version_ge(live_version, deployed_version):
        return {"stage": "deployed", "problem": None, "detail": deployed_version}

    review_completed = f.get("review_completed")
    if (build_ok is True and type(commits_not_on_main) is int and commits_not_on_main == 0
            and not (review_completed or f.get("non_build"))):
        return {"stage": "failed", "problem": "failed", "detail": "no commits"}
    
    # 2. fix_needed
    # newest review VERDICT: FIX NEEDED and no newer build attempt started
    newest_review_verdict = f.get("newest_review_verdict")
    build_started_after_review = f.get("build_started_after_review")
    
    if newest_review_verdict == "FIX NEEDED" and not build_started_after_review:
        return {"stage": "fix_needed", "problem": "fix_needed", "detail": None}
    
    # 3. stalled
    # running, and job log + runlog both unchanged for ≥ 10 min (Grok/Claude/Cursor) / ≥ 15 min (OpenClaw)
    # backoff window: backoff.waited <= backoff.total -> stage "building" with detail "waiting (rate limit)"
    running = f.get("running")
    builder = f.get("builder")
    log_idle_s = f.get("log_idle_s")
    backoff = f.get("backoff")
    
    if running:
        # Check backoff window first
        if backoff and isinstance(backoff, dict):
            waited = backoff.get("waited")
            total = backoff.get("total")
            if isinstance(waited, (int, float)) and isinstance(total, (int, float)) and waited <= total:
                return {"stage": "building", "problem": None, "detail": "waiting (rate limit)"}
        
        # Check stalled threshold
        if isinstance(log_idle_s, (int, float)) and log_idle_s >= 0:
            if builder in ("grok", "grokbot", "cc", "cursor", "codex"):
                threshold = 600  # 10 min
            else:  # openclaw or others
                threshold = 900  # 15 min
            
            if log_idle_s >= threshold:
                return {"stage": "stalled", "problem": "stalled", "detail": None}
    
    # 4. orphaned
    lock_pid_dead = f.get("lock_pid_dead")
    
    if lock_pid_dead:
        return {"stage": "orphaned", "problem": "orphaned", "detail": None}
    
    # 5. building
    holds_build_slot = f.get("holds_build_slot")
    requeue_loop_alive = f.get("requeue_loop_alive")
    
    if holds_build_slot:
        return {"stage": "building", "problem": None, "detail": None}
    
    if requeue_loop_alive and done_status == "requeued":
        return {"stage": "building", "problem": None, "detail": None}
    
    # 6. gate
    gate_running = f.get("gate_running")
    review_without_verdict = f.get("review_without_verdict")
    
    if gate_running:
        return {"stage": "gate", "problem": None, "detail": None}
    
    if review_without_verdict or (review_completed and newest_review_verdict in (None, "pending")):
        return {"stage": "gate", "problem": None, "detail": None}
    
    if f.get("merge_test_running"):
        return {"stage": "merge_test", "problem": None, "detail": None}

    stage_marker = f.get("stage_marker")
    if (build_ok is True or review_completed or f.get("non_build_completed")
            or isinstance(stage_marker, str) and stage_marker.startswith("verifying")):
        age = f.get("verifying_age_s")
        detail = "waiting for merge/gate" if isinstance(age, (int, float)) and age > 6 * 3600 else None
        return {"stage": "verifying", "problem": None, "detail": detail}

    # 9. queued / held
    queue_state = f.get("queue_state")
    
    if queue_state == "queued":
        return {"stage": "queued", "problem": None, "detail": None}
    
    if queue_state == "held":
        return {"stage": "held", "problem": None, "detail": None}
    
    # Nothing matched: default to queued
    return {"stage": "queued", "problem": None, "detail": "no evidence"}