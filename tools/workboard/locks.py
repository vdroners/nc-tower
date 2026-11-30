"""
Work board slot lock reader.

Lock file formats (in the jobs dir, default ~/claude-jobs):
- Slot 1: .lock
- Slot N>=2: .lock.sN
Each slot file holds one line: a pid (e.g., "2459836").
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
    except (PermissionError, OverflowError, ValueError, OSError):
        return False
    return True


# Regex for validating builder and job names
NAME_PATTERN = re.compile(r'^[A-Za-z0-9._:+-]+$')


def _parse_name_file(name_path: Path) -> tuple[Optional[str], Optional[str]]:
    """Parse a .name file, returning (builder, job)."""
    try:
        with open(name_path, 'rb') as f:
            content = f.read(4096)
        # Decode with error replacement, then take first line
        decoded = content.decode('utf-8', errors='replace')
        first_line = decoded.splitlines()[0].strip() if decoded else ''
    except OSError:
        return None, None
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
    return builder, job


def _read_worktree(dir_path: Path) -> Optional[str]:
    """Read a .dir file, capped at 200 chars."""
    try:
        content = dir_path.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not content:
        return None
    return content[:200]


def read_slots(jobs_dir: str, alive: Callable[[Optional[int]], bool] = pid_alive) -> list[dict]:
    """
    Read slot lock files from jobs_dir.
    Returns list of dicts: slot, pid, builder, job, worktree, alive, orphaned.
    Sorted by slot number.
    """
    path = Path(jobs_dir)
    if not path.is_dir():
        return []

    slots = []
    # Find all .lock and .lock.sN files
    for lock_file in path.glob('.lock*'):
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

        # Read pid from lock file (max 4096 bytes, first line)
        pid = None
        try:
            with open(lock_file, 'rb') as f:
                content = f.read(4096)
                first_line = content.decode('utf-8', errors='replace').splitlines()[0].strip() if content else ''
                # Check if it's a valid ASCII digit (0-9) before int conversion
                if first_line and all(c in '0123456789' for c in first_line):
                    pid = int(first_line)
                    if not (1 <= pid <= 2**31 - 1):
                        pid = None
        except OSError:
            pass
        is_alive = False
        try:
            is_alive = alive(pid)
        except Exception:
            is_alive = False

        # Read .name file
        name_file = path / f'.lock.s{slot}.name' if slot > 1 else path / '.lock.name'
        builder, job = _parse_name_file(name_file)
        # Cap job at 200 chars
        if job and len(job) > 200:
            job = job[:200]

        # Read .dir file
        dir_file = path / f'.lock.s{slot}.dir' if slot > 1 else path / '.lock.dir'
        worktree = _read_worktree(dir_file)

        is_alive = alive(pid)
        orphaned = pid is not None and not is_alive

        slots.append({
            'slot': slot,
            'pid': pid,
            'builder': builder,
            'job': job,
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


def builder_count(slots: list[dict], claw_jobs: list[str]) -> int:
    """
    Count alive slots + number of claw jobs.
    """
    alive_slots = sum(1 for s in slots if s.get('alive', False))
    return alive_slots + len(claw_jobs)