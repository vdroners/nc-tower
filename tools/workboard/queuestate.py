"""
FU queue state and resume summary for the Work Board collector (plan 13.6, read side).

Pure module: callers pass file facts in; this module never opens files, signals
processes, or starts anything.

Queue states:
- "running": a live pid holds .fu-queue.lock
- "paused": the stop file is present and no live holder exists
- "no runner": neither a live holder nor the stop file

A live holder together with the stop file is still "running", but reports
pause_pending=True: the runner stops after its current row.
"""

from typing import Any, Callable, Dict, Iterable, List, Optional

__all__ = ["queue_state", "parse_lock_pid", "waiting_rows", "resume_summary"]


def parse_lock_pid(text: Optional[str]) -> Optional[int]:
    """Return the first whitespace token of *text* as a positive pid, else None.

    "123\\n" -> 123, "12 x" -> 12, "abc" / "" / None -> None.
    """
    if text is None:
        return None
    tokens = str(text).split()
    if not tokens:
        return None
    try:
        pid = int(tokens[0])
    except (TypeError, ValueError):
        return None
    return pid if pid > 0 else None


def queue_state(
    lock_pid: Optional[int],
    pid_alive: Callable[[int], bool],
    stop_file_present: bool,
) -> Dict[str, Any]:
    """Describe the FU queue state from already-collected facts.

    lock_pid: pid read from the lock file (None when absent or garbage).
    pid_alive: callable telling whether a pid is alive; raising counts as dead.
    stop_file_present: whether the queue stop file exists.
    """
    alive = False
    if lock_pid is not None:
        try:
            usable = int(lock_pid) > 0
        except (TypeError, ValueError):
            usable = False
        if usable:
            try:
                alive = bool(pid_alive(lock_pid))
            except Exception:
                alive = False

    if alive:
        return {
            "state": "running",
            "pause_pending": bool(stop_file_present),
            "pid": lock_pid,
        }
    if stop_file_present:
        return {"state": "paused", "pause_pending": False, "pid": None}
    return {"state": "no runner", "pause_pending": False, "pid": None}


def waiting_rows(
    manifest_rows: Iterable[Dict[str, Any]],
    started_ids: Iterable[Any],
) -> List[Dict[str, Any]]:
    """Return manifest rows that have no START line yet, in manifest order.

    Rows without an "id" are skipped: they cannot be matched to a START line.
    """
    started = set(started_ids or ())
    waiting: List[Dict[str, Any]] = []
    for row in manifest_rows or ():
        if not isinstance(row, dict):
            continue
        row_id = row.get("id")
        if row_id is None:
            continue
        if row_id in started:
            continue
        waiting.append(row)
    return waiting


def resume_summary(state: Dict[str, Any], rows: Iterable[Dict[str, Any]]) -> str:
    """One-line summary of what resuming the FU queue would do."""
    state_name = state.get("state") if isinstance(state, dict) else state
    if state_name == "running":
        return "Runner running"

    rows = list(rows or ())
    if not rows:
        return "Nothing waiting"

    first = rows[0]
    name = None
    if isinstance(first, dict):
        name = first.get("label") or first.get("id")
    else:
        name = first
    unit = "row" if len(rows) == 1 else "rows"
    return f"Starts a new runner for {len(rows)} waiting {unit} ({name} first)"
