#!/usr/bin/env python3
"""Allowlisted work-board commands.

The sidecar validates one request and writes one JSON file. It does not
run the verb. The host runner (tools/workboard/runner.py) imports this
module and re-validates the same allowlist before it does anything.

Free text (reason, note, confirm text, an answer) is length-capped and
stored for the audit. It is never a shell argument and never a model prompt.
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

DEFAULT_COMMANDS_DIR = "/media/4TB/ops/workboard/commands"
IDEMPOTENCY_WINDOW_S = 600
TEXT_MAX = 500
ORDER_MAX = 50

# Ids only. Same pattern for an item id, a queue id, a queue-row id, and a
# Needs-Sarge question id (those ids are already this shape, e.g. t2078s13681).
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
BUILDER_RE = re.compile(r"^(grok|cursor|openclaw)$")
GRADE_RE = re.compile(r"^[ABCDF]$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$")
IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)

# One source of truth. The runner imports VERBS; it does not keep a second list.
# Class: C0 read-only, C1 reversible queue-only, C2 running work or spend, C3 release.
# "args" are required. "optional" may be omitted and may not be null.
# Nothing from "Never in the UI" is a verb: no merge, push, deploy execution,
# gate skip, Opus launch, prompt edit/run, gcs_sitl / gateway / SITL / signing /
# aircraft, service restart, or secret read.
VERBS: dict[str, dict[str, Any]] = {
    "ack_problem": {
        "class": "C0",
        "args": {"item": "id"},
        "optional": {},
    },
    "fu_queue_pause": {
        "class": "C1",
        "args": {"queue": "id"},
        "optional": {},
    },
    "fu_queue_resume": {
        "class": "C1",
        "args": {"queue": "id"},
        "optional": {},
    },
    "reorder_queue": {
        "class": "C1",
        "args": {"queue": "id", "order": "order"},
        "optional": {},
    },
    "mark_grade": {
        "class": "C1",
        "args": {"item": "id", "grade": "grade"},
        "optional": {},
    },
    "answer_needs_sarge": {
        "class": "C1",
        "args": {"id": "id"},
        "optional": {},
        "note_required": True,
    },
    "stop_job": {
        "class": "C2",
        "args": {"item": "id"},
        "optional": {},
        "reason_required": True,
        "touches_running": True,
    },
    "requeue_findings": {
        "class": "C2",
        "args": {"item": "id"},
        "optional": {"builder": "builder"},
    },
    "move_builder": {
        "class": "C2",
        "args": {"row": "id", "builder": "builder"},
        "optional": {},
    },
    "approve_deploy": {
        "class": "C3",
        "args": {"item": "id", "version": "version"},
        "optional": {},
        "confirm": "deploy",
    },
}

_BODY_FIELDS = {
    "verb",
    "args",
    "user",
    "idempotency_key",
    "confirm_text",
    "reason",
    "note",
}
_STORED_FIELDS = _BODY_FIELDS | {"requested_at"}

# Held across prune + lookup + insert. flock is per-process, so a threaded
# sidecar also needs this lock (trap 68).
_WRITE_LOCK = threading.Lock()

NowFn = Callable[[], float]


def verb_names() -> frozenset[str]:
    return frozenset(VERBS)


def verb_class(verb: str) -> str | None:
    spec = VERBS.get(verb)
    return None if spec is None else str(spec["class"])


def touches_running(verb: str) -> bool:
    spec = VERBS.get(verb)
    if spec is None:
        return False
    return bool(spec.get("touches_running")) or spec.get("class") == "C3"


def commands_dir_from_env() -> Path:
    return Path(os.environ.get("WORKBOARD_COMMANDS_DIR", DEFAULT_COMMANDS_DIR))


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_requested_at(value: Any) -> float | None:
    """Parse a stored requested_at. None if it is not a UTC stamp we wrote."""
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return dt.timestamp()


def _fail(reason: str, http: int = 400) -> dict[str, Any]:
    return {"ok": False, "error": "bad_request", "reason": reason, "http": http}


def _check_kind(kind: str, value: Any) -> str | None:
    if kind == "order":
        if not isinstance(value, list):
            return "bad_type:order"
        if len(value) > ORDER_MAX:
            return "order_too_long"
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                return "bad_type:order"
            if ID_RE.fullmatch(item) is None:
                return "bad_arg:order"
            if item in seen:
                return "duplicate_row"
            seen.add(item)
        return None
    if not isinstance(value, str):
        return f"bad_type:{kind}"
    if kind == "id":
        return None if ID_RE.fullmatch(value) else "bad_arg:id"
    if kind == "builder":
        return None if BUILDER_RE.fullmatch(value) else "bad_arg:builder"
    if kind == "grade":
        return None if GRADE_RE.fullmatch(value) else "bad_arg:grade"
    if kind == "version":
        return None if VERSION_RE.fullmatch(value) else "bad_arg:version"
    return "bad_arg:unknown"


def _check_text(value: Any, field: str, required: bool) -> str | None:
    if value is None:
        return f"missing_field:{field}" if required else None
    if not isinstance(value, str):
        return f"bad_type:{field}"
    if len(value) > TEXT_MAX:
        return f"text_too_long:{field}"
    if required and value.strip() == "":
        return f"missing_field:{field}"
    return None


def _check_args(spec: dict[str, Any], args: Any) -> str | None:
    if not isinstance(args, dict):
        return "bad_type:args"
    required: dict[str, str] = spec["args"]
    optional: dict[str, str] = spec.get("optional") or {}
    allowed = set(required) | set(optional)
    for key in args:
        if key not in allowed:
            return f"extra_arg:{key}"
    for key, kind in required.items():
        if key not in args:
            return f"missing_arg:{key}"
        reason = _check_kind(kind, args[key])
        if reason:
            # Keep the field name in the reason when the kind is generic.
            if reason in {"bad_type:id", "bad_arg:id"}:
                return reason.replace(":id", f":{key}")
            if reason.startswith("bad_type:") and kind != "order":
                return f"bad_type:{key}"
            if reason.startswith("bad_arg:") and kind != "order":
                return f"bad_arg:{key}"
            return reason
    for key, kind in optional.items():
        if key not in args:
            continue
        reason = _check_kind(kind, args[key])
        if reason:
            if reason.startswith("bad_type:"):
                return f"bad_type:{key}"
            if reason.startswith("bad_arg:"):
                return f"bad_arg:{key}"
            return reason
    return None


def validate_request(body: Any) -> dict[str, Any]:
    """Validate a POST body. On success the dict has ok True and a normalized record body.

    The returned record has no requested_at yet; the writer adds that under the lock.
    """
    if not isinstance(body, dict):
        return _fail("bad_type:body")
    extra = set(body) - _BODY_FIELDS
    if extra:
        name = sorted(extra)[0]
        return _fail(f"extra_field:{name}")
    verb = body.get("verb")
    if not isinstance(verb, str):
        return _fail("bad_type:verb" if "verb" in body else "missing_field:verb")
    spec = VERBS.get(verb)
    if spec is None:
        return _fail("unknown_verb")
    if "args" not in body:
        return _fail("missing_field:args")
    reason = _check_args(spec, body.get("args"))
    if reason:
        return _fail(reason)
    user = body.get("user")
    if not isinstance(user, str):
        return _fail("bad_type:user" if "user" in body else "missing_field:user")
    if USER_RE.fullmatch(user) is None:
        return _fail("bad_user")
    key = body.get("idempotency_key")
    if not isinstance(key, str):
        return _fail(
            "bad_type:idempotency_key" if "idempotency_key" in body else "missing_field:idempotency_key"
        )
    if IDEMPOTENCY_RE.fullmatch(key) is None:
        return _fail("bad_idempotency_key")
    if "confirm_text" not in body:
        return _fail("missing_field:confirm_text")
    confirm = body.get("confirm_text")
    text_reason = _check_text(confirm, "confirm_text", required=False)
    if text_reason:
        return _fail(text_reason)
    if not isinstance(confirm, str):
        return _fail("bad_type:confirm_text")
    reason_text = body.get("reason") if "reason" in body else None
    note_text = body.get("note") if "note" in body else None
    if "reason" in body:
        text_reason = _check_text(reason_text, "reason", required=False)
        if text_reason:
            return _fail(text_reason)
    if "note" in body:
        text_reason = _check_text(note_text, "note", required=False)
        if text_reason:
            return _fail(text_reason)
    if spec.get("reason_required"):
        text_reason = _check_text(reason_text, "reason", required=True)
        if text_reason:
            return _fail("reason_required" if text_reason.startswith("missing") else text_reason)
    if spec.get("note_required"):
        text_reason = _check_text(note_text, "note", required=True)
        if text_reason:
            return _fail("note_required" if text_reason.startswith("missing") else text_reason)
    if spec.get("confirm") == "deploy":
        version = body["args"]["version"]
        expected = f"DEPLOY {version}"
        if confirm != expected:
            return _fail("confirm_mismatch")
    return {
        "ok": True,
        "record": {
            "verb": verb,
            "args": dict(body["args"]),
            "user": user,
            "idempotency_key": key,
            "confirm_text": confirm,
            "reason": reason_text if isinstance(reason_text, str) else None,
            "note": note_text if isinstance(note_text, str) else None,
        },
    }


def validate_stored(record: Any) -> dict[str, Any]:
    """Re-validate a file the sidecar wrote. Extra keys are a tampered file."""
    if not isinstance(record, dict):
        return _fail("bad_type:body")
    extra = set(record) - _STORED_FIELDS
    if extra:
        return _fail(f"extra_field:{sorted(extra)[0]}")
    checked = validate_request({k: v for k, v in record.items() if k != "requested_at"})
    if not checked.get("ok"):
        return checked
    stamp = parse_requested_at(record.get("requested_at"))
    if stamp is None:
        return _fail("bad_requested_at")
    out = dict(checked["record"])
    out["requested_at"] = record["requested_at"]
    return {"ok": True, "record": out}


def _atomic_write(final: Path, payload: dict[str, Any]) -> None:
    """Write JSON via a temp file in <commands>/tmp, then os.replace. Mode 0600."""
    root = final.parent.parent
    tmp_dir = root / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f".{final.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, final)
    os.chmod(final, 0o600)


def _iter_command_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for folder in ("pending", "processing", "done"):
        directory = root / folder
        if not directory.is_dir():
            continue
        try:
            names = list(directory.iterdir())
        except OSError:
            continue
        for path in names:
            if path.is_file() and path.suffix == ".json" and UUID_RE.fullmatch(path.stem):
                found.append(path)
    return found


def _matching_uuid(root: Path, key: str, now: float) -> str | None:
    """Return the first uuid whose key is still inside its validity window.

    The window ends at requested_at + 10 minutes, not at arrival + 10 minutes.
    A future requested_at stays reserved until that future stamp plus the window.
    """
    for path in _iter_command_files(root):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            continue
        if not isinstance(payload, dict):
            continue
        if payload.get("idempotency_key") != key:
            continue
        stamp = parse_requested_at(payload.get("requested_at"))
        if stamp is None:
            continue
        if now <= stamp + IDEMPOTENCY_WINDOW_S:
            return path.stem
    return None


def _lock_file(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(root / ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _unlock_file(fd: int) -> None:
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def submit_command(
    body: Any,
    commands_dir: str | Path | None = None,
    now: NowFn | None = None,
) -> dict[str, Any]:
    """Validate and, on success, atomically write pending/<uuid>.json.

    The same idempotency_key inside the 10 minute window returns the first
    uuid and writes nothing. This function does not run the verb.
    """
    checked = validate_request(body)
    if not checked.get("ok"):
        return checked
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    clock = now or time_now
    record = dict(checked["record"])
    key = record["idempotency_key"]
    with _WRITE_LOCK:
        fd = _lock_file(root)
        try:
            current = clock()
            existing = _matching_uuid(root, key, current)
            if existing is not None:
                return {
                    "ok": True,
                    "uuid": existing,
                    "state": "pending",
                    "idempotent": True,
                }
            command_id = str(uuid.uuid4())
            record["requested_at"] = _iso(current)
            final = root / "pending" / f"{command_id}.json"
            _atomic_write(final, record)
        finally:
            _unlock_file(fd)
    return {"ok": True, "uuid": command_id, "state": "pending", "idempotent": False}


def time_now() -> float:
    return datetime.now(timezone.utc).timestamp()


def _safe_uuid(command_id: str) -> str | None:
    if not isinstance(command_id, str):
        return None
    if "/" in command_id or "\\" in command_id or ".." in command_id:
        return None
    if command_id != command_id.strip():
        return None
    if UUID_RE.fullmatch(command_id) is None:
        return None
    return command_id


def _contained(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def command_status(command_id: str, commands_dir: str | Path | None = None) -> dict[str, Any]:
    """Read pending/ or done/. Illegal ids never join a path."""
    safe = _safe_uuid(command_id)
    if safe is None:
        return {"ok": False, "error": "bad_id", "reason": "bad_id", "http": 400}
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    try:
        root_real = root.resolve()
    except OSError:
        return {"ok": False, "state": "unknown", "reason": "unavailable", "http": 200}
    # processing is still in flight: the runner has claimed it and not finished.
    for folder, state in (("pending", "pending"), ("processing", "pending"), ("done", None)):
        path = root / folder / f"{safe}.json"
        if not _contained(root_real, path):
            return {"ok": False, "error": "bad_id", "reason": "bad_id", "http": 400}
        if not path.is_file():
            continue
        if state == "pending":
            return {"ok": True, "state": "pending", "uuid": safe}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            return {"ok": False, "state": "refused", "reason": "invalid_result", "uuid": safe}
        if not isinstance(payload, dict):
            return {"ok": False, "state": "refused", "reason": "invalid_result", "uuid": safe}
        finished = payload.get("finished_at")
        if payload.get("ok") is True:
            out: dict[str, Any] = {"ok": True, "state": "done", "uuid": safe}
            if "result" in payload:
                out["result"] = payload.get("result")
            if isinstance(finished, str):
                out["finished_at"] = finished
            return out
        out = {
            "ok": True,
            "state": "refused",
            "uuid": safe,
            "reason": payload.get("reason") if isinstance(payload.get("reason"), str) else "refused",
        }
        if isinstance(finished, str):
            out["finished_at"] = finished
        return out
    return {"ok": True, "state": "unknown", "uuid": safe}


def handle_post(body: Any, commands_dir: str | Path | None = None, now: NowFn | None = None) -> dict[str, Any]:
    return submit_command(body, commands_dir=commands_dir, now=now)


def handle_get(command_id: str, commands_dir: str | Path | None = None) -> dict[str, Any]:
    return command_status(command_id, commands_dir=commands_dir)
