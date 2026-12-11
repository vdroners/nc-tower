"""
done.log parser for Work Board collector.

Line formats (one finish per line, space separated):
```
2026-11-29 21:24:08 openclaw wb-b-read-endpoints-gemini /home/vdroners/claw-jobs/wb-b-read-endpoints-gemini.log status=ok
2026-11-29 19:51:29 grok ncsim-multi-a-infra-fix4 /home/vdroners/claude-jobs/20261129-1939-grok-ncsim-multi-a-infra-fix4.log status=ok
2026-11-29 21:17:31 cursor revc1-composer-wb-a0-run-records /home/vdroners/claude-jobs/20261129-2114-cursor-revc1-composer-wb-a0-run-records.log
2026-11-29 18:14:31 cc revc1-ncsim-multi-a-infra /home/vdroners/claude-jobs/20261129-1808-revc1-ncsim-multi-a-infra.log
2026-11-29 13:20:38 openclaw w5-fu-3-deck /home/vdroners/claw-jobs/w5-fu-3-deck.log status=requeued reason=rate_limited attempts=3
2026-11-30 01:30:00 openclaw wb-a1-scrub-zai /home/vdroners/claw-jobs/wb-a1-scrub-zai.log status=throttled reason=rate_limited
```

Fields: date, time (local Pacific wall clock, no zone), tool (openclaw|grok|cursor|cc, others allowed),
job name, log path, then zero or more key=value tokens.
- cc and cursor lines usually have NO status: status is then None (unknown), not "ok".
- Known statuses include ok, failed, error, maxturns, incomplete, requeued, throttled, blocked-secret-scan, aborted_denied_execs, import_failed;
  keep any other value as-is.
"""

from datetime import datetime


BUILDER_LABELS = {
    "openclaw": "OpenClaw",
    "grok": "SuperGrok",
    "cursor": "Cursor",
    "cc": "Claude",
    "codex": "Codex",
    "grokbot": "Grok Bot",
}


def parse_line(line: str) -> dict | None:
    """Parse a single done.log line.

    Returns a dict with keys: ts, tool, builder_label, job, log, status, reason, attempts, extra.
    Returns None for blank lines, comments, malformed lines, or invalid date/time.
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    parts = line.split()
    if len(parts) < 5:
        return None

    # Parse date and time
    date_str = parts[0]
    time_str = parts[1]
    try:
        datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None

    ts = f"{date_str} {time_str}"
    tool = parts[2]
    job = parts[3]
    log = parts[4]

    builder_label = BUILDER_LABELS.get(tool, tool)

    status = None
    reason = None
    attempts = None
    extra = {}

    # Parse key=value tokens after the log path
    for token in parts[5:]:
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        if key == "status":
            status = value
        elif key == "reason":
            reason = value
        elif key == "attempts":
            try:
                attempts = int(value)
            except ValueError:
                attempts = None
        else:
            extra[key] = value

    return {
        "ts": ts,
        "tool": tool,
        "builder_label": builder_label,
        "job": job,
        "log": log,
        "status": status,
        "reason": reason,
        "attempts": attempts,
        "extra": extra,
    }


def read_tail(path: str, max_lines: int = 1000, max_bytes: int = 262144) -> list[dict]:
    """Read at most the last max_bytes of the file, parse each line, keep valid ones,
    return at most the last max_lines in file order.
    Missing or unreadable file returns [].
    """
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)  # seek to end
            file_size = f.tell()
            read_size = min(max_bytes, file_size)
            f.seek(-read_size, 2)
            data = f.read(read_size)
    except (OSError, IOError):
        return []

    # Decode as UTF-8, replace errors
    text = data.decode("utf-8", errors="replace")

    # If we didn't start at offset 0, drop the first partial line
    if read_size < file_size:
        newline_pos = text.find("\n")
        if newline_pos != -1:
            text = text[newline_pos + 1 :]
        else:
            # No newline in the window: whole window is a fragment of one long line
            text = ""

    lines = text.splitlines()
    records = []
    for line in lines:
        parsed = parse_line(line)
        if parsed is not None:
            records.append(parsed)

    # Return at most the last max_lines in file order
    if len(records) > max_lines:
        records = records[-max_lines:]

    return records


def latest_by_job(records: list[dict]) -> dict[str, dict]:
    """Return the LAST record per job name."""
    result = {}
    for rec in records:
        job = rec.get("job")
        if job:
            result[job] = rec
    return result


def is_failure(rec: dict) -> bool:
    """Return True for failure statuses, False for ok, requeued, None."""
    status = rec.get("status")
    if status is None:
        return False
    if not isinstance(status, str):
        return False
    failure_statuses = {
        "failed",
        "error",
        "maxturns",
        "aborted_denied_execs",
        "import_failed",
        "blocked-secret-scan",
        "throttled",
    }
    if status in failure_statuses:
        return True
    # Any status starting with 'incomplete' is a failure (e.g., incomplete_unverified)
    return status.startswith("incomplete")