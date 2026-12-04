#!/usr/bin/env python3
"""
Work board "Ready to merge (held)" batches: group held jobs by chain prefix
(Sarge pick T2 held-batch data; schema matches the P4 manifest).

Pure module: callers pass jobs, the manifest dict and ``now`` in; this module
never opens files, never reads the clock and never runs subprocesses.

Run from repo root: python3 -m unittest tools/workboard/tests/test_holds.py
"""

from typing import Any, Dict, List, Optional

__all__ = ["group_holds", "group_prefix"]

# Chain prefixes that always form their own batch. "sg*" means startswith "sg".
_PREFIXES = ("a08in-", "sg", "wb-", "ncsim-", "alf28-")

_HOLD_STATE = "hold_ready"
_PASS = "pass"


def group_prefix(job_id: Any) -> Optional[str]:
    """Return the batch id for a job id, or None when it has no chain.

    a08in-x -> "a08in", sg-foo -> "sg", wb-b-fix7 -> "wb", ncsim-1 -> "ncsim",
    alf28-tuholds -> "alf28". Otherwise the token before the last '-' when it
    looks like a chain (non-empty and contains a dash itself is not required;
    "chain-x-y" -> "chain-x"). A bare id without '-' -> None (ungrouped).
    """
    if not isinstance(job_id, str) or not job_id:
        return None
    for pref in _PREFIXES:
        if job_id.startswith(pref):
            return pref.rstrip("-")
    head, sep, _tail = job_id.rpartition("-")
    if sep and head:
        return head
    return None


def _is_ready(job: Dict[str, Any]) -> bool:
    return str(job.get("gate_verdict", "")).lower() == _PASS


def _batch_view(bid: str, jobs: List[Dict[str, Any]], totals: Optional[Dict[str, int]],
                ready_flag: bool) -> Dict[str, Any]:
    ready_n = sum(1 for j in jobs if _is_ready(j))
    total_n = len(jobs)
    total = (totals or {}).get(bid)
    if total is not None:
        progress_text = "%d of %d ready" % (ready_n, total)
    else:
        progress_text = "%d ready" % ready_n
    repos = sorted({str(j.get("repo")) for j in jobs if j.get("repo")})
    return {
        "id": bid,
        "label": bid,
        "ready": bool(ready_flag and ready_n == total_n and total_n > 0),
        "ready_n": ready_n,
        "total_n": total_n,
        "progress_text": progress_text,
        "jobs": jobs,
        "repos": repos,
    }


def group_holds(jobs: List[Dict[str, Any]], manifest: Optional[Dict[str, Any]],
                now: Any, totals: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Group held jobs into batches.

    jobs: queue jobs {"id","state","title","branch","repo","gate_verdict",
    "gate_by","area","updated"}; only state == "hold_ready" rows are held.
    manifest: P4 manifest dict {"updated","batches":[{"id","jobs":[...],
    "ready"}]} or None. Queue jobs merge into the manifest batch whose id
    matches their group prefix; other held queue jobs form new batches.
    totals: optional {"a08in": 104} so progress_text can say "59 of 104".
    now: caller-supplied timestamp (PT string or epoch); never read inside.

    Returns {"batches": [...], "ungrouped": [...], "as_of": now}.
    """
    jobs = list(jobs or [])
    totals = dict(totals or {})
    manifest = manifest or {}

    batches: Dict[str, Dict[str, Any]] = {}
    seen_ids = set()

    for mbatch in manifest.get("batches") or []:
        bid = mbatch.get("id")
        if not bid:
            continue
        mjobs = [dict(j) for j in (mbatch.get("jobs") or []) if j.get("id")]
        seen_ids.update(j.get("id") for j in mjobs)
        batches[str(bid)] = {
            "jobs": mjobs,
            "ready_flag": bool(mbatch.get("ready")),
        }

    ungrouped: List[Dict[str, Any]] = []
    held = [j for j in jobs if j.get("state") == _HOLD_STATE and j.get("id")]
    for job in held:
        if job.get("id") in seen_ids:
            continue
        bid = group_prefix(job.get("id"))
        if bid is None:
            ungrouped.append(job)
            continue
        entry = batches.setdefault(bid, {"jobs": [], "ready_flag": True})
        entry["jobs"].append(dict(job))

    out_batches = [
        _batch_view(bid, entry["jobs"], totals, entry["ready_flag"])
        for bid, entry in sorted(batches.items())
    ]
    return {"batches": out_batches, "ungrouped": ungrouped, "as_of": now}
