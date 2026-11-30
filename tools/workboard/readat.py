#!/usr/bin/env python3
"""
Work board usage read_at/source stamps.

Every usage field carries `read_at` (epoch seconds) and `source` (short id such as `ccusage`, `grok-log`, `clawjob-json`).
The UI shows "read N h M min ago" and turns amber after 30 min.

AMBER_AFTER_S = 1800
def stamp(value, read_at, source):  # -> {"value": value, "read_at": int|None, "source": str}
    # read_at: int/float epoch -> int; anything else (None, str, bool) -> None. source: str stripped, cut to 40 chars,
    # non-str or empty -> "unknown".
def age_text(read_at, now):
    # None -> "read time unknown"; future (read_at > now + 60) -> "read time unknown"; < 60 s -> "read just now";
    # < 1 h -> "read N min ago"; else "read H h M min ago" (M omitted when 0: "read 2 h ago").
def level(read_at, now):  # None -> "unknown"; age > AMBER_AFTER_S -> "amber"; else "ok"
def stamp_all(fields, read_at, source):  # dict name -> value  ->  dict name -> stamp(...); non-dict -> {}
"""

AMBER_AFTER_S = 1800


def stamp(value, read_at, source):
    """Create a stamped value with read_at and source."""
    # Convert read_at to int if possible, otherwise None
    if read_at is None:
        read_at_int = None
    elif isinstance(read_at, bool):
        read_at_int = None
    elif isinstance(read_at, (int, float)):
        read_at_int = int(read_at)
    else:
        read_at_int = None

    # Process source
    if source is None or not isinstance(source, str) or source.strip() == "":
        source_str = "unknown"
    else:
        source_str = source.strip()[:40]

    return {"value": value, "read_at": read_at_int, "source": source_str}


def age_text(read_at, now):
    """Human-readable age of the read_at timestamp."""
    if read_at is None:
        return "read time unknown"
    if read_at > now + 60:
        return "read time unknown"
    delta = now - read_at
    if delta == 0:
        return "read just now"
    if delta < 60:
        return f"read {delta} min ago"
    minutes = delta // 60
    if minutes < 60:
        return f"read {minutes} min ago"
    hours = minutes // 60
    mins = minutes % 60
    if mins == 0:
        return f"read {hours} h 0 min ago"
    return f"read {hours} h {mins} min ago"


def level(read_at, now):
    """Return 'ok' or 'amber' based on age, or 'unknown' if read_at is None."""
    if read_at is None:
        return "unknown"
    age = now - read_at
    return "amber" if age > AMBER_AFTER_S else "ok"


def stamp_all(fields, read_at, source):
    """Stamp all values in a dict with read_at and source."""
    if not isinstance(fields, dict):
        return {}
    return {name: stamp(value, read_at, source) for name, value in fields.items()}
