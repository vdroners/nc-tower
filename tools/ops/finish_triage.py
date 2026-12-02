"""Finish-notice triage for builder done.log lines.

Pure-function triage (no clock, no network, no subprocess) that pre-triages
each new done.log line into OK / ACT / PROBLEM so the "Builder job finished"
routine only reads one short file.

Inputs are read-only; the cursor (byte offset) is advanced only after writes.
Text is run through the workboard scrubber before any output, so no secret or
long note text reaches triage output.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from typing import Optional

# Reuse the workboard scrubber (tools/workboard/scrub.py) rather than copying
# its logic, so key-like text is masked before it ever reaches output.
_HERE = os.path.dirname(os.path.abspath(__file__))
_WB = os.path.normpath(os.path.join(_HERE, "..", "workboard"))
if _WB not in sys.path:
    sys.path.insert(0, _WB)
import scrub  # noqa: E402  (tools/workboard/scrub.py)

LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) (\S+) (\S+) (\S+)(?:\s+(.*))?$"
)

PROBLEM_STATUSES = {
    "failed",
    "error",
    "error_during_execution",
    "maxturns",
    "timeout",
    "blocked_input",
    "needs_alfred",
    "gitleaks_blocked",
    "merge_test_failed",
    "merge_conflict",
    "builder_failed",
}

# Terminal "gate passed" statuses for a job in later done.log lines.
OK_TERMINAL = {"ok", "merged", "hold_ready", "digest", "escalated_paid"}
HOLD_OR_PASS = {"hold_ready", "ok", "merged", "digest", "escalated_paid"}

_SUFFIXES = ("-escalated-paid", "-merged", "-hold-ready", "-grok")


def job_key(name: str) -> str:
    """Strip the ft- prefix and known suffixes to get the stable job key."""
    key = name
    if key.startswith("ft-"):
        key = key[len("ft-"):]
    while True:
        orig = key
        for suf in _SUFFIXES:
            if key.endswith(suf):
                key = key[: -len(suf)]
                break
        key = re.sub(r"-composer-g\d+$", "", key)
        key = re.sub(r"-[a-z]+-a\d+$", "", key)
        if key == orig:
            break
    return key


def parse_line(line: str) -> Optional[dict]:
    """Parse a done.log line; None when it does not match the expected format."""
    m = LINE_RE.match(line.rstrip("\n"))
    if not m:
        return None
    ts, timepart, source, name, path, rest = m.groups()
    rest = rest or ""
    status = None
    note = None
    unverified = None
    ms = re.search(r"\bstatus=(\S+)", rest)
    if ms:
        status = ms.group(1)
    mn = re.search(r"\bnote=(.+?)(?:\s+unverified=|$)", rest)
    if mn:
        note = mn.group(1)
    mu = re.search(r"\bunverified=(\S+)", rest)
    if mu:
        unverified = mu.group(1)
    return {
        "ts": ts,
        "time": timepart,
        "source": source,
        "name": name,
        "path": path,
        "status": status,
        "note": note,
        "unverified": unverified,
    }


def parse_notify(notify_text: Optional[str]) -> dict:
    """Parse a notify markdown file into {overage, uncommitted}."""
    overage = False
    uncommitted = 0
    if notify_text:
        for line in notify_text.splitlines():
            low = line.lower()
            if "overage seen:" in low:
                tail = low.split("overage seen:", 1)[-1]
                overage = tail.strip().startswith("yes")
            mu = re.search(r"uncommitted files:\s*(\d+)", low)
            if mu:
                uncommitted = int(mu.group(1))
    return {"overage": overage, "uncommitted": uncommitted}


def parse_verdict(review_text: Optional[str]) -> Optional[str]:
    """Return PASS / PASS WITH NOTES / FIX NEEDED from a review file, else None."""
    if not review_text:
        return None
    lines = review_text.splitlines()
    tokens = ("PASS WITH NOTES", "PASS", "FIX NEEDED")
    if lines:
        first = lines[0].strip().upper()
        for tok in tokens:
            if first.startswith(tok):
                return tok
    for line in lines:
        s = line.strip()
        if s.upper().startswith("VERDICT:"):
            val = s[len("VERDICT:"):].strip().upper()
            for tok in tokens:
                if val.startswith(tok):
                    return tok
            return val
    return None


def _later_statuses(later_lines, job: str) -> list:
    statuses = []
    for ln in later_lines:
        p = parse_line(ln)
        if p and p["status"] and job_key(p["name"]) == job:
            statuses.append(p["status"])
    return statuses


def _scrub(text: Optional[str], cap: int = 140) -> str:
    if text is None:
        return ""
    s = scrub.scrub_line(text, cap=cap)
    if s is None:
        return ""
    if len(s) > 160:
        s = s[:160]
    return s


def triage(line: str, notify_text: Optional[str], review_text: Optional[str],
           later_lines: list) -> dict:
    """Triage a single done.log line.

    Returns {"level", "job", "source", "status", "why", "next"}.
    """
    result = {
        "level": "OK",
        "job": "",
        "source": "",
        "status": "",
        "why": "",
        "next": "none",
    }

    parsed = parse_line(line)
    if parsed is None:
        result.update(level="PROBLEM", job="", source="", status="",
                      why="unparsed line", next="review")
        return result

    job = job_key(parsed["name"])
    status = parsed["status"]
    result["job"] = job
    result["source"] = parsed["source"]
    result["status"] = status or ""

    notify = parse_notify(notify_text)
    verdict = parse_verdict(review_text)
    later = _later_statuses(later_lines, job)
    later_terminal = any(s in OK_TERMINAL for s in later)
    later_holdready_or_pass = any(s in HOLD_OR_PASS for s in later)
    later_fix = bool(later)

    # PROBLEM rules (fail closed).
    if status in PROBLEM_STATUSES:
        if not (status == "maxturns" and parsed["note"]
                and "auto-continued" in parsed["note"].lower()):
            result.update(level="PROBLEM", why=status, next="review")
            return result
    if notify["overage"]:
        result.update(level="PROBLEM", why="overage", next="review")
        return result
    if status is not None and notify["uncommitted"] > 0:
        result.update(level="PROBLEM", why="uncommitted files", next="review")
        return result
    if verdict == "FIX NEEDED" and not later_fix:
        result.update(level="PROBLEM", why="review fix needed", next="review")
        return result

    # OK rules.
    if status == "hold_ready":
        result.update(level="OK", why="hold_ready (log-only)", next="log-only")
        return result
    if verdict in ("PASS", "PASS WITH NOTES"):
        result.update(level="OK", why="cursor review PASS", next="none")
        return result
    if status == "ok" and later_terminal:
        result.update(level="OK", why="ok with later gate", next="none")
        return result

    # ACT rules.
    if status == "incomplete_unverified":
        if later_holdready_or_pass:
            result.update(level="OK", why="false alarm: gate passed", next="none")
        else:
            result.update(level="ACT", why="incomplete_unverified",
                          next="check done rows")
        return result
    if status == "ok":
        result.update(level="ACT", why="ok with commits, no gate",
                      next="launch gate")
        return result

    # OK default: everything else (merged, digest, escalated_paid, unknown status).
    result.update(level="OK", why="ok", next="none")
    return result


def _ts_pt(ts: str) -> str:
    return f"{ts} PT"


def _read_new_lines(done_log: str, cursor: int):
    """Return (complete_lines, new_cursor) reading bytes since cursor.

    A trailing incomplete line (no final newline) is left unprocessed and the
    cursor stops before it (T-a: truncated = unknown/stale, never 0/ok).
    """
    with open(done_log, "rb") as f:
        f.seek(cursor)
        data = f.read()
    if not data:
        return [], cursor
    text = data.decode("utf-8", errors="replace")
    if text.endswith("\n"):
        return text.splitlines(), cursor + len(data)
    # Incomplete last line: process everything up to the last newline.
    idx = text.rfind("\n")
    if idx == -1:
        return [], cursor  # nothing complete yet
    complete = text[:idx + 1]
    return complete.splitlines(), cursor + len(complete.encode("utf-8", errors="replace"))


def _review_path(reviews_dir: str, name: str) -> Optional[str]:
    matches = glob.glob(os.path.join(reviews_dir, f"{name}.*.md"))
    return matches[0] if matches else None


def run(done_log: str, notify_dir: str, reviews_dir: str, cursor_path: str,
        out_dir: str, dry_run: bool = False) -> dict:
    """Run the triage CLI flow. Returns the counts dict."""
    counts = {"OK": 0, "ACT": 0, "PROBLEM": 0}

    cursor = 0
    if os.path.exists(cursor_path):
        with open(cursor_path, "r") as f:
            try:
                cursor = int(f.read().strip() or "0")
            except ValueError:
                cursor = 0

    lines, new_cursor = _read_new_lines(done_log, cursor)
    entries = []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        parsed = parse_line(line)
        name = parsed["name"] if parsed else ""
        notify_text = None
        nt_path = os.path.join(notify_dir, f"{name}.md")
        if name and os.path.exists(nt_path):
            with open(nt_path, "r") as f:
                notify_text = f.read()
        review_text = None
        if parsed and reviews_dir:
            rp = _review_path(reviews_dir, parsed["name"])
            if rp:
                with open(rp, "r") as f:
                    review_text = f.read()
        # Only rows after this one can be a later gate or a later fix.
        # The current row is not evidence that a gate or a fix already ran.
        res = triage(line, notify_text, review_text, lines[i + 1:])
        counts[res["level"]] = counts.get(res["level"], 0) + 1
        entries.append((parsed, res))

    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
        for parsed, res in entries:
            job = res["job"] or parsed["name"] if parsed else "unknown"
            md_path = os.path.join(out_dir, f"{job}.md")
            md = "\n".join([
                f"job: {res['job']}",
                f"level: {res['level']}",
                f"status: {res['status']}",
                f"why: {_scrub(res['why'])}",
                f"next: {res['next']}",
            ]) + "\n"
            with open(md_path, "w") as f:
                f.write(md)
            ts = _ts_pt(parsed["ts"]) if parsed else "unknown PT"
            with open(os.path.join(out_dir, "triage.log"), "a") as f:
                f.write(f"{ts} {res['level']} {res['job']} {res['status']} - "
                        f"{_scrub(res['why'])} -> {res['next']}\n")
        with open(os.path.join(out_dir, "counts.json"), "w") as f:
            f.write(json.dumps(counts) + "\n")
        with open(cursor_path, "w") as f:
            f.write(str(new_cursor))
    else:
        for parsed, res in entries:
            ts = _ts_pt(parsed["ts"]) if parsed else "unknown PT"
            print(f"{ts} {res['level']} {res['job']} {res['status']} - "
                  f"{_scrub(res['why'])} -> {res['next']}")
        print(json.dumps(counts))

    return counts


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Finish-notice triage")
    ap.add_argument("--done-log", required=True)
    ap.add_argument("--notify-dir", required=True)
    ap.add_argument("--reviews-dir", required=True)
    ap.add_argument("--cursor", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    run(args.done_log, args.notify_dir, args.reviews_dir, args.cursor,
        args.out_dir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
