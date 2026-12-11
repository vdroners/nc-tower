r"""
Work board collector: "now doing" templates (plan §3.5).

PURE module: it receives already-parsed log events and never opens a file.
Prefer fixed templates for recognized events. Scrub and cap labels and
fallback log lines before returning them.

Templates:
  Claude/Cursor stream-json tool_use  -> "Reading|Editing|Searching|Running ..."
  Grok JSONL tool_call.title          -> "Editing <path>|Searching code|Running ..."
  Grok "===== grokjob ... =====" marker -> "Run N started" | "Max turns reached"
  OpenClaw known markers             -> "Waiting on rate limit (X/Y s)" | ...
  otherwise                           -> checklist label, last scrubbed log line, or known activity
"""

import os
import re
from typing import Optional

from scrub import scrub_line

MAX_CHARS = 140
NO_DETAIL = "Working (no detail)"

# Shell first words we are willing to name. Anything else stays anonymous.
ALLOWED_FIRST_WORDS = frozenset(
    {"npm", "npx", "vitest", "phpunit", "pytest", "php", "git", "make", "rg", "grep", "node", "python3"}
)


def _clean(text) -> Optional[str]:
    """Non-empty, single-line string or None."""
    if not isinstance(text, str):
        return None
    text = " ".join(text.split())
    return text or None


def _rel(path, worktree) -> Optional[str]:
    """Path relative to worktree when inside it, else basename only.

    PURE: only string/path math, no filesystem access.
    """
    path = _clean(path)
    if not path:
        return None
    if worktree:
        try:
            rel = os.path.relpath(os.path.abspath(path), os.path.abspath(worktree))
        except ValueError:
            rel = path
        if not rel.startswith("..") and not os.path.isabs(rel):
            return rel
    return os.path.basename(path.rstrip("/"))


def _from_command(command) -> Optional[str]:
    """First word of a shell command, but only when allowlisted."""
    command = _clean(command)
    if not command:
        return None
    first = command.split()[0]
    if first in ALLOWED_FIRST_WORDS:
        return "Running %s" % first
    return "Running a command"


def from_claude_tool(tool_name, tool_input, worktree) -> Optional[str]:
    """Template for one Claude/Cursor stream-json assistant tool_use event.

    tool_input is a dict with any of `file_path`, `path`, `command`.
    Read -> "Reading <rel>", Edit/Write -> "Editing <rel>",
    Grep/Glob -> "Searching code", Bash -> "Running <allowlisted first word>",
    any other tool -> "Running <tool_name>".
    """
    name = _clean(tool_name)
    if not name:
        return None
    inputs = tool_input if isinstance(tool_input, dict) else {}
    key = name.lower()

    if key in ("read", "view"):
        path = _rel(inputs.get("file_path") or inputs.get("path"), worktree)
        return "Reading %s" % path if path else "Reading code"
    if key in ("edit", "write", "create", "notebookedit", "multiedit"):
        path = _rel(inputs.get("file_path") or inputs.get("path"), worktree)
        return "Editing %s" % path if path else "Editing code"
    if key in ("grep", "glob"):
        return "Searching code"
    if key in ("bash", "shell", "run_terminal_command", "terminal"):
        return _from_command(inputs.get("command")) or "Running a command"
    return "Running %s" % name


def from_grok(title, path=None, command=None, worktree=None) -> Optional[str]:
    """Template for one Grok JSONL tool_call.title.

    search_replace -> "Editing <path>", grep -> "Searching code",
    run_terminal_command -> allowlisted first word, anything else is anonymous.
    """
    title = _clean(title)
    if not title:
        return None
    key = title.lower()
    if key == "search_replace":
        rel = _rel(path, worktree)
        return "Editing %s" % rel if rel else "Editing code"
    if key == "grep":
        return "Searching code"
    if key in ("run_terminal_command", "bash"):
        return _from_command(command) or "Running a command"
    return "Running %s" % title


def from_grok_marker(line) -> Optional[str]:
    """Template for a `===== grokjob ... =====` marker line.

    "===== grokjob run 2 =====" -> "Run 2 started";
    a marker mentioning max turns -> "Max turns reached"; anything else None.
    """
    line = _clean(line)
    if not line:
        return None
    if "grokjob" not in line.lower():
        return None
    m = re.search(r"\brun\s+(\d+)\b", line, re.IGNORECASE)
    if m:
        return "Run %s started" % m.group(1)
    if re.search(r"max[\s_-]?turns", line, re.IGNORECASE):
        return "Max turns reached"
    return None


def from_openclaw(line) -> Optional[str]:
    """Template for a known OpenClaw marker line, else None."""
    line = _clean(line)
    if not line:
        return None
    m = re.search(
        r"RATE-LIMITED attempt \d+.*?waited (\d+) of (\d+) s", line, re.IGNORECASE
    )
    if m:
        return "Waiting on rate limit (%s/%s s)" % (m.group(1), m.group(2))
    if "provider_timeout" in line.lower() or "timed out waiting for model" in line.lower():
        return "Provider timeout"
    if re.search(r"requeue", line, re.IGNORECASE):
        return "Requeued"
    if re.search(r"\b(unittest|vitest|pytest)\b", line, re.IGNORECASE):
        return "Running tests"
    return None


def now_doing(candidates, checklist_label=None, log_tail=None, activity=None) -> str:
    """Pick the board label for what a builder is doing right now.

    Prefer parsed log events, then the checklist, the last safe log line
    and recorded activity. Scrub and cap the returned label.
    """
    for candidate in (candidates or []):
        label = _finish(candidate)
        if label:
            return label
    return _finish(checklist_label) or _last_log_line(log_tail) or _finish(activity) or NO_DETAIL


def _last_log_line(text) -> Optional[str]:
    if not isinstance(text, str):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    last = lines[-1]
    start = len(lines) - 1
    while start > 0:
        start -= 1
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]+(?:\s+[A-Za-z0-9+/=_-]+)*", lines[start]):
            break
    context = "\n".join(lines[start:])
    safe_line = scrub_line(last, cap=len(last) + 1)
    safe_context = scrub_line(context, cap=len(context) + 1)
    # A wrapped credential can start on an earlier line and continue onto this one.
    if safe_line and safe_context and safe_context.endswith(safe_line):
        return _finish(safe_line)
    return None


def _finish(text) -> Optional[str]:
    """Scrub one candidate; None when it is unusable or dropped by the scrubber."""
    if not isinstance(text, str):
        return None
    cleaned = scrub_line(text, cap=MAX_CHARS)
    if not cleaned:
        return None
    if len(cleaned) > MAX_CHARS:
        cleaned = cleaned[: MAX_CHARS - 1] + "…"
    return cleaned or None