#!/usr/bin/env python3
"""Host runner for the work-board command queue.

One pass over pending/*.json. Each file is claimed, re-validated with the
sidecar allowlist, checked against the current board, the kill switch, and
(for C3 and stop) the armed probe, then handled by one fixed function.

Free text is stored and audited. It is never placed on a shell command line.
subprocess is list-form only. This module does not deploy, merge, or push.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

import stage

DEFAULT_COMMANDS_DIR = "/media/4TB/ops/workboard/commands"
DEFAULT_BOARD_PATH = "/media/4TB/ops/state/workboard.json"
DEFAULT_ARMED_SCRIPT = "/media/4TB/nc-gcs/scripts/assert-safe-to-rebuild.sh"
DEFAULT_FU_RUNNER = "/home/vdroners/.local/bin/fu-queue-run"
DEFAULT_WORKSTAGE = "/home/vdroners/.local/bin/workstage"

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
    fu_stop: Path
    fu_lock: Path
    queue_dir: Path
    needs_sarge: Path
    needs_lock: Path
    answers_log: Path
    acks_path: Path
    approvals_log: Path
    workstage: str
    fu_runner: str
    systemd_run: str
    reviews_dir: Path
    grades_dir: Path
    merged_dir: Path
    proc_root: Path
    armed_script: str = DEFAULT_ARMED_SCRIPT
    armed_timeout: float = 20.0
    launcher: Callable[[list[str]], int] | None = None
    argv_runner: Callable[[list[str]], int] | None = None
    kill: Callable[[int, int], None] | None = None
    alive: Callable[[int | None], bool] | None = None
    armed_check: Callable[[Any], tuple[bool, str]] | None = None
    now: Callable[[], float] | None = None


def config_from_env(env: dict[str, str] | None = None, home: str | Path | None = None) -> Config:
    env = os.environ if env is None else env
    home_path = Path(home or env.get("HOME") or str(Path.home()))
    jobs = Path(env.get("WORKBOARD_JOBS_DIR", str(home_path / "claude-jobs")))
    return Config(
        commands_dir=Path(env.get("WORKBOARD_COMMANDS_DIR", DEFAULT_COMMANDS_DIR)),
        board_path=Path(env.get("WORKBOARD_BOARD_PATH", DEFAULT_BOARD_PATH)),
        jobs_dir=jobs,
        audit_log=Path(env.get("WORKBOARD_AUDIT_LOG", str(jobs / "workboard-audit.log"))),
        kill_switch=jobs / ".workboard-controls.off",
        fu_stop=jobs / ".fu-queue.stop",
        fu_lock=jobs / ".fu-queue.lock",
        queue_dir=jobs / "queue",
        needs_sarge=jobs / "needs-sarge.jsonl",
        needs_lock=jobs / ".needs-sarge.lock",
        answers_log=jobs / "sarge-answers.log",
        acks_path=jobs / "workboard-acks.json",
        approvals_log=jobs / "workboard-approvals.log",
        workstage=env.get("WORKBOARD_WORKSTAGE", DEFAULT_WORKSTAGE),
        fu_runner=env.get("WORKBOARD_FU_RUNNER", DEFAULT_FU_RUNNER),
        systemd_run=env.get("WORKBOARD_SYSTEMD_RUN", "systemd-run"),
        reviews_dir=Path(env.get("WORKBOARD_REVIEWS_DIR", str(jobs / "reviews"))),
        grades_dir=Path(env.get("WORKBOARD_GRADES_DIR", str(jobs / "grades"))),
        merged_dir=Path(env.get("WORKBOARD_MERGED_DIR", str(jobs / "merged"))),
        proc_root=Path(env.get("WORKBOARD_PROC_ROOT", "/proc")),
        armed_script=env.get("WORKBOARD_ARMED_SCRIPT", DEFAULT_ARMED_SCRIPT),
        armed_timeout=float(env.get("WORKBOARD_ARMED_TIMEOUT", "20")),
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


def _atomic_json(final: Path, payload: dict[str, Any]) -> None:
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = final.parent.parent / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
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


def _append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (line if line.endswith("\n") else line + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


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
        import fcntl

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
                import fcntl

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
    queues = _by_id(_dicts(board, "queues"))
    needs = _by_id(_dicts(board, "needs_sarge"))
    rows = _queue_rows(board)
    if verb in {"ack_problem", "mark_grade", "stop_job", "requeue_findings", "approve_deploy"}:
        if args["item"] not in items and args["item"] not in rows:
            raise Refuse("stale_board")
    elif verb in {"fu_queue_pause", "fu_queue_resume"}:
        if args["queue"] not in queues:
            raise Refuse("stale_board")
    elif verb == "reorder_queue":
        if args["queue"] not in queues:
            raise Refuse("stale_board")
        for row_id in args["order"]:
            if row_id not in rows and row_id not in items:
                raise Refuse("stale_board")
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


def _resume_argv(cfg: Config, manifest: Path, epoch: float) -> list[str]:
    ts = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%d%H%M%S")
    if not ts.isdigit():
        raise Refuse("bad_argv")
    return [
        cfg.systemd_run,
        "--user",
        f"--unit=fu-queue-{ts}",
        cfg.fu_runner,
        str(manifest),
    ]


def _do_pause(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    cfg.fu_stop.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(cfg.fu_stop), os.O_WRONLY | os.O_CREAT, 0o644)
    os.close(fd)
    return {"paused": True, "queue": record["args"]["queue"]}


def _do_resume(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    manifest = _manifest_path(cfg, record["args"]["queue"])
    payload = _read_manifest(manifest)
    waiting = [row for row in payload["rows"] if isinstance(row, dict) and not _row_started(row)]
    # Non-blocking flock: a live runner holding the lock refuses the resume.
    with _flock(cfg.fu_lock, blocking=False):
        existed = cfg.fu_stop.exists()
        if existed:
            cfg.fu_stop.unlink()
        argv = _resume_argv(cfg, manifest, _now(cfg))
        try:
            pid = _launch(cfg, argv)
        except Exception:
            if existed:
                fd = os.open(str(cfg.fu_stop), os.O_WRONLY | os.O_CREAT, 0o644)
                os.close(fd)
            raise Refuse("launch_failed")
    first = waiting[0].get("id") if waiting else None
    return {"pid": pid, "waiting": len(waiting), "first": first if isinstance(first, str) else None}


def _do_reorder(cfg: Config, record: dict[str, Any], _board: dict[str, Any]) -> dict[str, Any]:
    path = _manifest_path(cfg, record["args"]["queue"])
    order = list(record["args"]["order"])
    with _flock(cfg.fu_lock, blocking=True):
        payload = _read_manifest(path)
        rows = [row for row in payload["rows"] if isinstance(row, dict) and isinstance(row.get("id"), str)]
        started = [row for row in rows if _row_started(row)]
        waiting = [row for row in rows if not _row_started(row)]
        started_ids = {row["id"] for row in started}
        waiting_ids = [row["id"] for row in waiting]
        if any(row_id in started_ids for row_id in order):
            raise Refuse("row_started")
        if set(order) != set(waiting_ids) or len(order) != len(waiting_ids):
            raise Refuse("row_set_differs")
        by_id = {row["id"]: row for row in waiting}
        payload["rows"] = started + [by_id[row_id] for row_id in order]
        _write_manifest(path, payload)
    return {"queue": record["args"]["queue"], "order": order}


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


def _verdict_ok(path: Path) -> bool:
    import re

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if len(text) > 65536:
        text = text[:65536]
    return re.search(r"(?m)^VERDICT:\s*(PASS|PASS WITH NOTES)\s*$", text) is not None


def _merged_on_file(cfg: Config, item: str, board: dict[str, Any]) -> bool:
    if not cfg.merged_dir.is_dir():
        return False
    try:
        names = {path.name for path in cfg.merged_dir.iterdir() if path.is_file()}
    except OSError:
        return False
    item_row = _by_id(_dicts(board, "items")).get(item, {})
    branch = item_row.get("branch")
    for value in (item, branch if isinstance(branch, str) else None):
        filename = stage.merged_filename(value) if isinstance(value, str) else None
        if filename and filename in names:
            return True
    return False


def _do_approve(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
    item = record["args"]["item"]
    version = record["args"]["version"]
    review = _latest_file(cfg.reviews_dir, item)
    if review is None or not _verdict_ok(review):
        raise Refuse("verdict_not_pass")
    if not _merged_on_file(cfg, item, board):
        raise Refuse("not_merged")
    line = f"approved-deploy {item} {version} {record['user']} {_iso(_now(cfg))}"
    _append_line(cfg.approvals_log, line)
    return {"item": item, "version": version, "approved": True}


_ACTIONS = {
    "ack_problem": _do_ack,
    "fu_queue_pause": _do_pause,
    "fu_queue_resume": _do_resume,
    "reorder_queue": _do_reorder,
    "mark_grade": _do_grade,
    "answer_needs_sarge": _do_answer,
    "requeue_findings": _do_requeue,
    "move_builder": _do_move,
    "approve_deploy": _do_approve,
}


def _dispatch(cfg: Config, record: dict[str, Any], board: dict[str, Any]) -> dict[str, Any]:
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
    action = _ACTIONS.get(verb)
    if action is None:
        raise Refuse("unknown_verb")
    return action(cfg, record, board)


def _audit(cfg: Config, record: dict[str, Any], outcome: str, detail: str | None) -> None:
    payload = {
        "user": record.get("user"),
        "verb": record.get("verb"),
        "args": record.get("args"),
        "outcome": outcome,
        "reason": record.get("reason") if record.get("reason") else detail,
        "detail": detail,
        "note": record.get("note"),
        "confirm_text": record.get("confirm_text"),
        "at": _iso(_now(cfg)),
    }
    try:
        masked = _secrets().mask_secrets(payload)
    except Exception:
        masked = {"user": record.get("user"), "verb": record.get("verb"), "outcome": outcome, "reason": detail}
    if not isinstance(masked, dict):
        masked = {"outcome": outcome, "reason": detail}
    try:
        _append_line(cfg.audit_log, json.dumps(masked, sort_keys=True, separators=(",", ":")))
    except OSError:
        return


def _finish(
    cfg: Config,
    command_id: str,
    ok: bool,
    detail: str | None,
    result: dict[str, Any] | None,
    record: dict[str, Any],
) -> dict[str, Any]:
    finished = _iso(_now(cfg))
    if ok:
        body: dict[str, Any] = {"ok": True, "result": result or {}, "finished_at": finished}
    else:
        body = {"ok": False, "reason": detail or "refused", "finished_at": finished}
    done = cfg.commands_dir / "done" / f"{command_id}.json"
    _atomic_json(done, body)
    _audit(cfg, record, "ok" if ok else "refused", detail)
    processing = cfg.commands_dir / "processing" / f"{command_id}.json"
    try:
        processing.unlink()
    except OSError:
        pass
    return {"uuid": command_id, "ok": ok, "reason": detail, "result": result}


def _handle(cfg: Config, claimed: Path) -> dict[str, Any]:
    command_id = claimed.stem
    try:
        loaded = json.loads(claimed.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return _finish(cfg, command_id, False, "invalid_command", None, {})
    if not isinstance(loaded, dict):
        return _finish(cfg, command_id, False, "invalid_command", None, {})
    checked = allowlist().validate_stored(loaded)
    if not checked.get("ok"):
        return _finish(cfg, command_id, False, str(checked.get("reason") or "invalid_command"), None, loaded)
    record = checked["record"]
    if cfg.kill_switch.exists():
        return _finish(cfg, command_id, False, "kill_switch", None, record)
    board = _load_board(cfg)
    if board is None:
        return _finish(cfg, command_id, False, "board_unavailable", None, record)
    try:
        _ensure_on_board(record, board)
        result = _dispatch(cfg, record, board)
    except Refuse as exc:
        return _finish(cfg, command_id, False, exc.reason, None, record)
    except Exception:
        return _finish(cfg, command_id, False, "error", None, record)
    return _finish(cfg, command_id, True, None, result, record)


def _claim(cfg: Config, path: Path) -> Path | None:
    processing = cfg.commands_dir / "processing"
    processing.mkdir(parents=True, exist_ok=True)
    dest = processing / path.name
    try:
        os.rename(path, dest)
    except OSError:
        return None
    return dest


def process_pending(cfg: Config) -> list[dict[str, Any]]:
    """Claim each pending file once and finish it. Returns one outcome per file."""
    pending = cfg.commands_dir / "pending"
    if not pending.is_dir():
        return []
    outcomes: list[dict[str, Any]] = []
    for path in sorted(p for p in pending.glob("*.json") if p.is_file()):
        claimed = _claim(cfg, path)
        if claimed is None:
            continue
        outcomes.append(_handle(cfg, claimed))
    return outcomes


def main(argv: list[str] | None = None) -> int:
    del argv
    process_pending(config_from_env())
    return 0


if __name__ == "__main__":
    sys.exit(main())
