#!/usr/bin/env python3
"""Host runner for the work-board command queue.

One pass over pending/*.json. Each file is claimed, re-validated with the
sidecar allowlist, checked against the current board, the kill switch, and
(for C3 and stop) the armed probe, then handled by one fixed function.

Free text is stored and audited. It is never placed on a shell command line.
subprocess is list-form only. This module does not merge or push by itself:
pushdeploy_run_now starts the existing pushdeploy.py with fixed argv, and every
pushdeploy check still applies inside that run (WP-S1, Sarge 9:36 AM PT 12/3).
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import math
import os
import signal
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

DEFAULT_COMMANDS_DIR = "/media/4TB/ops/workboard/commands"
DEFAULT_BOARD_PATH = "/media/4TB/ops/state/workboard.json"
DEFAULT_ARMED_SCRIPT = "/media/4TB/nc-gcs/scripts/assert-safe-to-rebuild.sh"
DEFAULT_WORKSTAGE = "/home/vdroners/.local/bin/workstage"
# Same gateway and env file as pushdeploy.py's no-open-flight-session gate.
DEFAULT_GATEWAY_URL = "http://10.0.0.84:8180"
DEFAULT_GATEWAY_ENV = "/media/4TB/nc-gcs/.env"
# Same checkouts pushdeploy_state.DEFAULT_REPOS reports (run-now head check).
DEFAULT_REPO_PATHS = {"gcs": "/media/4TB/nc-gcs", "tower": "/media/4TB/nc-tower"}
GIT_TIMEOUT_S = 3.0

# Basename of a launcher we accept as the slot-lock process, and the comm
# token of its builder child (the process that receives SIGINT).
LAUNCHERS = {
    "grokjob": ("grok",),
    "cursorjob": ("cursor", "cursor-agent"),
    "clawjob": ("openclaw", "claw"),
    "ccjob": ("claude",),
}


class Refuse(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass
class Config:
    commands_dir: Path
    board_path: Path
    jobs_dir: Path
    audit_log: Path
    kill_switch: Path
    fu_lock: Path
    queue_dir: Path
    needs_sarge: Path
    needs_lock: Path
    answers_log: Path
    acks_path: Path
    workstage: str
    systemd_run: str
    reviews_dir: Path
    grades_dir: Path
    merged_dir: Path
    proc_root: Path
    approvals_dir: Path | None = None
    pushdeploy_enabled: Path | None = None
    pushdeploy_bin: str = ""
    triage_dir: Path | None = None
    flight_probe: str = ""
    gateway_url: str = ""
    gateway_env: str = ""
    audit_mirror: Path | None = None
    armed_script: str = DEFAULT_ARMED_SCRIPT
    armed_timeout: float = 20.0
    launcher: Callable[[list[str]], int] | None = None
    argv_runner: Callable[[list[str]], int] | None = None
    kill: Callable[[int, int], None] | None = None
    alive: Callable[[int | None], bool] | None = None
    armed_check: Callable[[Any], tuple[bool, str]] | None = None
    flight_check: Callable[[Any], tuple[bool, str]] | None = None
    now: Callable[[], float] | None = None
    # WP-S1 fix R1: repo checkouts for the live head of main at run-now, and a
    # test seam for the reader (name, path) -> 40-hex SHA or None.
    repo_paths: dict[str, Path] = field(default_factory=dict)
    head_reader: Callable[[str, Path], str | None] | None = None
    # WP-S1 fix R8: wake notice. ``jobqueue`` is loaded by path (as pushdeploy's
    # post_wake does); empty disables it. ``notify`` replaces notify_webhook in
    # tests so no test can reach the real webhook.
    jobqueue: str = ""
    notify: Callable[..., Any] | None = None


def config_from_env(env: dict[str, str] | None = None, home: str | Path | None = None) -> Config:
    env = os.environ if env is None else env
    home_path = Path(home or env.get("HOME") or str(Path.home()))
    jobs = Path(env.get("WORKBOARD_JOBS_DIR", str(home_path / "claude-jobs")))
    commands = Path(env.get("WORKBOARD_COMMANDS_DIR", DEFAULT_COMMANDS_DIR))
    return Config(
        commands_dir=commands,
        board_path=Path(env.get("WORKBOARD_BOARD_PATH", DEFAULT_BOARD_PATH)),
        jobs_dir=jobs,
        audit_log=Path(env.get("WORKBOARD_AUDIT_LOG", str(jobs / "workboard-audit.log"))),
        kill_switch=jobs / ".workboard-controls.off",
        fu_lock=jobs / ".fu-queue.lock",
        queue_dir=jobs / "queue",
        needs_sarge=jobs / "needs-sarge.jsonl",
        needs_lock=jobs / ".needs-sarge.lock",
        answers_log=jobs / "sarge-answers.log",
        acks_path=jobs / "workboard-acks.json",
        workstage=env.get("WORKBOARD_WORKSTAGE", DEFAULT_WORKSTAGE),
        systemd_run=env.get("WORKBOARD_SYSTEMD_RUN", "systemd-run"),
        reviews_dir=Path(env.get("WORKBOARD_REVIEWS_DIR", str(jobs / "reviews"))),
        grades_dir=Path(env.get("WORKBOARD_GRADES_DIR", str(jobs / "grades"))),
        merged_dir=Path(env.get("WORKBOARD_MERGED_DIR", str(jobs / "merged"))),
        proc_root=Path(env.get("WORKBOARD_PROC_ROOT", "/proc")),
        approvals_dir=jobs / "approvals",
        pushdeploy_enabled=home_path / ".config" / "pushdeploy" / "ENABLED",
        pushdeploy_bin=env.get("WORKBOARD_PUSHDEPLOY", str(home_path / ".local" / "bin" / "pushdeploy.py")),
        triage_dir=jobs / "triage",
        # Open-flight-session probe for run-now: a list-form script that exits 0
        # only when no flight session is open. Unset: ask the gateway directly
        # (same URL and env file pushdeploy's own gate uses).
        flight_probe=env.get("WORKBOARD_FLIGHT_PROBE", ""),
        gateway_url=env.get("WORKBOARD_GATEWAY_URL", DEFAULT_GATEWAY_URL),
        gateway_env=env.get("WORKBOARD_GATEWAY_ENV", DEFAULT_GATEWAY_ENV),
        audit_mirror=commands.parent / "audit.jsonl",
        armed_script=env.get("WORKBOARD_ARMED_SCRIPT", DEFAULT_ARMED_SCRIPT),
        armed_timeout=float(env.get("WORKBOARD_ARMED_TIMEOUT", "20")),
        repo_paths={
            "gcs": Path(env.get("WORKBOARD_REPO_GCS", DEFAULT_REPO_PATHS["gcs"])),
            "tower": Path(env.get("WORKBOARD_REPO_TOWER", DEFAULT_REPO_PATHS["tower"])),
        },
        jobqueue=env.get("WORKBOARD_JOBQUEUE", str(home_path / ".local" / "bin" / "jobqueue")),
    )


def _load_py(alias: str, path: Path):
    if alias in sys.modules:
        return sys.modules[alias]
    spec = importlib.util.spec_from_file_location(alias, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


def allowlist():
    path = Path(__file__).resolve().parents[2] / "sidecar" / "workboard_command.py"
    return _load_py("_wb_e_workboard_command", path)


def _secrets():
    path = Path(__file__).resolve().parents[2] / "sidecar" / "workboard.py"
    return _load_py("_wb_e_workboard", path)


def _locks():
    return _load_py("_wb_e_locks", Path(__file__).resolve().parent / "locks.py")


def _accounts():
    """tools/workboard/accounts.py: the one overage_state rule (R4)."""
    return _load_py("_wb_e_accounts", Path(__file__).resolve().parent / "accounts.py")


def _pd_state():
    """tools/workboard/pushdeploy_state.py: the collector's head_sha (R1)."""
    return _load_py("_wb_e_pushdeploy_state", Path(__file__).resolve().parent / "pushdeploy_state.py")


def _warn(word: str) -> None:
    """One fixed-word line for the journal. Never content, never a value."""
    try:
        print(f"workboard-runner: {word}", file=sys.stderr, flush=True)
    except Exception:
        pass


