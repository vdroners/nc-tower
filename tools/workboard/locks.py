"""
Work board slot lock reader.

Lock file formats (in the jobs dir, default ~/claude-jobs):
- Slot 1: .lock
- Slot N>=2: .lock.sN
Each slot file holds one line: a pid (e.g., "2459836"); only the first line
is read (binary, capped at 4096 bytes, utf-8 with errors="replace"), and it
must be 1-10 ASCII digits within [1, 2**31 - 1] or the pid is None.
Sibling files:
- <slot>.name holds "builder:jobname" (e.g., "grok:revc2-grok-wb-a1-scrub",
  "claude:x", "cursor:x"; no colon -> builder None, job = whole line)
- <slot>.dir holds the worktree path
- .lock.select is NOT a slot (ignore it and any *.name/*.dir/other suffix)
Empty or non-numeric slot file -> pid None.

OpenClaw lock: ~/claw-jobs/.lock is an flock file (empty).
Running claw jobs are processes whose argv contains "clawjob" and "--name <job>"
(also "--name=<job>").
"""

import os
import fcntl
import re
from pathlib import Path
from typing import Callable, Iterable, Optional


def pid_alive(pid: Optional[int]) -> bool:
    """Check if a process is alive using os.kill(pid, 0)."""
    if pid is None or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # EPERM: the process exists but belongs to another user
    except (OverflowError, ValueError, OSError):
        return False
    return True


# Regex for validating builder and job names
NAME_PATTERN = re.compile(r'^[A-Za-z0-9._:+-]+$')

# Slot files are read in binary and capped: first line only, <= 4096 bytes.
_READ_CAP = 4096
# A pid line must be 1-10 ASCII digits within [1, 2**31 - 1]; else None.
_PID_LINE_RE = re.compile(r'^[0-9]{1,10}$')
_MAX_PID = 2**31 - 1


def _read_first_line(file_path: Path) -> str:
    """Read a file in binary (<= 4096 bytes), return the first line stripped.

    Decodes utf-8 with errors="replace"; never raises (OSError -> '').
    """
    try:
        with open(file_path, 'rb') as f:
            content = f.read(_READ_CAP)
    except OSError:
        return ''
    lines = content.decode('utf-8', errors='replace').splitlines()
    return lines[0].strip() if lines else ''


def _parse_pid_line(line: str) -> Optional[int]:
    """Return the pid in a lock-file first line, or None."""
    if line and _PID_LINE_RE.match(line):
        pid = int(line)
        if 1 <= pid <= _MAX_PID:
            return pid
    return None


def _parse_name_file(name_path: Path) -> tuple[Optional[str], Optional[str]]:
    """Parse a .name file, returning (builder, job)."""
    first_line = _read_first_line(name_path)
    if not first_line:
        return None, None
    if ':' in first_line:
        builder, job = first_line.split(':', 1)
        builder = builder.strip()
        job = job.strip()
    else:
        builder = None
        job = first_line
    # Validate builder and job
    if builder and not NAME_PATTERN.match(builder):
        builder = None
    # For job, strip replacement characters from decode errors
    if job:
        job = job.replace(chr(0xfffd), '')
        # Only validate if it's not empty after stripping
        if job and not NAME_PATTERN.match(job):
            job = None
    return builder or None, job or None  # empty parts are None, never ""


def _read_worktree(dir_path: Path) -> Optional[str]:
    """Read a .dir file (first line only, <= 4096 bytes), capped at 200 chars."""
    first_line = _read_first_line(dir_path)
    if not first_line:
        return None
    return first_line[:200]


