"""Read-only pushdeploy status for the Work board (WP-D4).

Reads only: ``state.json``, the pushdeploy log tail (scrubbed), the stat of the
ENABLED flag, ``git rev-list --count origin/main..main`` and the full SHA of
``main`` (``git rev-parse --verify main^{commit}``) per repo. Never
fetches, never reads any dotenv or config file, never writes.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path

try:
    import scrub
except ImportError:  # imported as tools.workboard.pushdeploy_state
    from tools.workboard import scrub

GIT_TIMEOUT_S = 3.0
LOG_TAIL_BYTES = 16384
LOG_TAIL_LINES = 12
MAX_STATE_BYTES = 262144
DEFAULT_REPOS = {"gcs": "/media/4TB/nc-gcs", "tower": "/media/4TB/nc-tower"}


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        return float(v)
    return None


def _read_state(path):
    try:
        p = Path(path)
        if p.stat().st_size > MAX_STATE_BYTES:
            return {}
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _tail_lines(path, max_bytes=LOG_TAIL_BYTES, max_lines=LOG_TAIL_LINES):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            raw = fh.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", "replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]  # first line is probably cut
    return scrub.scrub_lines(lines[-max_lines * 3:])[-max_lines:]


def ahead_count(repo, timeout=GIT_TIMEOUT_S):
    """Commits on main not on origin/main, or None. No fetch; bounded by a timeout."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-list", "--count", "origin/main..main"],
            capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return int(out.stdout.strip())
    except ValueError:
        return None


_HEX40 = frozenset("0123456789abcdef")


def head_sha(repo, timeout=GIT_TIMEOUT_S):
    """Full 40-hex SHA of ``main``, or None. List-form, no fetch, bounded (WP-S1 fix R1).

    The run-now preview hash covers this, so a new commit on main with the
    same ahead count makes an older preview stale.
    """
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", "main^{commit}"],
            capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    sha = out.stdout.strip()
    if len(sha) != 40 or not set(sha) <= _HEX40:
        return None
    return sha


def build_pushdeploy(state_path, log_path, enabled_path, repos=None, now=None, timeout=GIT_TIMEOUT_S):
    state = _read_state(state_path)
    repos = DEFAULT_REPOS if repos is None else repos
    last_run = _num(state.get("last_run"))
    flags = state.get("flags") if isinstance(state.get("flags"), dict) else {}
    blocked = state.get("blocked_since") if isinstance(state.get("blocked_since"), dict) else {}
    try:
        enabled = Path(enabled_path).is_file()
    except OSError:
        enabled = False
    per_repo = {}
    for name, path in repos.items():
        per_repo[str(name)] = {"ahead": ahead_count(path, timeout), "head": head_sha(path, timeout)}
    return {
        "enabled": enabled,
        "last_run": last_run,
        "last_run_age_s": (max(0.0, now - last_run) if now is not None and last_run is not None else None),
        "repos": per_repo,
        "flags": {str(k)[:60]: _num(v) for k, v in flags.items() if _num(v) is not None},
        "blocked_since": {str(k)[:60]: _num(v) for k, v in blocked.items() if _num(v) is not None},
        "log_tail": _tail_lines(log_path),
    }
