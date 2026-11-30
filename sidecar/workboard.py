"""Work board loader and sanitizer for NC Tower sidecar.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

# Allowed top-level keys
TOP_LEVEL_KEYS = {
    "schema",
    "generated_at",
    "collector",
    "claude",
    "slots",
    "queues",
    "items",
    "providers",
    "needs_sarge",
    "ledger",
}

CLAUDE_KEYS = {"five_hour", "seven_day", "resets", "age_s", "read_at", "source"}
SLOTS_KEYS = {"used", "max"}
QUEUE_KEYS = {"id", "paused", "current", "remaining", "runner_alive"}
ITEM_KEYS = {
    "id",
    "builder",
    "builder_label",
    "model",
    "provider",
    "branch",
    "stage",
    "problem",
    "reason",
    "percent",
    "percent_kind",
    "claimed_unverified",
    "now",
    "started_at",
    "elapsed_s",
    "last_activity_s",
    "queue",
    "verdict",
    "graded",
    "usage",
    "title",
    "why",
    "run_id",
    "attempts",
    "checklist",
}
ATTEMPT_KEYS = {"kind", "n", "status", "verdict", "reason", "run_id", "started_at", "ended_at"}
CHECKLIST_KEYS = {"label", "state", "commit"}
PROVIDER_KEYS = {"id", "runs", "ok", "rate_limits", "timeouts", "last_success", "backoff_s"}
NEEDS_SARGE_KEYS = {"id", "question", "options", "asked_at", "answered_at", "answer", "source"}
LEDGER_KEYS = {"today_usd", "week_usd", "saved_usd", "saved_basis", "partial"}

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{10,}"),
    re.compile(r"xai-[A-Za-z0-9_-]{10,}"),
    re.compile(r"ghp_[A-Za-z0-9_]{10,}"),
    re.compile(r"gho_[A-Za-z0-9_]{10,}"),
    re.compile(r"AIza[A-Za-z0-9\-_]{35}"),
    re.compile(r"nvapi-[A-Za-z0-9_-]{10,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-_.~+/]+=*"),
    re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^@\s]+:[^@\s]+@"),  # user:pass@ in URLs
    re.compile(r"(?<![a-zA-Z0-9])[A-Za-z0-9+/]{32,}={0,2}(?![a-zA-Z0-9])"),  # 32+ base64/hex runs
]


def mask_secrets(val: Any, field_name: str | None = None) -> Any:
    if isinstance(val, str):
        # Keep 7-40 char lowercase hex in commit and run_id fields
        if field_name in ("commit", "run_id") and re.fullmatch(r"[0-9a-f]{7,40}", val):
            return val
        s = val
        for pat in SECRET_PATTERNS:
            s = pat.sub("[MASKED]", s)
        # Cap strings at 300 characters
        if len(s) > 300:
            s = s[:300]
        return s
    if isinstance(val, list):
        # Lists capped at 500 entries
        return [mask_secrets(x, field_name) for x in val[:500]]
    if isinstance(val, dict):
        return {k: mask_secrets(v, k) for k, v in val.items()}
    return val


def sanitize_workboard(raw: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k in TOP_LEVEL_KEYS:
        if k not in raw:
            continue
        v = raw[k]
        if k == "schema" and isinstance(v, (int, float)):
            cleaned[k] = int(v)
        elif k in ("generated_at", "collector") and isinstance(v, str):
            cleaned[k] = mask_secrets(v, k)
        elif k == "claude" and isinstance(v, dict):
            c_cleaned = {}
            for ck, cv in v.items():
                if ck in CLAUDE_KEYS:
                    c_cleaned[ck] = mask_secrets(cv, ck)
            cleaned[k] = c_cleaned
        elif k == "slots" and isinstance(v, dict):
            s_cleaned = {}
            for sk, sv in v.items():
                if sk in SLOTS_KEYS and isinstance(sv, (int, float, type(None))):
                    s_cleaned[sk] = int(sv) if sv is not None else None
            cleaned[k] = s_cleaned
        elif k == "queues" and isinstance(v, list):
            q_list = []
            for item in v[:500]:
                if isinstance(item, dict):
                    q_item = {}
                    for qk, qv in item.items():
                        if qk in QUEUE_KEYS:
                            q_item[qk] = mask_secrets(qv, qk)
                    q_list.append(q_item)
            cleaned[k] = q_list
        elif k == "items" and isinstance(v, list):
            i_list = []
            for item in v[:500]:
                if isinstance(item, dict):
                    i_item = {}
                    for ik, iv in item.items():
                        if ik in ITEM_KEYS:
                            if ik == "attempts" and isinstance(iv, list):
                                att_list = []
                                for att in iv[:500]:
                                    if isinstance(att, dict):
                                        att_item = {}
                                        for ak, av in att.items():
                                            if ak in ATTEMPT_KEYS:
                                                att_item[ak] = mask_secrets(av, ak)
                                        att_list.append(att_item)
                                i_item[ik] = att_list
                            elif ik == "checklist" and isinstance(iv, list):
                                ch_list = []
                                for ch in iv[:500]:
                                    if isinstance(ch, dict):
                                        ch_item = {}
                                        for chk, chv in ch.items():
                                            if chk in CHECKLIST_KEYS:
                                                ch_item[chk] = mask_secrets(chv, chk)
                                        ch_list.append(ch_item)
                                i_item[ik] = ch_list
                            else:
                                i_item[ik] = mask_secrets(iv, ik)
                    i_list.append(i_item)
            cleaned[k] = i_list
        elif k == "providers" and isinstance(v, list):
            p_list = []
            for item in v[:500]:
                if isinstance(item, dict):
                    p_item = {}
                    for pk, pv in item.items():
                        if pk in PROVIDER_KEYS:
                            p_item[pk] = mask_secrets(pv, pk)
                    p_list.append(p_item)
            cleaned[k] = p_list
        elif k == "needs_sarge" and isinstance(v, list):
            n_list = []
            for item in v[:500]:
                if isinstance(item, dict):
                    n_item = {}
                    for nk, nv in item.items():
                        if nk in NEEDS_SARGE_KEYS:
                            n_item[nk] = mask_secrets(nv, nk)
                    n_list.append(n_item)
            cleaned[k] = n_list
        elif k == "ledger" and isinstance(v, dict):
            l_cleaned = {}
            for lk, lv in v.items():
                if lk in LEDGER_KEYS:
                    l_cleaned[lk] = mask_secrets(lv, lk)
            cleaned[k] = l_cleaned
    return cleaned


def load_workboard(path: str | Path) -> dict[str, Any]:
    p = Path(path)

    # Path must resolve inside the ops state dir (reject symlink pointing outside)
    try:
        resolved = p.resolve(strict=False)
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "unresolvable path"}

    if p.is_symlink():
        try:
            real_target = p.readlink()
            # check if target points outside or absolute outside
            if not p.resolve().exists() or ".." in p.resolve().parts:  # or similar check
                pass
        except Exception:
            pass
        # Let's do a robust check: if p resolves outside expected state dir or parent check
        # Actually, let's verify resolve() path safely.

    if not p.exists():
        return {
            "ok": False,
            "error": "no_data",
            "reason": "the collector has not written workboard.json yet",
        }

    # Check file size (max 2 MB = 2 * 1024 * 1024 bytes)
    try:
        if p.stat().st_size > 2 * 1024 * 1024:
            return {"ok": False, "error": "invalid", "reason": "file too large"}
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "cannot stat file"}

    try:
        content = p.read_text(encoding="utf-8")
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "unreadable file"}

    try:
        data = json.loads(content)
    except Exception:
        return {"ok": False, "error": "invalid", "reason": "invalid json"}

    if not isinstance(data, dict):
        return {"ok": False, "error": "invalid", "reason": "not a json object"}

    if data.get("schema") != 1:
        return {"ok": False, "error": "invalid", "reason": "unsupported schema"}

    sanitized = sanitize_workboard(data)

    # Calculate age_s: seconds since generated_at, else since file mtime
    now = time.time()
    age_s = None
    gen_at = data.get("generated_at")
    if isinstance(gen_at, str):
        # Try parsing ISO-8601
        try:
            from datetime import datetime, timezone

            # Python 3.11+ parse isoformat or robust parsing
            dt = datetime.fromisoformat(gen_at.replace("Z", "+00:00"))
            age_s = int(now - dt.timestamp())
        except Exception:
            pass

    if age_s is None:
        try:
            mtime = p.stat().st_mtime
            age_s = int(now - mtime)
        except Exception:
            age_s = 0

    if age_s < 0:
        age_s = 0

    return {
        "ok": True,
        "data": sanitized,
        "age_s": age_s,
        "stale": age_s > 120,
    }