def read_slots(jobs_dir: str, alive: Callable[[Optional[int]], bool] = pid_alive) -> list[dict]:
    """
    Read slot lock files from jobs_dir.
    Returns list of dicts: slot, pid, builder, job, worktree, alive, orphaned.
    Sorted by slot number. Never raises: a bad file only blanks its field.
    """
    path = Path(jobs_dir)
    if not path.is_dir():
        return []

    slots = []
    # Find all .lock and .lock.sN files (a PermissionError here must not raise)
    try:
        lock_files = list(path.glob('.lock*'))
    except OSError:
        return []
    for lock_file in lock_files:
        name = lock_file.name
        if name == '.lock':
            slot = 1
        elif name.startswith('.lock.s'):
            try:
                slot = int(name[7:])
            except ValueError:
                continue
        else:
            continue  # .lock.select and other suffixes ignored

        # Read pid from lock file (binary, max 4096 bytes, first line)
        pid = _parse_pid_line(_read_first_line(lock_file))
        try:
            is_alive = alive(pid)
        except Exception:
            is_alive = False

        # Read .name file
        name_file = lock_file.with_name(name + '.name')
        builder, job = _parse_name_file(name_file)
        profile = None
        if builder in {"claude", "cc", "ccjob"} and job:
            prefix, separator, item = job.partition(":")
            if prefix in {"p1", "p2"} and separator and item:
                profile, job = prefix, item
        try:
            started_at = lock_file.stat().st_mtime
        except OSError:
            started_at = None
        # Cap job at 200 chars
        if job and len(job) > 200:
            job = job[:200]

        # Read .dir file
        dir_file = lock_file.with_name(name + '.dir')
        worktree = _read_worktree(dir_file)

        orphaned = pid is not None and not is_alive

        slots.append({
            'slot': slot,
            'pid': pid,
            'builder': builder,
            'job': job,
            'profile': profile,
            'started_at': started_at,
            'worktree': worktree,
            'alive': is_alive,
            'orphaned': orphaned,
        })

    # Sort by slot number
    slots.sort(key=lambda s: s['slot'])
    return slots


def claw_lock_held(path: str) -> Optional[bool]:
    """
    Check if an OpenClaw flock lock is held.
    Returns True if held (BlockingIOError/OSError on flock),
    False if free (acquired and released immediately),
    None if file missing.
    """
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    except OSError:
        return None

    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            return True
        else:
            return False
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def running_claw_jobs(cmdlines: Optional[Iterable[list[str]]] = None) -> list[str]:
    """
    Get running OpenClaw job names from /proc/[0-9]*/cmdline or injected cmdlines.
    Returns sorted unique job names from argv lists containing 'clawjob' and '--name <job>'.
    """
    if cmdlines is None:
        cmdlines = []
        proc_dir = Path('/proc')
        for entry in proc_dir.iterdir():
            if not entry.name.isdigit():
                continue
            cmdline_file = entry / 'cmdline'
            try:
                data = cmdline_file.read_bytes()
            except OSError:
                continue
            if not data:
                continue
            argv = data.split(b'\x00')
            argv = [a.decode('utf-8', errors='ignore') for a in argv if a]
            cmdlines.append(argv)

    jobs = set()
    for argv in cmdlines:
        # Check if this is a clawjob process
        has_clawjob = any(Path(arg).name == 'clawjob' for arg in argv)
        if not has_clawjob:
            continue

        # Find --name value
        i = 0
        while i < len(argv):
            arg = argv[i]
            if arg == '--name' and i + 1 < len(argv):
                name = argv[i + 1]
                if NAME_PATTERN.match(name):
                    jobs.add(name)
                break
            elif arg.startswith('--name='):
                name = arg[7:]
                if NAME_PATTERN.match(name):
                    jobs.add(name)
                break
            i += 1

    return sorted(jobs)


def slot_kind(slot: dict) -> str:
    job = slot.get("job") or ""
    if slot.get("builder") in {"claw", "openclaw", "freetier"}:
        return "free_lanes_running"
    if job.startswith(("chain-", "mergetest-", "merge-test-")):
        return "merge_tests"
    if re.match(r"^(?:rev(?:c[0-9]*)?|gate|cg)-", job) or re.search(r"-composer-g[0-9]+$", job):
        return "reviews"
    return "builders_used"


def builder_count(slots: list[dict], claw_jobs: list[str]) -> int:
    free_jobs = set(claw_jobs)
    return sum(slot.get("job") not in free_jobs and slot_kind(slot) == "builders_used"
               for slot in slots if slot.get("alive"))


def slot_summary(slots: list[dict], claw_jobs: list[str], maximum: int) -> dict:
    running = [slot for slot in slots if slot.get("alive")]
    free_jobs = set(claw_jobs)
    free_jobs.update(slot["job"] for slot in running
                     if slot_kind(slot) == "free_lanes_running" and slot.get("job"))
    reviews = sum(slot_kind(slot) == "reviews" and slot.get("job") not in free_jobs for slot in running)
    merges = sum(slot_kind(slot) == "merge_tests" and slot.get("job") not in free_jobs for slot in running)
    builders = builder_count(running, claw_jobs)
    return {
        "used": builders, "max": maximum, "builders_used": builders, "builders_max": maximum,
        "reviews": reviews, "merge_tests": merges, "free_lanes_running": len(free_jobs),
        "paid_slots_used": builders + reviews + merges,
    }
