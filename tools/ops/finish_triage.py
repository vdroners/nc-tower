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
import shlex
import subprocess
import sys
from datetime import datetime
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

# Job tags that disable the free-lane summarizer (safety-critical domains).
_SKIP_SUMMARY_TAGS = {
    "safety",
    "seat",
    "auth",
    "gateway",
    "migration",
    "arm",
    "flight",
}

# Maximum characters sent to the summarizer command (scrubbed input).
_SUMMARIZER_INPUT_CAP = 8000

# Maximum bullets the summarizer may emit.
_MAX_BULLETS = 3

# One path segment. Slashes and ".." are rejected so a job name cannot
# leave --out-dir or the notify/reviews directories (fail closed).
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._-]+$")
_OUT_EXT = {".md", ".log", ".json"}


def _name_ok(token: str) -> bool:
    """True when token is a single safe path segment."""
    if not token or token in {".", ".."}:
        return False
    if ".." in token:
        return False
    return _SAFE_TOKEN.fullmatch(token) is not None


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
    # PT wall clock, same shape as done.log. Invalid calendar values are
    # unparsed rather than labeled as a real PT time (T-b).
    try:
        datetime.strptime(f"{ts} {timepart}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    # The name is the only field used in a path. Reject it before any join.
    if not _name_ok(name):
        return None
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


def _scrub(text: Optional[str], cap: int = 160) -> str:
    """Run text through the workboard scrubber. Never return more than 160 chars."""
    if not isinstance(text, str) or text == "":
        return ""
    shown = scrub.scrub_line(text, cap=cap)
    if not isinstance(shown, str):
        return ""
    if len(shown) > 160:
        shown = shown[:160]
    return shown


def _public_field(text: str, empty: str) -> str:
    """Scrub an input-derived field. Never echo the raw value after a rewrite."""
    if not text:
        return empty
    shown = _scrub(text)
    if not shown or "sk-" in shown.lower():
        return "redacted"
    if shown != text and text in shown:
        return "redacted"
    return shown


def _file_token(job: str) -> str:
    """Filename stem for a job. Unsafe or secret-like names become redacted."""
    if not job:
        return "unparsed"
    shown = _public_field(job, "unparsed")
    if shown == "unparsed":
        return "unparsed"
    if not _name_ok(shown):
        return "redacted"
    return shown


def _contained(root: str, filename: str, *, create: bool = False) -> Optional[str]:
    """Absolute path of filename inside root, or None when it would escape."""
    base = os.path.basename(filename)
    if base != filename or base in {".", ".."}:
        return None
    stem, ext = os.path.splitext(base)
    if ext not in _OUT_EXT or not _name_ok(stem):
        return None
    if create:
        os.makedirs(root, exist_ok=True)
    if not os.path.isdir(root):
        return None
    root_real = os.path.realpath(root)
    dest = os.path.realpath(os.path.join(root_real, base))
    try:
        if os.path.commonpath([root_real, dest]) != root_real:
            return None
    except ValueError:
        return None
    return dest


def summarize(review_text: Optional[str], notify_text: Optional[str],
              level: str) -> list[str]:
    """Pure-Python fallback summarizer.

    Returns up to 3 plain bullet strings. This is used when no
    --summarize-cmd is provided (default off). The function is intentionally
    minimal so the default behavior adds nothing; callers that want bullets
    must supply an external command.
    """
    return []


def _scrub_for_summarizer(text: Optional[str]) -> str:
    """Scrub text for summarizer input (cap 8k chars)."""
    if not isinstance(text, str) or text == "":
        return ""
    shown = scrub.scrub_line(text, cap=_SUMMARIZER_INPUT_CAP)
    if not isinstance(shown, str):
        return ""
    if len(shown) > _SUMMARIZER_INPUT_CAP:
        shown = shown[:_SUMMARIZER_INPUT_CAP]
    return shown


def _should_skip_summary(job: str, level: str, review_text: Optional[str]) -> bool:
    """Return True when the summarizer should be skipped for this job."""
    # Skip for safety-critical tags in the job name.
    job_lower = job.lower()
    for tag in _SKIP_SUMMARY_TAGS:
        if tag in job_lower:
            return True
    # Skip when level is OK and there is no review text.
    if level == "OK" and not review_text:
        return True
    return False


def _run_summarizer(cmd: str, review_text: Optional[str], notify_text: Optional[str],
                    level: str) -> list[str]:
    """Run the external summarizer command.

    The command receives scrubbed review+notify text on stdin (cap 8k chars)
    and should write bullet lines (one per line, starting with '- ') to stdout.
    Returns up to 3 bullet strings.
    """
    if not cmd:
        return []
    try:
        # Prepare scrubbed input.
        scrubbed_review = _scrub_for_summarizer(review_text)
        scrubbed_notify = _scrub_for_summarizer(notify_text)
        input_text = f"REVIEW:\n{scrubbed_review}\n\nNOTIFY:\n{scrubbed_notify}\n\nLEVEL: {level}\n"
        if len(input_text) > _SUMMARIZER_INPUT_CAP:
            input_text = input_text[:_SUMMARIZER_INPUT_CAP]

        # Run the command with a short timeout.
        proc = subprocess.run(
            shlex.split(cmd),
            input=input_text.encode("utf-8"),
            capture_output=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return []
        output = proc.stdout.decode("utf-8", errors="replace")
        bullets = []
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("- ") or line.startswith("* "):
                bullet = line[2:].strip()
                if bullet:
                    # Scrub the bullet output as well.
                    scrubbed = scrub.scrub_line(bullet, cap=160)
                    if scrubbed and isinstance(scrubbed, str):
                        bullets.append(scrubbed)
            if len(bullets) >= _MAX_BULLETS:
                break
        return bullets[:_MAX_BULLETS]
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return []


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
    if not _name_ok(job):
        result.update(level="PROBLEM", why="unparsed line", next="review")
        return result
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
    if verdict in ("PASS", "PASS WITH NOTES") and parsed["source"] == "cursor":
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


class TriageInputError(Exception):
    """A read-only input could not be trusted. Fail closed and write nothing."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


def _read_cursor(path: str) -> int:
    """Byte offset already processed. Missing file means start at 0.

    A present file that is not a plain integer is an error. Restarting at 0
    would re-triage old rows and hide the bad cursor (T-a).
    """
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read().strip()
    except OSError:
        raise TriageInputError("cursor unreadable")
    if raw == "":
        return 0
    if not raw.isdigit():
        raise TriageInputError("cursor unreadable")
    return int(raw)


def _read_new_lines(done_log: str, cursor: int):
    """Return (complete_lines, new_cursor, pending_tail).

    The cursor is a byte offset. A trailing incomplete line (no final
    newline) is left unprocessed and the cursor stops before it. pending_tail
    is true when those unread bytes exist, so the caller does not report a
    clean zero for data it did not classify (T-a).
    """
    if not os.path.isfile(done_log):
        if os.path.exists(done_log):
            raise TriageInputError("done log unreadable")
        raise TriageInputError("done log missing")
    try:
        with open(done_log, "rb") as handle:
            handle.seek(cursor)
            data = handle.read()
    except OSError:
        raise TriageInputError("done log unreadable")
    if not data:
        return [], cursor, False
    nl = data.rfind(b"\n")
    if nl == -1:
        return [], cursor, True
    complete = data[:nl + 1]
    text = complete.decode("utf-8", errors="replace")
    pending_tail = not data.endswith(b"\n")
    return text.splitlines(), cursor + len(complete), pending_tail


def _read_inside(root: str, filename: str):
    """Return (text, error). A missing file is (None, None), not a fake 0."""
    path = _contained(root, filename)
    if path is None or not os.path.lexists(path):
        return None, None
    if not os.path.isfile(path):
        return None, "notify unreadable"
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read(), None
    except OSError:
        return None, "notify unreadable"


def _read_review(reviews_dir: str, name: str):
    """Return (text, error) for <name>.*.md.

    A FIX NEEDED file wins so a PASS sibling cannot hide it. A match that
    exists but cannot be read is an error, not a missing review.
    """
    if not reviews_dir or not _name_ok(name) or not os.path.isdir(reviews_dir):
        return None, None
    pattern = os.path.join(reviews_dir, name + ".*.md")
    texts = []
    unreadable = False
    for match in sorted(glob.glob(pattern)):
        real = os.path.realpath(match)
        root_real = os.path.realpath(reviews_dir)
        try:
            if os.path.commonpath([root_real, real]) != root_real:
                continue
        except ValueError:
            continue
        if not os.path.isfile(real):
            if os.path.lexists(real):
                unreadable = True
            continue
        try:
            with open(real, "r", encoding="utf-8") as handle:
                texts.append(handle.read())
        except OSError:
            unreadable = True
    if unreadable:
        return None, "review unreadable"
    chosen = None
    for text in texts:
        if parse_verdict(text) == "FIX NEEDED":
            return text, None
        if chosen is None:
            chosen = text
    return chosen, None


def _render(parsed: Optional[dict], res: dict) -> tuple:
    """Return (filename stem, 5-line md, triage.log line). Input fields are scrubbed."""
    token = _file_token(res.get("job") or "")
    level = res.get("level") if res.get("level") in {"OK", "ACT", "PROBLEM"} else "PROBLEM"
    status = _public_field(res.get("status") or "", "-")
    why = _public_field(res.get("why") or "", "redacted")
    nxt = _public_field(res.get("next") or "", "review")
    if parsed and parsed.get("ts") and parsed.get("time"):
        ts = f"{parsed['ts']} {parsed['time']} PT"
    else:
        ts = "unknown PT"
    md = "\n".join([
        f"job: {token}",
        f"level: {level}",
        f"status: {status}",
        f"why: {why}",
        f"next: {nxt}",
    ]) + "\n"
    log_line = f"{ts} {level} {token} {status} - {why} -> {nxt}\n"
    return token, md, log_line


def run(done_log: str, notify_dir: str, reviews_dir: str, cursor_path: str,
        out_dir: str, dry_run: bool = False, summarize_cmd: str = "") -> dict:
    """Run the triage CLI flow. Returns the counts dict."""
    counts = {"OK": 0, "ACT": 0, "PROBLEM": 0}

    cursor = _read_cursor(cursor_path)
    lines, new_cursor, pending_tail = _read_new_lines(done_log, cursor)
    if pending_tail:
        counts["pending"] = "truncated line"
    entries = []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        parsed = parse_line(line)
        notify_text = None
        review_text = None
        read_error = None
        if parsed and _name_ok(parsed["name"]):
            notify_text, notify_err = _read_inside(notify_dir, parsed["name"] + ".md")
            review_text, review_err = _read_review(reviews_dir, parsed["name"])
            read_error = notify_err or review_err
        # Only rows after this one can be a later gate or a later fix.
        # The current row is not evidence that a gate or a fix already ran.
        res = triage(line, notify_text, review_text, lines[i + 1:])
        if read_error:
            # Keep an existing PROBLEM why and add the unread input, so
            # neither warning disappears (E17).
            res = dict(res)
            if res["level"] == "PROBLEM" and res.get("why"):
                res["why"] = f"{res['why']}; {read_error}"
            else:
                res["level"] = "PROBLEM"
                res["why"] = read_error
                res["next"] = "review"
        counts[res["level"]] = counts.get(res["level"], 0) + 1
        entries.append((parsed, res, notify_text, review_text))

    rendered = [_render(parsed, res) for parsed, res, _nt, _rt in entries]
    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
        log_path = _contained(out_dir, "triage.log", create=True)
        counts_path = _contained(out_dir, "counts.json", create=True)
        if log_path is None or counts_path is None:
            raise OSError("out dir refused triage.log or counts.json")
        # Touch the log even when this batch is empty, so a pending tail
        # is not paired with a missing log that looks like "never ran".
        with open(log_path, "a", encoding="utf-8") as log_handle:
            for idx, (token, md, log_line) in enumerate(rendered):
                md_path = _contained(out_dir, token + ".md", create=True)
                if md_path is None:
                    md_path = _contained(out_dir, "redacted.md", create=True)
                if md_path is None:
                    raise OSError("out dir refused job file")
                with open(md_path, "w", encoding="utf-8") as handle:
                    handle.write(md)
                log_handle.write(log_line)

                # Optionally append free-lane summary bullets.
                parsed, res, notify_text, review_text = entries[idx]
                job = res.get("job", "")
                level = res.get("level", "")
                if summarize_cmd and not _should_skip_summary(job, level, review_text):
                    bullets = _run_summarizer(summarize_cmd, review_text, notify_text, level)
                    if bullets:
                        with open(md_path, "a", encoding="utf-8") as handle:
                            handle.write("\nfree-lane summary, unverified:\n")
                            for bullet in bullets:
                                handle.write(f"- {bullet}\n")
        with open(counts_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(counts) + "\n")
        # Cursor advances only after the out-dir files are written.
        with open(cursor_path, "w", encoding="utf-8") as handle:
            handle.write(str(new_cursor))
    else:
        for _token, _md, log_line in rendered:
            print(log_line, end="")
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
    ap.add_argument("--summarize-cmd", default="",
                    help="External command for free-lane summary bullets (reads stdin, writes bullet lines)")
    args = ap.parse_args(argv)
    try:
        run(args.done_log, args.notify_dir, args.reviews_dir, args.cursor,
            args.out_dir, dry_run=args.dry_run, summarize_cmd=args.summarize_cmd)
    except TriageInputError as exc:
        shown = _public_field(exc.why, "unparsed line")
        print(f"unknown PT PROBLEM unparsed - {shown} -> review", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())