def _now(cfg: Config) -> float:
    if cfg.now is not None:
        return float(cfg.now())
    return time.time()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pt(epoch: float) -> str:
    try:
        from zoneinfo import ZoneInfo

        stamp = datetime.fromtimestamp(epoch, ZoneInfo("America/Los_Angeles"))
        return stamp.strftime("%Y-%m-%d %H:%M:%S PT")
    except Exception:
        return _iso(epoch)


def _atomic_json(final: Path, payload: dict[str, Any], shared: bool = False) -> None:
    """Temp file in <parent>/../tmp, fsync, rename.

    shared=True is for files the sidecar (root, group vdroners) reads back:
    commands/done. Those are 0660 by fchmod, O_NOFOLLOW, in setgid dirs (R6a).
    Everything else under ~/claude-jobs stays 0600.
    """
    mode = 0o660 if shared else 0o600
    tmp_dir = final.parent.parent / "tmp"
    if shared:
        allowlist().ensure_shared_dir(final.parent)
        allowlist().ensure_shared_dir(tmp_dir)
    else:
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f".{final.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    try:
        try:
            os.fchmod(fd, mode)
            allowlist().write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, final)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (line if line.endswith("\n") else line + "\n").encode("utf-8")
    allowlist().append_record(path, data, 0o600)


def _run_list(cfg: Config, argv: list[str]) -> int:
    if not isinstance(argv, list) or not argv or not all(isinstance(part, str) for part in argv):
        raise Refuse("bad_argv")
    if cfg.argv_runner is not None:
        return int(cfg.argv_runner(list(argv)))
    import subprocess

    proc = subprocess.run(argv, shell=False, capture_output=True, timeout=30, check=False)
    return int(proc.returncode)


def _default_launcher(argv: list[str]) -> int:
    """Start a list-form command and return a pid printed by systemd-run."""
    if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
        raise Refuse("bad_argv")
    import re
    import subprocess

    proc = subprocess.run(argv, shell=False, capture_output=True, timeout=30, check=False)
    if proc.returncode != 0:
        raise Refuse("launch_failed")
    text = proc.stdout.decode("utf-8", "replace")
    match = re.search(r"\b(?:Main PID|PID)[:= ]+(\d+)\b", text)
    if not match:
        raise Refuse("launch_failed")
    return int(match.group(1))


def _launch(cfg: Config, argv: list[str]) -> int:
    fn = cfg.launcher or _default_launcher
    pid = fn(list(argv))
    if not isinstance(pid, int) or pid <= 0:
        raise Refuse("launch_failed")
    return pid


# flock(2) is not a thread lock. The needs-sarge race is two threads in this
# process, so each path also has a threading.Lock. The fu-queue race is another
# process, and that one is the flock.
_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: Path) -> threading.Lock:
    key = str(Path(path))
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def _flock(path: Path, blocking: bool) -> Iterator[int]:
    thread_lock = _thread_lock(path)
    if blocking:
        thread_lock.acquire()
    elif not thread_lock.acquire(blocking=False):
        raise Refuse("runner_running")
    fd = -1
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        if blocking:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Refuse("runner_running") from exc
        yield fd
    finally:
        if fd >= 0:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(fd)
        thread_lock.release()


