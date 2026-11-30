#!/usr/bin/env python3
"""Nothing-armed probe used before a command touches running work or a release.

The check runs the same script every NC GCS deploy uses. Exit 0 is the only
safe answer. A non-zero exit, a timeout, a missing or unreadable script, and
any other error are not safe. The script's own output is discarded: a reason
is a short fixed word, never the probe text.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

DEFAULT_ARMED_SCRIPT = "/media/4TB/nc-gcs/scripts/assert-safe-to-rebuild.sh"
DEFAULT_TIMEOUT_S = 20.0


def _script_path(cfg) -> Path | None:
    raw = getattr(cfg, "armed_script", None)
    if raw is None or raw == "":
        raw = DEFAULT_ARMED_SCRIPT
    if not isinstance(raw, (str, Path)):
        return None
    text = str(raw).strip()
    if text == "":
        return None
    return Path(text)


def _timeout(cfg) -> float | None:
    raw = getattr(cfg, "armed_timeout", None)
    if raw is None:
        raw = DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return value


def is_safe(cfg) -> tuple[bool, str]:
    """Return (True, "ok") only when the probe exits 0.

    Every other outcome is (False, reason). Unknown means refuse.
    """
    script = _script_path(cfg)
    timeout = _timeout(cfg)
    if script is None or timeout is None:
        return False, "unknown"
    try:
        if not script.is_file():
            return False, "missing"
        if not os.access(script, os.X_OK):
            return False, "not_executable"
    except OSError:
        return False, "unknown"
    try:
        proc = subprocess.run(
            [str(script)],
            timeout=timeout,
            capture_output=True,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except PermissionError:
        return False, "not_permitted"
    except FileNotFoundError:
        return False, "missing"
    except Exception:
        return False, "unknown"
    if proc.returncode == 0:
        return True, "ok"
    return False, "not_safe"