def _load_board(cfg: Config) -> dict[str, Any] | None:
    try:
        loaded = _secrets().load_workboard(cfg.board_path)
    except Exception:
        return None
    if not isinstance(loaded, dict) or loaded.get("ok") is not True:
        return None
    try:
        raw = json.loads(Path(cfg.board_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    if not isinstance(raw, dict):
        return None
    data = loaded.get("data")
    return {"data": data if isinstance(data, dict) else {}, "raw": raw}


def _dicts(board: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Raw rows win over the sanitized copy so fields the loader drops stay visible."""
    found: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for source_name in ("data", "raw"):
        source = board.get(source_name)
        if not isinstance(source, dict):
            continue
        rows = source.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            ident = row.get("id")
            if not isinstance(ident, str):
                # Queue rows and needs-sarge use id. Skip anything without one
                # unless the caller walks the list another way.
                continue
            if ident not in found:
                order.append(ident)
                found[ident] = dict(row)
            else:
                found[ident].update(row)
    return [found[ident] for ident in order]


def _by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in rows if isinstance(row.get("id"), str)}


def _queue_rows(board: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = _by_id(_dicts(board, "items"))
    for source_name in ("data", "raw"):
        source = board.get(source_name)
        if not isinstance(source, dict):
            continue
        queues = source.get("queues")
        if not isinstance(queues, list):
            continue
        for queue in queues:
            if not isinstance(queue, dict):
                continue
            nested = queue.get("rows")
            if not isinstance(nested, list):
                continue
            for row in nested:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    rows[row["id"]] = {**rows.get(row["id"], {}), **row}
    return rows


def _ensure_on_board(record: dict[str, Any], board: dict[str, Any]) -> None:
    verb = record["verb"]
    args = record["args"]
    items = _by_id(_dicts(board, "items"))
    needs = _by_id(_dicts(board, "needs_sarge"))
    rows = _queue_rows(board)
    if verb in {"ack_problem", "mark_grade", "stop_job", "requeue_findings"}:
        if args["item"] not in items and args["item"] not in rows:
            raise Refuse("stale_board")
    elif verb in PREVIEW_OR_BOARDLESS:
        # pushdeploy and overage verbs: the preview hash (or nothing, for
        # pause and revoke) is the board check.
        return
    elif verb == "answer_needs_sarge":
        if args["id"] not in needs:
            raise Refuse("stale_board")
    elif verb == "move_builder":
        if args["row"] not in rows and args["row"] not in items:
            raise Refuse("stale_board")
    else:
        raise Refuse("unknown_verb")


def _run_armed(cfg: Config) -> tuple[bool, str]:
    fn = cfg.armed_check
    if fn is None:
        try:
            from armed import is_safe
        except Exception:
            return False, "unknown"
        fn = is_safe
    try:
        result = fn(cfg)
    except Exception:
        return False, "unknown"
    if not isinstance(result, tuple) or len(result) != 2 or result[0] is not True:
        reason = result[1] if isinstance(result, tuple) and len(result) == 2 else None
        if not isinstance(reason, str) or reason.strip() == "":
            return False, "unknown"
        return False, reason
    return True, "ok"


def _needs_armed(verb: str) -> bool:
    mod = allowlist()
    return bool(mod.touches_running(verb) or mod.verb_class(verb) == "C3")


def _manifest_path(cfg: Config, queue_id: str) -> Path:
    if allowlist().ID_RE.fullmatch(queue_id) is None:
        raise Refuse("bad_queue")
    cfg.queue_dir.mkdir(parents=True, exist_ok=True)
    path = (cfg.queue_dir / f"{queue_id}.state.json").resolve()
    path.relative_to(cfg.queue_dir.resolve())
    return path


def _read_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise Refuse("manifest_missing")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise Refuse("manifest_unreadable") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise Refuse("manifest_unreadable")
    return payload


def _write_manifest(path: Path, payload: dict[str, Any]) -> None:
    _atomic_json(path, payload)


def _row_started(row: dict[str, Any]) -> bool:
    return str(row.get("state") or "").upper() == "STARTED"


def _row_waiting_state(row: dict[str, Any]) -> bool:
    return str(row.get("state") or "").lower() in {"queued", "held"}


def _security(row: dict[str, Any] | None) -> bool:
    if not isinstance(row, dict):
        return False
    return str(row.get("type") or "").lower() == "security"


def _masked_note(note: str) -> str:
    capped = note[:500]
    masked = _secrets().mask_secrets(capped, "note")
    return masked if isinstance(masked, str) else ""


def _do_grade(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    item = record["args"]["item"]
    grade = record["args"]["grade"]
    argv = [cfg.workstage, item, "grade", grade]
    note = record.get("note")
    if isinstance(note, str) and note.strip() != "":
        argv.append(_masked_note(note))
    if _run_list(cfg, argv) != 0:
        raise Refuse("workstage_failed")
    return {"item": item, "grade": grade}


def _attempt_token(item: dict[str, Any]) -> str:
    """Same token collect._attempt_token writes. A new run is a new problem."""
    attempts = item.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        return ""
    last = attempts[-1]
    if not isinstance(last, dict):
        return ""
    run_id = last.get("run_id")
    if isinstance(run_id, str) and run_id.strip():
        return run_id.strip()[:200]
    n = last.get("n")
    started = last.get("started_at") if isinstance(last.get("started_at"), str) else ""
    n_text = "" if n is None else str(n)
    return (n_text + "@" + started)[:200]


def _do_ack(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    item = record["args"]["item"]
    current: dict[str, Any] = {"acks": {}}
    if cfg.acks_path.is_file():
        try:
            loaded = json.loads(cfg.acks_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("acks"), dict):
                current = loaded
        except (OSError, json.JSONDecodeError, UnicodeError):
            current = {"acks": {}}
    row = _by_id(_dicts(board, "items")).get(item, {})
    stage = row.get("stage") if isinstance(row.get("stage"), str) else ""
    problem = row.get("problem") if isinstance(row.get("problem"), str) else ""
    acks = current.setdefault("acks", {})
    acks[item] = {
        "user": record["user"],
        "at": _iso(_now(cfg)),
        "note": record.get("note") if isinstance(record.get("note"), str) else "",
        "stage": stage[:80],
        "problem": problem[:80],
        "attempt": _attempt_token(row),
    }
    _atomic_json(cfg.acks_path, current)
    return {"item": item}


def _events(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _already_answered(events: list[dict[str, Any]], question_id: str) -> bool:
    for event in events:
        if event.get("id") != question_id:
            continue
        if "answer" in event or event.get("via") in {"board", "chat"}:
            return True
        if event.get("kind") in {"answer", "withdraw"}:
            return True
        # withdraw is {id, reason, at} and has no question text.
        if "reason" in event and "question" not in event and "answer" not in event:
            return True
    return False


def _do_answer(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    question_id = record["args"]["id"]
    note = record.get("note")
    if not isinstance(note, str) or note.strip() == "":
        raise Refuse("note_required")
    answer = note[:500].replace("\n", " ").replace("\r", " ")
    with _flock(cfg.needs_lock, blocking=True):
        events = _events(cfg.needs_sarge)
        if _already_answered(events, question_id):
            raise Refuse("already_answered")
        event = {
            "id": question_id,
            "via": "board",
            "answer": answer,
            "option_index": None,
            "by": record["user"],
            "at": _iso(_now(cfg)),
        }
        _append_line(cfg.needs_sarge, json.dumps(event, sort_keys=True, separators=(",", ":")))
        _append_line(
            cfg.answers_log,
            f"{_pt(_now(cfg))} {question_id} board {answer}",
        )
    return {"id": question_id, "via": "board"}


def _cmdline(proc_root: Path, pid: int) -> list[str]:
    raw = (proc_root / str(pid) / "cmdline").read_bytes()
    return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]


def _launcher_for(argv: list[str], job: str) -> str | None:
    found = None
    named = False
    for index, arg in enumerate(argv):
        base = Path(arg).name
        if base in LAUNCHERS:
            found = base
        if arg == job or arg == f"--name={job}":
            named = True
        if arg == "--name" and index + 1 < len(argv) and argv[index + 1] == job:
            named = True
    if found and named:
        return found
    return None


def _children(proc_root: Path, parent: int) -> list[int]:
    kids: list[int] = []
    if not proc_root.is_dir():
        return kids
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            ppid = int(stat_text.rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        if ppid == parent:
            kids.append(int(entry.name))
    return kids


def _is_builder_child(proc_root: Path, pid: int, tokens: tuple[str, ...]) -> bool:
    try:
        comm = (proc_root / str(pid) / "comm").read_text(encoding="utf-8", errors="replace").strip()
        argv = _cmdline(proc_root, pid)
    except OSError:
        return False
    base = Path(argv[0]).name if argv else ""
    for token in tokens:
        if comm == token or token in comm or base == token:
            return True
    return False


def _slots(cfg: Config) -> list[dict[str, Any]]:
    locks = _locks()
    alive = cfg.alive or locks.pid_alive
    return locks.read_slots(str(cfg.jobs_dir), alive=alive)


def _prepare_stop(cfg: Config, record: dict[str, Any]) -> dict[str, Any]:
    item = record["args"]["item"]
    slots = _slots(cfg)
    mine = [slot for slot in slots if slot.get("job") == item and slot.get("alive") and isinstance(slot.get("pid"), int)]
    if not mine:
        others = [
            slot for slot in slots
            if slot.get("alive") and isinstance(slot.get("job"), str) and slot.get("job") != item
        ]
        if others:
            raise Refuse("lock_not_for_item")
        raise Refuse("not_running")
    slot = mine[0]
    pid = int(slot["pid"])
    try:
        argv = _cmdline(cfg.proc_root, pid)
    except OSError as exc:
        raise Refuse("cmdline_unreadable") from exc
    launcher = _launcher_for(argv, item)
    if launcher is None:
        raise Refuse("cmdline_mismatch")
    tokens = LAUNCHERS[launcher]
    children = [
        child for child in _children(cfg.proc_root, pid)
        if _is_builder_child(cfg.proc_root, child, tokens)
    ]
    if len(children) != 1:
        raise Refuse("no_builder_child")
    return {"lock_pid": pid, "child": children[0], "launcher": launcher, "item": item}


def _signal_stop(cfg: Config, ctx: dict[str, Any]) -> dict[str, Any]:
    # Re-read the lock process immediately before the signal. If it no longer
    # matches this item, do not signal anything.
    try:
        argv = _cmdline(cfg.proc_root, int(ctx["lock_pid"]))
    except OSError as exc:
        raise Refuse("cmdline_unreadable") from exc
    if _launcher_for(argv, str(ctx["item"])) != ctx["launcher"]:
        raise Refuse("cmdline_mismatch")
    child = int(ctx["child"])
    if child not in _children(cfg.proc_root, int(ctx["lock_pid"])):
        raise Refuse("no_builder_child")
    kill = cfg.kill or os.kill
    try:
        kill(child, signal.SIGINT)
    except ProcessLookupError as exc:
        raise Refuse("not_running") from exc
    except PermissionError as exc:
        raise Refuse("not_permitted") from exc
    return {"item": ctx["item"], "signaled": child, "signal": "SIGINT"}


def _latest_file(directory: Path, item: str) -> Path | None:
    if not directory.is_dir():
        return None
    found: list[Path] = []
    for path in directory.iterdir():
        if not path.is_file():
            continue
        name = path.name
        if name == item or name.startswith(item + ".") or name.startswith(item + "-"):
            found.append(path)
    if not found:
        return None
    found.sort(key=lambda path: (path.stat().st_mtime, path.name))
    return found[-1]


def _next_requeue_id(cfg: Config, item: str) -> str:
    import re

    pattern = re.compile(r"^" + re.escape(item) + r"-r(\d+)$")
    highest = 0
    if cfg.queue_dir.is_dir():
        for path in cfg.queue_dir.glob("*.state.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeError):
                continue
            rows = payload.get("rows") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                match = pattern.fullmatch(str(row.get("id") or ""))
                if match:
                    highest = max(highest, int(match.group(1)))
    return f"{item}-r{highest + 1}"


def _queue_for_item(record: dict[str, Any], board: dict[str, Any]) -> str:
    item = _by_id(_dicts(board, "items")).get(record["args"]["item"], {})
    queue = item.get("queue")
    if isinstance(queue, str) and allowlist().ID_RE.fullmatch(queue):
        return queue
    queues = _dicts(board, "queues")
    if queues and isinstance(queues[0].get("id"), str):
        return str(queues[0]["id"])
    raise Refuse("stale_board")


def _do_requeue(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    item = record["args"]["item"]
    review = _latest_file(cfg.reviews_dir, item)
    grade_file = _latest_file(cfg.grades_dir, item)
    if review is None and grade_file is None:
        raise Refuse("no_findings")
    builder = record["args"].get("builder")
    item_row = _by_id(_dicts(board, "items")).get(item, {})
    if not isinstance(builder, str):
        current = item_row.get("builder")
        builder = current if isinstance(current, str) else "grok"
    if builder not in {"grok", "cursor", "openclaw"}:
        raise Refuse("bad_builder")
    if _security(item_row) and builder == "openclaw":
        raise Refuse("security_row")
    queue_id = _queue_for_item(record, board)
    path = _manifest_path(cfg, queue_id)
    new_id = _next_requeue_id(cfg, item)
    row = {
        "id": new_id,
        "state": "held",
        "item": item,
        "builder": builder,
        "review": str(review) if review is not None else None,
        "grade_file": str(grade_file) if grade_file is not None else None,
    }
    with _flock(cfg.fu_lock, blocking=True):
        if path.is_file():
            payload = _read_manifest(path)
        else:
            payload = {"queue": queue_id, "rows": []}
        payload["rows"].append(row)
        if row["state"] != "held":
            raise Refuse("not_held")
        _write_manifest(path, payload)
    return {"id": new_id, "state": "held", "queue": queue_id}


def _find_manifest_row(cfg: Config, row_id: str) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    if not cfg.queue_dir.is_dir():
        raise Refuse("manifest_missing")
    for path in sorted(cfg.queue_dir.glob("*.state.json")):
        try:
            payload = _read_manifest(path)
        except Refuse:
            continue
        for row in payload["rows"]:
            if isinstance(row, dict) and row.get("id") == row_id:
                return path, payload, row
    raise Refuse("row_missing")


def _do_move(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    row_id = record["args"]["row"]
    builder = record["args"]["builder"]
    if builder not in {"grok", "cursor", "openclaw"}:
        raise Refuse("bad_builder")
    lowered = builder.lower()
    if "claude" in lowered or "opus" in lowered:
        raise Refuse("bad_builder")
    path, payload, row = _find_manifest_row(cfg, row_id)
    if _row_started(row) or not _row_waiting_state(row):
        raise Refuse("row_started")
    item_id = row.get("item") if isinstance(row.get("item"), str) else row_id
    item_row = _by_id(_dicts(board, "items")).get(item_id)
    if (_security(row) or _security(item_row)) and builder == "openclaw":
        raise Refuse("security_row")
    with _flock(cfg.fu_lock, blocking=True):
        path, payload, row = _find_manifest_row(cfg, row_id)
        if _row_started(row) or not _row_waiting_state(row):
            raise Refuse("row_started")
        row["builder"] = builder
        model = row.get("model")
        if isinstance(model, str) and ("opus" in model.lower() or "claude" in model.lower()):
            row.pop("model", None)
        _write_manifest(path, payload)
    return {"row": row_id, "builder": builder}


def _need_path(value: Path | None, reason: str) -> Path:
    if value is None:
        raise Refuse(reason)
    return Path(value)


def _do_pd_pause(cfg: Config, _record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    """Remove ~/.config/pushdeploy/ENABLED. Pausing twice is fine."""
    flag = _need_path(cfg.pushdeploy_enabled, "pushdeploy_unconfigured")
    try:
        mode = os.lstat(flag).st_mode
    except FileNotFoundError:
        return {"enabled": False, "was_enabled": False}
    import stat as stat_mod

    if not stat_mod.S_ISREG(mode):
        raise Refuse("enabled_flag_not_a_file")
    flag.unlink()
    if flag.exists():
        raise Refuse("pause_failed")
    return {"enabled": False, "was_enabled": True}


def _do_pd_resume(cfg: Config, _record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    """Create ENABLED. O_EXCL|O_NOFOLLOW so a planted symlink is not followed."""
    flag = _need_path(cfg.pushdeploy_enabled, "pushdeploy_unconfigured")
    if os.path.lexists(flag):
        if flag.is_symlink() or not flag.is_file():
            raise Refuse("enabled_flag_not_a_file")
        return {"enabled": True, "was_enabled": True}
    flag.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(flag), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return {"enabled": True, "was_enabled": True}
    os.close(fd)
    return {"enabled": True, "was_enabled": False}


def _read_gateway_token(env_file: str) -> str | None:
    """GATEWAY_SERVICE_TOKEN from the GCS env file, the same file pushdeploy reads.

    The value is only placed in one request header; it is never logged,
    returned, audited or put on a command line.
    """
    import re

    try:
        fd = os.open(env_file, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        text = os.read(fd, 262144).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        os.close(fd)
    for line in text.splitlines():
        match = re.match(r"\s*GATEWAY_SERVICE_TOKEN\s*=\s*(.*)$", line)
        if match:
            value = match.group(1).strip().strip("'\"")
            return value or None
    return None


def gateway_flight_check(cfg: Config, opener: Callable[..., Any] | None = None) -> tuple[bool, str]:
    """No open flight session, asked of the gateway (GET /api/flights/active).

    Safe only on HTTP 200 with {"flights": []}. Anything else refuses with a
    fixed word: no token, unreachable, bad status, bad body, or flights open.
    """
    url = (cfg.gateway_url or "").rstrip("/")
    if not url.startswith(("http://", "https://")) or not cfg.gateway_env:
        return False, "flight_probe_missing"
    token = _read_gateway_token(cfg.gateway_env)
    if token is None:
        return False, "flight_probe_no_token"
    import urllib.request

    req = urllib.request.Request(url + "/api/flights/active", headers={"Authorization": "Bearer " + token})
    open_fn = opener or _no_redirect_opener().open
    try:
        with open_fn(req, timeout=10) as resp:
            status = int(getattr(resp, "status", 0))
            raw = resp.read(1048576)
    except Exception:
        return False, "flight_probe_unknown"
    if status != 200:
        return False, "flight_probe_unknown"
    try:
        body = json.loads(raw.decode("utf-8", "replace") or "null")
    except ValueError:
        return False, "flight_probe_unknown"
    flights = body.get("flights") if isinstance(body, dict) else None
    if not isinstance(flights, list):
        return False, "flight_probe_unknown"
    if flights:
        return False, "flight_session_open"
    return True, "ok"


def _no_redirect_opener():
    """An opener that never follows a 3xx (R9).

    urllib's default redirect handler re-sends the Authorization header to the
    Location target. Here a 3xx surfaces as an HTTPError, which the caller
    turns into flight_probe_unknown.
    """
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
            return None

    return urllib.request.build_opener(_NoRedirect())


def _run_flight_check(cfg: Config) -> tuple[bool, str]:
    """Open-flight-session probe for run-now. Fail closed on every doubt.

    Order: an injected check (tests), then a configured probe script, then the
    gateway check. pushdeploy repeats its own flight-session gate inside the run.
    """
    fn = cfg.flight_check
    if fn is None and not (cfg.flight_probe or "").strip():
        fn = gateway_flight_check
    if fn is None:
        probe = (cfg.flight_probe or "").strip()

        def fn(_cfg: Config) -> tuple[bool, str]:
            path = Path(probe)
            if not path.is_file() or not os.access(path, os.X_OK):
                return False, "flight_probe_missing"
            try:
                rc = _run_list(cfg, [str(path)])
            except Exception:
                return False, "flight_probe_unknown"
            return (True, "ok") if rc == 0 else (False, "flight_session_open")

    try:
        result = fn(cfg)
    except Exception:
        return False, "flight_probe_unknown"
    if isinstance(result, tuple) and len(result) == 2 and result[0] is True:
        return True, "ok"
    reason = result[1] if isinstance(result, tuple) and len(result) == 2 else None
    if not isinstance(reason, str) or not reason.strip():
        return False, "flight_probe_unknown"
    return False, reason


def run_now_argv(cfg: Config, record: dict[str, Any], epoch: float) -> list[str]:
    """Fixed argv. Only the validated repo and mode enums vary; no free text."""
    mod = allowlist()
    repo = record["args"]["repo"]
    mode = record["args"].get("mode")
    if mod.REPO_RE.fullmatch(repo) is None or (mode is not None and mod.PD_MODE_RE.fullmatch(mode) is None):
        raise Refuse("bad_argv")
    if not cfg.pushdeploy_bin:
        raise Refuse("pushdeploy_unconfigured")
    ts = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%d%H%M%S")
    argv = [
        cfg.systemd_run,
        "--user",
        f"--unit=pushdeploy-now-{repo}-{ts}",
        "--collect",
        "/usr/bin/python3",
        cfg.pushdeploy_bin,
        "run",
        "--live",
        "--repo",
        repo,
    ]
    if mode is not None:
        argv.append("--" + mode)
    return argv


def _confirmed_facts(record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    """The facts the confirmed hash covers, re-derived from the board the
    runner already checked the hash against (check_preview in _handle)."""
    mod = allowlist()
    try:
        facts, _blockers = mod.preview_facts(record["verb"], record["args"], board.get("data"))
    except mod.PreviewError as exc:
        raise Refuse(exc.reason) from exc
    return facts


def live_head(cfg: Config, repo: str) -> str | None:
    """Full SHA of main in the repo checkout now, or None. List-form git only."""
    path = cfg.repo_paths.get(repo) if isinstance(cfg.repo_paths, dict) else None
    if path is None:
        return None
    try:
        if cfg.head_reader is not None:
            sha = cfg.head_reader(repo, Path(path))
        else:
            sha = _pd_state().head_sha(Path(path), GIT_TIMEOUT_S)
    except Exception:
        return None
    return sha if isinstance(sha, str) and allowlist().HEAD_RE.fullmatch(sha) else None


def _do_pd_run_now(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    """Bound to the reviewed revision (R1): the confirmed head must still be main.

    The head stays off the command line; pushdeploy reads main itself and
    re-runs every gate. The confirmed head goes into the result and audit.
    """
    mod = allowlist()
    repo = record["args"]["repo"]
    confirmed = _confirmed_facts(record, board).get("head")
    if not isinstance(confirmed, str) or mod.HEAD_RE.fullmatch(confirmed) is None:
        raise Refuse("head_not_reported")
    argv = run_now_argv(cfg, record, _now(cfg))
    current = live_head(cfg, repo)
    if current is None:
        raise Refuse("head_unavailable")
    if current != confirmed:
        raise Refuse("stale_head")
    if _run_list(cfg, argv) != 0:
        raise Refuse("launch_failed")
    # Launched, not finished: pushdeploy's own checks decide the deploy.
    return {"repo": repo, "mode": record["args"].get("mode"), "launched": True, "unit": argv[2][7:],
            "head": confirmed}


def _do_pd_clear_flag(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    """Rename one uncleared STOP-/PUSHDEPLOY- file to <name>.cleared-<ts>-board.

    R3: only the file the operator confirmed. Its mtime (to the second, the
    rule pipeline.build_triage uses for ``since``) must equal the confirmed
    row's since; a file recreated under the same name is refused.
    """
    import stat as stat_mod

    triage = _need_path(cfg.triage_dir, "triage_unconfigured")
    flag = record["args"]["flag"]
    row = _confirmed_facts(record, board).get("flag")
    since = allowlist().parse_stamp(row.get("since") if isinstance(row, dict) else None)
    if since is None:
        raise Refuse("flag_since_unknown")
    with _flock(triage / ".workboard-clear.lock", blocking=True):
        try:
            names = [entry.name for entry in os.scandir(triage)]
        except OSError as exc:
            raise Refuse("triage_unreadable") from exc
        matches = [
            name for name in names
            if name.endswith(".md")
            and ".cleared-" not in name
            and name.startswith(("STOP-", "PUSHDEPLOY-"))
            and name[: -len(".md")].lower() == flag
        ]
        if not matches:
            raise Refuse("flag_missing")
        if len(matches) != 1:
            raise Refuse("flag_ambiguous")
        name = matches[0]
        source = triage / name
        # Trap 6: stale-check the source before the new name exists.
        try:
            st = os.lstat(source)
        except FileNotFoundError as exc:
            raise Refuse("flag_missing") from exc
        if not stat_mod.S_ISREG(st.st_mode):
            raise Refuse("flag_not_a_file")
        if math.floor(st.st_mtime) != math.floor(since):
            raise Refuse("flag_replaced")
        stamp = datetime.fromtimestamp(_now(cfg), timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = triage / f"{name}.cleared-{stamp}-board"
        if os.path.lexists(target):
            raise Refuse("clear_target_exists")
        os.rename(source, target)
        if os.path.lexists(source) or not target.is_file():
            raise Refuse("clear_unconfirmed")
    return {"flag": flag, "cleared_as": target.name}


def _overage_path(cfg: Config, account: str) -> Path:
    mod = allowlist()
    if mod.never_account(account) or account not in mod.OVERAGE_ACCOUNTS:
        raise Refuse("never_account" if mod.never_account(account) else "bad_account")
    root = _need_path(cfg.approvals_dir, "approvals_unconfigured")
    return root / f"overage-{account}.json"


def _read_overage(path: Path) -> dict[str, Any] | None:
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        data = json.loads(os.read(fd, 65536))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    return data if isinstance(data, dict) else None


def write_approval(path: Path, payload: dict[str, Any]) -> None:
    """Atomic: temp in the same dir (O_EXCL|O_NOFOLLOW), fsync, rename, fsync dir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if os.path.islink(path) or (os.path.lexists(path) and not os.path.isfile(path)):
        raise Refuse("approval_not_a_file")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            allowlist().write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    dfd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


@contextmanager
def _overage_lock(cfg: Config) -> Iterator[int]:
    """Exclusive flock on <approvals>/.overage.lock for approve, shorten and
    revoke, so the live check and the write are one step (R4)."""
    root = _need_path(cfg.approvals_dir, "approvals_unconfigured")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _flock(root / ".overage.lock", blocking=True) as fd:
        yield fd


def _live_overage_until(cfg: Config, account: str, now: float) -> float | None:
    """Effective until of the live approval file, or None when it is off.

    Same rule as the collector (accounts.overage_state): valid json, account
    matches, until parses, strictly future, within 12 h.
    """
    try:
        state = _accounts().overage_state(account, True, cfg.approvals_dir, now)
    except Exception as exc:
        raise Refuse("overage_state_unavailable") from exc
    if not isinstance(state, dict) or state.get("state") not in allowlist().ACTIVE_OVERAGE:
        return None
    until = allowlist().parse_stamp(state.get("until"))
    if until is None:
        raise Refuse("overage_state_unavailable")
    return until


def _confirmed_overage_until(facts: dict[str, Any]) -> float | None:
    """current_until the operator saw; None when the board said off."""
    if facts.get("state") not in allowlist().ACTIVE_OVERAGE:
        return None
    until = allowlist().parse_stamp(facts.get("current_until"))
    if until is None:
        raise Refuse("stale_overage")
    return until


def _same_second(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.floor(a) == math.floor(b)


def _overage_payload(cfg: Config, record: dict[str, Any], until: float, now: float) -> dict[str, Any]:
    reason = record.get("reason")
    return {
        "account": record["args"]["account"],
        "user": record["user"],
        "at": _iso(now),
        "until": record["args"]["until"],
        "duration_s": int(until - now),
        "reason": _masked_note(reason) if isinstance(reason, str) else "",
    }


def _requested_until(record: dict[str, Any], now: float) -> float:
    mod = allowlist()
    until = mod.parse_until(record["args"]["until"])
    if until is None:
        raise Refuse("bad_arg:until")
    window = mod.check_until(until, now)
    if window:
        raise Refuse(window)
    return until


def _do_approve_overage(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    account = record["args"]["account"]
    path = _overage_path(cfg, account)
    confirmed = _confirmed_overage_until(_confirmed_facts(record, board))
    with _overage_lock(cfg):
        # Fix r2 S5: one clock sample taken after the lock wait, for the live
        # read, the window check and the payload.
        now = _now(cfg)
        until = _requested_until(record, now)
        live = _live_overage_until(cfg, account, now)
        if not _same_second(live, confirmed):
            raise Refuse("stale_overage")
        payload = _overage_payload(cfg, record, until, now)
        write_approval(path, payload)
    adjusted = live is not None
    return {
        "account": account,
        "until": payload["until"],
        "duration_s": payload["duration_s"],
        "replaced_until": _iso(live) if live is not None else None,
        "outcome": "adjusted" if adjusted else "approved",
    }


def _do_shorten_overage(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    """R7: one-confirm C1. Only a sooner, still-future until on an active approval."""
    account = record["args"]["account"]
    path = _overage_path(cfg, account)
    confirmed = _confirmed_overage_until(_confirmed_facts(record, board))
    with _overage_lock(cfg):
        now = _now(cfg)  # fix r2 S5: after the lock wait, used for every check below
        until = _requested_until(record, now)
        live = _live_overage_until(cfg, account, now)
        if not _same_second(live, confirmed):
            raise Refuse("stale_overage")
        if live is None or not (now < until and math.floor(until) < math.floor(live)):
            raise Refuse("not_a_shortening")
        payload = _overage_payload(cfg, record, until, now)
        write_approval(path, payload)
    return {
        "account": account,
        "until": payload["until"],
        "duration_s": payload["duration_s"],
        "replaced_until": _iso(live),
        "outcome": "adjusted",
    }


def _do_revoke_overage(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    account = record["args"]["account"]
    path = _overage_path(cfg, account)
    with _overage_lock(cfg):
        existed = os.path.lexists(path)
        if existed:
            path.unlink()
        if os.path.lexists(path):
            raise Refuse("revoke_unconfirmed")
    return {"account": account, "revoked": existed}


PREVIEW_OR_BOARDLESS = frozenset(
    {
        "pushdeploy_pause",
        "pushdeploy_resume",
        "pushdeploy_run_now",
        "pushdeploy_clear_flag",
        "approve_overage",
        "revoke_overage",
        "shorten_overage",
    }
)

# R6e: these add permission or touch the release path. Each writes a
# "started" line to the canonical log first and refuses if it cannot.
FAIL_CLOSED_AUDIT = frozenset(
    {"pushdeploy_resume", "pushdeploy_run_now", "pushdeploy_clear_flag", "approve_overage"}
)

_ACTIONS = {
    "ack_problem": _do_ack,
    "mark_grade": _do_grade,
    "answer_needs_sarge": _do_answer,
    "requeue_findings": _do_requeue,
    "move_builder": _do_move,
    "pushdeploy_pause": _do_pd_pause,
    "pushdeploy_resume": _do_pd_resume,
    "pushdeploy_run_now": _do_pd_run_now,
    "pushdeploy_clear_flag": _do_pd_clear_flag,
    "approve_overage": _do_approve_overage,
    "revoke_overage": _do_revoke_overage,
    "shorten_overage": _do_shorten_overage,
}


def _dispatch(
    cfg: Config, record: dict[str, Any], board: dict[str, Any], command_id: str | None = None
) -> dict[str, Any]:
    verb = record["verb"]
    if verb == "stop_job":
        ctx = _prepare_stop(cfg, record)
        if _needs_armed(verb):
            ok, why = _run_armed(cfg)
            if not ok:
                raise Refuse(why or "unknown")
        return _signal_stop(cfg, ctx)
    if _needs_armed(verb):
        ok, why = _run_armed(cfg)
        if not ok:
            raise Refuse(why or "unknown")
    if allowlist().VERBS.get(verb, {}).get("flight_check"):
        ok, why = _run_flight_check(cfg)
        if not ok:
            raise Refuse(why)
    action = _ACTIONS.get(verb)
    if action is None:
        raise Refuse("unknown_verb")
    if verb in FAIL_CLOSED_AUDIT and not _audit_started(cfg, record, command_id):
        raise Refuse("audit_unavailable")
    return action(cfg, record, board)


def _canonical(
    cfg: Config,
    record: dict[str, Any],
    outcome: str,
    detail: str | None,
    command_id: str | None,
    result: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(raw payload, masked line) for ~/claude-jobs/workboard-audit.log."""
    payload = {
        "user": record.get("user"),
        "verb": record.get("verb"),
        "args": record.get("args"),
        "outcome": outcome,
        "reason": record.get("reason") if record.get("reason") else detail,
        "detail": detail,
        "note": record.get("note"),
        "confirm_text": record.get("confirm_text"),
        "preview_hash": record.get("preview_hash"),
        "uuid": command_id,
        "source": "runner",
        "at": _iso(_now(cfg)),
    }
    try:
        masked = _secrets().mask_secrets(payload)
    except Exception:
        masked = {"user": record.get("user"), "verb": record.get("verb"), "outcome": outcome, "reason": detail}
    if not isinstance(masked, dict):
        masked = {"outcome": outcome, "reason": detail}
    if isinstance(result, dict):
        masked["result"] = _audit_result(result)
    return payload, masked


def _audit_started(cfg: Config, record: dict[str, Any], command_id: str | None) -> bool:
    """Canonical "started" line before a host mutation. False: do not mutate."""
    _payload, masked = _canonical(cfg, record, "started", None, command_id, None)
    try:
        _append_line(cfg.audit_log, json.dumps(masked, sort_keys=True, separators=(",", ":")))
    except OSError:
        _warn("audit log unavailable")
        return False
    return True


def _audit(
    cfg: Config,
    record: dict[str, Any],
    outcome: str,
    detail: str | None,
    command_id: str | None = None,
    result: dict[str, Any] | None = None,
) -> None:
    payload, masked = _canonical(cfg, record, outcome, detail, command_id, result)
    try:
        _append_line(cfg.audit_log, json.dumps(masked, sort_keys=True, separators=(",", ":")))
    except OSError:
        _warn("audit log append failed")
    if cfg.audit_mirror is None:
        return
    # The mirror is what the Audit tab reads. No free text at all: the reason
    # is the machine word, args are validated ids/enums, result is ids/stamps.
    mirror = {
        "at": payload["at"],
        "source": "runner",
        "uuid": command_id,
        "user": _safe_token(record.get("user"), 64),
        "verb": _safe_token(record.get("verb"), 40) or "invalid",
        "args": _safe_args(record.get("args")),
        "outcome": outcome,
        "reason": allowlist().safe_reason(detail),
        "preview_hash": _safe_token(record.get("preview_hash"), 64),
    }
    if isinstance(result, dict):
        mirror["detail"] = _audit_result(result)
    try:
        cleaned = _secrets().mask_secrets(mirror)
    except Exception:
        cleaned = {"at": payload["at"], "outcome": outcome, "reason": detail}
    if not isinstance(cleaned, dict):
        cleaned = {"outcome": outcome}
    # mask_secrets treats any 40-hex string as a secret. A git SHA that passed
    # HEAD_RE is not one, and the Audit tab needs it (R1).
    head = result.get("head") if isinstance(result, dict) else None
    if isinstance(head, str) and allowlist().HEAD_RE.fullmatch(head) and isinstance(cleaned.get("detail"), dict):
        cleaned["detail"]["head"] = head
    if not allowlist().append_audit(Path(cfg.audit_mirror), cleaned):
        _warn("audit mirror append failed")


_AUDIT_RESULT_KEYS = ("account", "until", "duration_s", "replaced_until", "outcome", "revoked",
                      "enabled", "was_enabled", "repo", "mode", "launched", "unit", "flag", "cleared_as",
                      "head")


def _safe_token(value: Any, limit: int) -> str | None:
    """A tampered file can carry anything; the mirror keeps only plain tokens."""
    import re

    if not isinstance(value, str) or len(value) > limit:
        return None
    return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:@-]*", value) else None


def _safe_args(args: Any) -> dict[str, str] | None:
    if not isinstance(args, dict) or len(args) > 4:
        return None
    out: dict[str, str] = {}
    for key, value in args.items():
        k, v = _safe_token(key, 40), _safe_token(value, 80)
        if k is None or v is None:
            return None
        out[k] = v
    return out


def _audit_result(result: dict[str, Any]) -> dict[str, Any]:
    return {k: result[k] for k in _AUDIT_RESULT_KEYS if k in result and isinstance(result[k], (str, int, bool, type(None)))}


# R8: who wakes Alfred. A successful approval-type write, and any runner-level
# refusal or unknown outcome of a C3 verb. Pause, revoke, clear-flag, C0/C1: no.
WAKE_ON_SUCCESS = frozenset({"approve_overage", "shorten_overage", "pushdeploy_resume", "pushdeploy_run_now"})
WAKE_ON_REFUSAL = frozenset({"pushdeploy_resume", "pushdeploy_run_now", "approve_overage"})


def _word(value: Any) -> str | None:
    """A plain refusal/outcome word: the part before ':' and nothing else."""
    import re

    if not isinstance(value, str):
        return None
    head = value.split(":", 1)[0]
    return head if re.fullmatch(r"[a-z0-9_]{1,40}", head) else None


def _wake_parts(record: dict[str, Any], ok: bool, outcome: str, detail: str | None,
                result: dict[str, Any] | None) -> list[str]:
    """Validated tokens only: verb, account, until, repo, user, outcome, reason."""
    mod = allowlist()
    verb = record.get("verb")
    args = record.get("args") if isinstance(record.get("args"), dict) else {}
    parts = [f"verb={verb}"]
    account = args.get("account")
    if isinstance(account, str) and mod.ACCOUNT_RE.fullmatch(account):
        parts.append(f"account={account}")
    until = args.get("until")
    if isinstance(until, str) and mod.UNTIL_RE.fullmatch(until):
        parts.append(f"until={until}")
    repo = args.get("repo")
    if isinstance(repo, str) and mod.REPO_RE.fullmatch(repo):
        parts.append(f"repo={repo}")
    user = record.get("user")
    if isinstance(user, str) and mod.USER_RE.fullmatch(user):
        parts.append(f"user={user}")
    if ok:
        word = _word(result.get("outcome")) if isinstance(result, dict) else None
        parts.append(f"outcome={word or 'ok'}")
    else:
        parts.append(f"outcome={_word(outcome) or 'refused'}")
        parts.append(f"reason={_word(detail) or 'refused'}")
    return parts


def _load_jobqueue(path: str):
    """Load ~/.local/bin/jobqueue by path, as pushdeploy.post_wake does. Read-only."""
    import importlib.machinery

    loader = importlib.machinery.SourceFileLoader("_wb_jobqueue", path)
    spec = importlib.util.spec_from_loader("_wb_jobqueue", loader)
    if spec is None:
        raise ImportError("jobqueue")
    module = importlib.util.module_from_spec(spec)
    saved = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved
    return module


def _wake(cfg: Config, record: dict[str, Any], ok: bool, outcome: str, detail: str | None,
          result: dict[str, Any] | None) -> None:
    """One wake notice after the audit line. Best effort: never changes the outcome."""
    verb = record.get("verb") if isinstance(record, dict) else None
    if not isinstance(verb, str):  # fix r2 S6: a tampered list/dict verb is not hashable
        return
    if ok and verb in WAKE_ON_SUCCESS:
        status, level = "approval", "ACT"
    elif not ok and verb in WAKE_ON_REFUSAL:
        status, level = "refused", "PROBLEM"
    else:
        return
    try:
        text = " ".join(_wake_parts(record, ok, outcome, detail, result))
        notify = cfg.notify
        if notify is None:
            path = (cfg.jobqueue or "").strip()
            if not path:
                return
            if not os.path.isfile(path):
                _warn("wake notice unavailable")
                return
            notify = _load_jobqueue(path).notify_webhook
        code = notify(
            job="workboard",
            status=status,
            summary=f"workboard {status}: {text}",
            # The canonical log holds the full masked record of this command.
            notify_file=str(cfg.audit_log),
            extra={"wake": True, "wake_lines": [f"WAKE {level} workboard {status} {text}"]},
        )
    except Exception:
        _warn("wake notice failed")
        return
    # Fix r2 S7: notify_webhook returns the HTTP status, or None when it could
    # not send. Anything but a 2xx is the same failure as an exception.
    if not isinstance(code, int) or isinstance(code, bool) or not 200 <= code <= 299:
        _warn("wake notice failed")


def _replay_fields(record: Any) -> dict[str, str]:
    """idempotency_key and requested_at survive into done/ (R2), validated."""
    mod = allowlist()
    out: dict[str, str] = {}
    if not isinstance(record, dict):
        return out
    key = record.get("idempotency_key")
    stamp = record.get("requested_at")
    if isinstance(key, str) and mod.IDEMPOTENCY_RE.fullmatch(key) and mod.parse_requested_at(stamp) is not None:
        out["idempotency_key"] = key
        out["requested_at"] = stamp
    return out


def _finish(
    cfg: Config,
    command_id: str,
    ok: bool,
    detail: str | None,
    result: dict[str, Any] | None,
    record: dict[str, Any],
    outcome: str | None = None,
) -> dict[str, Any]:
    finished = _iso(_now(cfg))
    if outcome == "unknown":
        body: dict[str, Any] = {"ok": False, "state": "unknown", "reason": detail or "error", "finished_at": finished}
    elif ok:
        body = {"ok": True, "result": result or {}, "finished_at": finished}
    else:
        body = {"ok": False, "reason": detail or "refused", "finished_at": finished}
    # R2: a retry with the same key inside the window finds this file.
    body.update(_replay_fields(record))
    done = cfg.commands_dir / "done" / f"{command_id}.json"
    if outcome is None:
        outcome = "ok" if ok else "refused"
        if ok and isinstance(result, dict) and result.get("outcome") == "adjusted":
            outcome = "adjusted"
    # Record the execution outcome even when publishing done/ fails.
    try:
        _audit(cfg, record, outcome, detail, command_id, result if ok else None)
    except Exception:
        _warn("audit step failed")
    published = False
    for _ in range(2):
        try:
            _atomic_json(done, body, shared=True)
        except OSError:
            continue
        published = True
        break
    if not published:
        _warn("done publish failed")
    try:
        _wake(cfg, record, ok, outcome, detail, result if ok else None)
    except Exception:
        _warn("wake notice failed")
    if published:
        processing = cfg.commands_dir / "processing" / f"{command_id}.json"
        try:
            processing.unlink()
        except OSError:
            pass
    return {"uuid": command_id, "ok": ok, "reason": detail, "result": result, "outcome": outcome}


def _handle(cfg: Config, claimed: Path) -> dict[str, Any]:
    command_id = claimed.stem
    try:
        loaded = json.loads(claimed.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return _finish(cfg, command_id, False, "invalid_command", None, {})
    if not isinstance(loaded, dict):
        return _finish(cfg, command_id, False, "invalid_command", None, {})
    mod = allowlist()
    # Re-validate with the runner's clock: an overage window that lapsed while
    # the file waited is refused here (until_past).
    checked = mod.validate_stored(loaded, now=_now(cfg))
    if not checked.get("ok"):
        return _finish(cfg, command_id, False, str(checked.get("reason") or "invalid_command"), None, loaded)
    record = checked["record"]
    if cfg.kill_switch.exists():
        return _finish(cfg, command_id, False, "kill_switch", None, record)
    spec = mod.VERBS[record["verb"]]
    board = _load_board(cfg)
    if board is None and spec.get("needs_board", True):
        return _finish(cfg, command_id, False, "board_unavailable", None, record)
    board = board or {"data": {}, "raw": {}}
    try:
        _ensure_on_board(record, board)
        stale = mod.check_preview(record, board.get("data"), _now(cfg))
        if stale:
            raise Refuse(stale)
        result = _dispatch(cfg, record, board, command_id)
    except Refuse as exc:
        return _finish(cfg, command_id, False, exc.reason, None, record)
    except Exception:
        # The side effect may or may not have happened. Say so (trap 15).
        return _finish(cfg, command_id, False, "error", None, record, outcome="unknown")
    return _finish(cfg, command_id, True, None, result, record)


def _claim(cfg: Config, path: Path) -> Path | None:
    processing = cfg.commands_dir / "processing"
    allowlist().ensure_shared_dir(processing)
    dest = processing / path.name
    try:
        os.rename(path, dest)
    except OSError:
        return None
    return dest


INGEST_CURSOR_NAME = ".audit-ingest.cursor"
INGEST_LOCK_NAME = ".ingest.lock"
INGEST_MAX_BYTES = 8 * 1048576


def _read_cursor(path: Path) -> tuple[int, int | None] | None:
    """(offset, inode) or None when the cursor is corrupt. Missing: (0, None)."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return 0, None
    except OSError:
        return None
    try:
        data = json.loads(os.read(fd, 4096))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    offset = data.get("offset") if isinstance(data, dict) else None
    ino = data.get("ino") if isinstance(data, dict) else None
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        return None
    return offset, ino if isinstance(ino, int) and not isinstance(ino, bool) else None


def _write_cursor(path: Path, offset: int, ino: int) -> bool:
    tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o660)
        try:
            os.fchmod(fd, 0o660)
            allowlist().write_all(fd, json.dumps({"offset": int(offset), "ino": int(ino)}).encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def _ingest_entry(raw: bytes) -> dict[str, Any] | None:
    """A sidecar mirror line as a canonical line: known keys, tokens, masked."""
    mod = allowlist()
    try:
        row = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return None
    if not isinstance(row, dict) or row.get("source") != "sidecar":
        return None
    entry: dict[str, Any] = {"source": "sidecar"}
    for key, limit in (("at", 40), ("uuid", 64), ("user", 64), ("verb", 40), ("outcome", 40),
                       ("preview_hash", 64), ("detail", 40)):
        value = _safe_token(row.get(key), limit)
        if value is not None:
            entry[key] = value
    args = _safe_args(row.get("args"))
    if args is not None:
        entry["args"] = args
    reason = mod.safe_reason(row.get("reason")) if isinstance(row.get("reason"), str) else None
    if reason is not None:
        entry["reason"] = reason
    try:
        masked = _secrets().mask_secrets(entry)
    except Exception:
        return None
    if not isinstance(masked, dict):
        return None
    return {k: masked[k] for k in mod.AUDIT_KEYS if k in masked}


def ingest_sidecar_audit(cfg: Config) -> int:
    """Copy new sidecar lines from the mirror into the canonical log (R6c).

    Delivery is at-least-once (fix r2 S2): the byte-offset cursor next to the mirror
    (inode + offset, atomic write) is written only after the lines are
    appended, and on a failed append only past the lines already appended. A
    kill between an append and the cursor write can ingest that batch again on
    the next run; it never skips a line. A shrunk or replaced mirror is read
    from the start. Runner lines are skipped: the runner already wrote them to
    the canonical log.

    One ingest at a time (fix r2 S3): an exclusive non-blocking flock on
    <mirror dir>/.ingest.lock is held for the whole ingest. If another ingest
    (the timer or the path-triggered runner) holds it, this returns 0 quietly.
    """
    if cfg.audit_mirror is None:
        return 0
    mirror = Path(cfg.audit_mirror)
    if not mirror.parent.is_dir():
        return 0
    try:
        with _flock(mirror.parent / INGEST_LOCK_NAME, blocking=False):
            return _ingest_locked(cfg, mirror)
    except Refuse:
        return 0  # another ingest holds the lock
    except OSError:
        _warn("audit ingest unavailable")
        return 0


def _ingest_locked(cfg: Config, mirror: Path) -> int:
    cursor_path = mirror.parent / INGEST_CURSOR_NAME
    try:
        fd = os.open(str(mirror), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return 0
    except OSError:
        _warn("audit ingest unavailable")
        return 0
    try:
        # Snapshot only bytes left by completed appends or an interrupted writer.
        fcntl.flock(fd, fcntl.LOCK_SH)
        st = os.fstat(fd)
        cursor = _read_cursor(cursor_path)
        if cursor is None:
            _warn("audit ingest cursor reset")
            cursor = (0, None)
        offset, ino = cursor
        if ino != st.st_ino or offset > st.st_size:
            offset = 0
        os.lseek(fd, offset, os.SEEK_SET)

        def read_batch() -> bytes:
            return os.read(fd, min(INGEST_MAX_BYTES, st.st_size - os.lseek(fd, 0, os.SEEK_CUR)))

        raw = read_batch()
        # Skip an oversized record only after finding its terminating newline.
        if len(raw) == INGEST_MAX_BYTES and b"\n" not in raw:
            position = offset + len(raw)
            while raw := read_batch():
                newline = raw.find(b"\n")
                if newline >= 0:
                    offset = position + newline + 1
                    os.lseek(fd, offset, os.SEEK_SET)
                    raw = read_batch()
                    break
                position += len(raw)
    except OSError:
        _warn("audit ingest unavailable")
        return 0
    finally:
        os.close(fd)
    end = raw.rfind(b"\n")
    chunks = raw[: end + 1].split(b"\n")[:-1]
    written = 0
    position = offset  # end of the last line already appended (or skipped)
    try:
        for chunk in chunks:
            entry = _ingest_entry(chunk)
            if entry is not None:
                try:
                    _append_line(cfg.audit_log, json.dumps(entry, sort_keys=True, separators=(",", ":")))
                except OSError:
                    _warn("audit ingest append failed")
                    break
                written += 1
            position += len(chunk) + 1
    finally:
        # Also on an interrupt: advance only past what was appended.
        if (position != cursor[0] or ino != st.st_ino) and not _write_cursor(cursor_path, position, st.st_ino):
            _warn("audit ingest cursor unwritable")
    return written


def _pending_order(path: Path) -> tuple[int, float, str]:
    """requested_at ascending, then name; a file without a good stamp goes last (R10)."""
    stamp = None
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
        try:
            data = json.loads(os.read(fd, 65536))
        finally:
            os.close(fd)
        if isinstance(data, dict):
            stamp = allowlist().parse_requested_at(data.get("requested_at"))
    except (OSError, ValueError):
        stamp = None
    return (0, stamp, path.name) if stamp is not None else (1, 0.0, path.name)


def _read_command(path: Path) -> dict[str, Any]:
    """Read a bounded command record, raising on unreadable or invalid data."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(65536 + 1)
    if len(raw) > 65536:
        raise ValueError("invalid_command")
    record = json.loads(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("invalid_command")
    return record


def _recover_processing(cfg: Config) -> None:
    """Finalize stranded commands without dispatching any of them."""
    processing = cfg.commands_dir / "processing"
    done = cfg.commands_dir / "done"
    for path in sorted(processing.glob("*.json")):
        if not path.is_file():
            continue
        if (done / path.name).is_file():
            try:
                path.unlink()
            except OSError:
                pass
            continue
        try:
            loaded = _read_command(path)
        except (OSError, ValueError, RecursionError):
            loaded = {}
        record = {
            **_replay_fields(loaded),
            "verb": _safe_token(loaded.get("verb"), 40) or "invalid",
            "user": _safe_token(loaded.get("user"), 64),
            "args": _safe_args(loaded.get("args")),
            "preview_hash": _safe_token(loaded.get("preview_hash"), 64),
        }
        _finish(cfg, path.stem, False, "runner_interrupted", None, record, outcome="unknown")


def process_pending(cfg: Config) -> list[dict[str, Any]]:
    """Recover stranded commands, then return one outcome per claimed pending file."""
    allowlist().ensure_shared_dir(cfg.commands_dir)
    try:
        with _flock(cfg.commands_dir / ".runner.lock", blocking=False):
            _recover_processing(cfg)
            ingest_sidecar_audit(cfg)
            pending = cfg.commands_dir / "pending"
            outcomes: list[dict[str, Any]] = []
            for path in sorted((p for p in pending.glob("*.json") if p.is_file()), key=_pending_order):
                claimed = _claim(cfg, path)
                if claimed is not None:
                    outcomes.append(_handle(cfg, claimed))
            return outcomes
    except Refuse:
        return []  # another runner holds the lock


def main(argv: list[str] | None = None) -> int:
    """No arguments: one pass over pending/ (the path unit). ``--ingest-only``:
    copy new sidecar audit lines and touch no command (the timer unit, fix r2 S3)."""
    import argparse

    parser = argparse.ArgumentParser(prog="runner.py", add_help=False)
    parser.add_argument("--ingest-only", action="store_true")
    args = parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    cfg = config_from_env()
    if args.ingest_only:
        ingest_sidecar_audit(cfg)
        return 0
    process_pending(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
