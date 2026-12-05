#!/usr/bin/env python3
"""overage_approval.py : the one overage-approval reader for every launch guard (WP-S2).

  overage_approval.py check <account>   exit 0 and print overage_approved=1 while approved,
                                         else exit 1 and print overage_approved=0 (exit 2: bad args)
  overage_approval.py cursor-gate       exit 3 (refuse the launch) unless Cursor overage is
                                         approved or a fresh pool reading is under 100%. A spent
                                         pool and an unknown reading (missing, stale, malformed)
                                         both refuse. Prints cursor_overage=approved|off|unknown.
  overage_approval.py codex-gate        exit 3 (refuse the launch) unless Codex overage is
                                         approved, the newest Codex rate-limit snapshot shows no
                                         spent window, or it shows no credits to spend. No readable
                                         snapshot refuses. Prints codex_overage=approved|off|unknown.

Used by ccprofile.py and ccguard.py (import, same directory), by codexjob and
cursorjob (the CLI) and by the Work page board (tools/workboard/accounts.py loads
this file by path), so the board and the guards make one decision (WT-14). Sarge 2026-12-03 9:36/9:39 AM PT: the launch guards read the
approval file the Work page runner writes, in place of a hard-coded date; max 12 h;
Claude profile 1 (Team) never.

The file is ~/claude-jobs/approvals/overage-<account>.json, written atomically by
tools/workboard/runner.py (_overage_payload + write_approval):

  {"account", "user", "at", "until", "duration_s", "reason"}   at/until: YYYY-MM-DDTHH:MM:SSZ

Approved only when ALL of these hold; anything else is a refusal (fail closed):
  - account is one of OVERAGE_ACCOUNTS; p1 (or anything else) never reads a file
  - the approvals directory and the file are ours, not symlinks, not group/world writable
  - the file is a regular file under 64 KiB with exactly the six keys above
  - account names this account; user looks like a Nextcloud user id
  - at and until parse; 0 < until - at <= 12 h and duration_s agrees within 1 s
  - at is not in the future (60 s clock skew); until is strictly in the future
  - until is at most 12 h from now

An approval never lifts the 5 h 98% or weekly 98% stops; the guards keep those.
Never prints the reason text or anything else from the file but the until stamp.
"""
from __future__ import annotations

import json
import math
import os
import re
import shlex
import stat
import sys
import time
from datetime import datetime, timezone

# Same set as sidecar/workboard_command.py OVERAGE_ACCOUNTS. p1 is not in it on purpose.
OVERAGE_ACCOUNTS = ("p2", "codex", "cursor")
NEVER_ACCOUNTS = ("p1",)
MAX_S = 12 * 3600
SKEW_S = 60
READ_CAP = 65536
KEYS = frozenset(("account", "user", "at", "until", "duration_s", "reason"))
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$")


def default_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "claude-jobs", "approvals")


def _stamp(value) -> float | None:
    if not isinstance(value, str) or STAMP_RE.fullmatch(value) is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _private(st) -> bool:
    return st.st_uid == os.getuid() and not (st.st_mode & 0o022)


def _read(directory: str, account: str) -> dict | str:
    """The parsed file, or a refusal reason string."""
    try:
        dst = os.lstat(directory)
    except OSError:
        return "no approvals dir"
    if not stat.S_ISDIR(dst.st_mode) or not _private(dst):
        return "approvals dir not private"
    path = os.path.join(directory, f"overage-{account}.json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return "no approval file"
    except OSError:
        return "approval file unreadable"
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or not _private(fst):
            return "approval file not private"
        if fst.st_size > READ_CAP:
            return "approval file too large"
        raw = os.read(fd, READ_CAP + 1)
    except OSError:
        return "approval file unreadable"
    finally:
        os.close(fd)
    if len(raw) > READ_CAP:
        return "approval file too large"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "approval file malformed"
    return data if isinstance(data, dict) else "approval file malformed"


def check(account, now: float | None = None, approvals_dir: str | None = None) -> tuple[bool, str, float | None]:
    """(approved, reason, until_epoch). Never raises; any error is a refusal."""
    try:
        return _check(account, time.time() if now is None else float(now),
                      default_dir() if approvals_dir is None else approvals_dir)
    except Exception as exc:  # fail closed on anything unexpected
        return False, f"approval check failed ({type(exc).__name__})", None


def _check(account, now: float, directory: str) -> tuple[bool, str, float | None]:
    if not isinstance(account, str) or account in NEVER_ACCOUNTS:
        return False, "never approved", None
    if account not in OVERAGE_ACCOUNTS:
        return False, "not an overage account", None
    data = _read(directory, account)
    if isinstance(data, str):
        return False, data, None
    if set(data) != KEYS:
        return False, "approval file has the wrong keys", None
    if data.get("account") != account:
        return False, "approval file names another account", None
    user = data.get("user")
    if not isinstance(user, str) or USER_RE.fullmatch(user) is None:
        return False, "approval file has no valid user", None
    at, until = _stamp(data.get("at")), _stamp(data.get("until"))
    if at is None or until is None:
        return False, "approval file has a bad at/until stamp", None
    dur = data.get("duration_s")
    if isinstance(dur, bool) or not isinstance(dur, int):
        return False, "approval file has a bad duration", None
    span = until - at
    if not (0 < span <= MAX_S) or abs(span - dur) > 1:
        return False, "approval longer than 12 h from its at stamp", None
    if at > now + SKEW_S:
        return False, "approval stamped in the future", None
    if until <= now:
        return False, "approval expired", None
    if until - now > MAX_S:
        return False, "approval more than 12 h away", None
    return True, "approved until " + data["until"], until


def cursor_pool_path() -> str:
    return os.path.join(os.path.expanduser("~"), "claude-jobs", "queue", "cursor-pool.json")


POOL_FRESH_S = 24 * 3600  # same freshness rule as jobqueue cursor_pool_block and the collector


def cursor_gate(now: float | None = None, approvals_dir: str | None = None,
                pool_path: str | None = None) -> tuple[bool, str, str]:
    """(launch_ok, state, reason). state: approved | off | unknown.

    A valid cursor approval allows. Otherwise only a fresh pool reading (under 24 h,
    not from the future, a finite number, not negative) below 100% allows. A reading at
    or above 100% refuses (state off). A missing, stale, malformed, bool, non-finite or
    negative reading refuses too (state unknown): fail closed (WP-S2 fix r1, gate F1;
    fix r2, gate F3).
    """
    now = time.time() if now is None else float(now)
    ok, why, _until = check("cursor", now=now, approvals_dir=approvals_dir)
    if ok:
        return True, "approved", why
    unknown = (False, "unknown", "cursor pool reading missing, stale or malformed; overage not approved: " + why)
    try:
        with open(pool_path or cursor_pool_path(), "rb") as fh:
            pool = json.loads(fh.read(READ_CAP))
        if not isinstance(pool, dict):
            return unknown
        pct, seen = pool.get("pct"), pool.get("as_of_epoch")
        if isinstance(pct, bool) or isinstance(seen, bool) or not isinstance(pct, (int, float)) \
                or not isinstance(seen, (int, float)) or not math.isfinite(pct) or not math.isfinite(seen) \
                or not (0 <= now - seen < POOL_FRESH_S) or not (0 <= pct):
            return unknown  # fix r2 (gate F3): a negative percentage is unknown too
    except Exception:
        return unknown
    if pct >= 100:
        return False, "off", f"cursor pool {pct:.0f}% (included pool spent); overage not approved: {why}"
    return True, "off", f"cursor pool {pct:.0f}%; " + why


CODEX_SCAN_FILES = 20              # newest rollout files looked at
CODEX_TAIL_BYTES = 256 * 1024      # first tail window of each file
CODEX_TAIL_CAP = 8 * 1024 * 1024   # the window doubles up to this; past it, no snapshot is unknown
CODEX_PCT_MAX = 1000               # a used_percent above this (or below 0) is a bad number


class _Unknown(Exception):
    """The Codex usage reading cannot be established."""


def codex_sessions_dir() -> str:
    base = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return os.path.join(base, "sessions")


def _rollouts(root: str, limit: int) -> list[str]:
    """Newest rollout-*.jsonl files under root by mtime. Symlinks are not followed."""
    found, stack = [], [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False) and e.name.startswith("rollout-") \
                            and e.name.endswith(".jsonl"):
                        found.append((e.stat(follow_symlinks=False).st_mtime, e.path))
        except OSError:
            continue
    found.sort(reverse=True)
    return [p for _m, p in found[:limit]]


def _tail_lines(path: str, nbytes: int = CODEX_TAIL_BYTES) -> tuple[list[bytes], bool]:
    """(lines in the last nbytes of path, whether the window reached byte 0).

    Reads one byte more than the window: the first line is dropped only when that
    byte is not a newline, so a whole line starting exactly at the window start is
    kept (fix r2, gate F2). Not a regular file: unknown (fail closed).
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Unknown("Codex rollout is not a regular file")
        start = max(0, st.st_size - nbytes)
        lead = 1 if start > 0 else 0
        os.lseek(fd, start - lead, os.SEEK_SET)
        chunks, left = [], st.st_size - start + lead
        while left > 0:
            b = os.read(fd, left)
            if not b:
                break
            chunks.append(b)
            left -= len(b)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    cut = lead and data[:1] != b"\n"
    lines = data[lead:].split(b"\n")
    if cut:
        lines = lines[1:]  # the first line is cut by the tail read
    return lines, start == 0


def _snapshot_in(lines: list[bytes]) -> dict | None:
    """The last Codex rate-limit snapshot in these lines, or None when there is none.

    Lines mentioning "rate_limits" that are not a payload.rate_limits snapshot are
    skipped; a snapshot line that does not parse raises _Unknown (fail closed).
    """
    for raw in reversed(lines):
        if b'"rate_limits"' not in raw:
            continue
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise _Unknown("Codex rate-limit snapshot malformed") from exc
        payload = obj.get("payload") if isinstance(obj, dict) else None
        if not isinstance(payload, dict) or "rate_limits" not in payload or payload["rate_limits"] is None:
            continue
        rl = payload["rate_limits"]
        if not isinstance(rl, dict):
            raise _Unknown("Codex rate-limit snapshot malformed")
        limit_id = rl.get("limit_id")
        if limit_id is not None and limit_id != "codex":
            continue
        return rl
    return None


def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _Unknown("Codex rate-limit snapshot has a bad number")
    return float(value)


def _codex_spent(rl: dict, now: float) -> tuple[list[str], bool]:
    """(spent window names, may_have_credits). Raises _Unknown on a bad shape."""
    spent, seen = [], 0
    for name in ("primary", "secondary"):
        w = rl.get(name)
        if w is None:
            continue
        if not isinstance(w, dict):
            raise _Unknown("Codex rate-limit window malformed")
        seen += 1
        pct, reset = _number(w.get("used_percent")), _number(w.get("resets_at"))
        if not (0 <= pct <= CODEX_PCT_MAX):  # fix r2 (gate F3): below 0 or nonsense high is unknown
            raise _Unknown("Codex rate-limit snapshot has a bad number")
        if pct >= 100 and reset > now:  # a window whose resets_at has passed counts as reset
            spent.append(name)
    if not seen:
        raise _Unknown("Codex rate-limit snapshot has no window")
    credits = rl.get("credits")
    if credits is None:
        return spent, True
    if not isinstance(credits, dict):
        raise _Unknown("Codex credits malformed")
    has = credits.get("has_credits")
    if has is not None and not isinstance(has, bool):
        raise _Unknown("Codex credits malformed")
    return spent, has is not False


def codex_reading(now: float, sessions_dir: str | None = None) -> tuple[list[str], bool]:
    root = sessions_dir or codex_sessions_dir()
    for path in _rollouts(root, CODEX_SCAN_FILES):
        # Fix r2 (gate F2): a rollout with no snapshot in its tail window is read again
        # with the window doubled, up to CODEX_TAIL_CAP. Only a file read to byte 0
        # with no snapshot (a fresh session) falls through to the next older file;
        # a file whose cap is hit first is unknown (fail closed). Each file costs at
        # most about 2 * CODEX_TAIL_CAP bytes of reads.
        nbytes = CODEX_TAIL_BYTES
        while True:
            try:
                lines, whole = _tail_lines(path, nbytes)
            except OSError as exc:
                raise _Unknown("Codex rollout unreadable") from exc
            rl = _snapshot_in(lines)
            if rl is not None:
                return _codex_spent(rl, now)
            if whole:
                break
            if nbytes >= CODEX_TAIL_CAP:
                raise _Unknown("no Codex rate-limit snapshot in the last 8 MiB of a rollout")
            nbytes = min(nbytes * 2, CODEX_TAIL_CAP)
    raise _Unknown("no Codex rate-limit snapshot")


def codex_gate(now: float | None = None, approvals_dir: str | None = None,
               sessions_dir: str | None = None) -> tuple[bool, str, str]:
    """(launch_ok, state, reason). state: approved | off | unknown. Never raises.

    A valid codex approval allows. Otherwise the newest Codex rate-limit snapshot
    decides: no spent window allows; a spent window (used_percent >= 100 and
    resets_at still ahead) with credits available or possibly available refuses,
    because the launch would spend credits; a spent window with has_credits false
    allows (the job ends paid_wait on the usage limit, nothing is billed). No
    readable snapshot refuses (fail closed). The reason never carries file contents
    or the credit balance.
    """
    try:
        now = time.time() if now is None else float(now)
        ok, why, _until = check("codex", now=now, approvals_dir=approvals_dir)
        if ok:
            return True, "approved", why
        try:
            spent, may_have_credits = codex_reading(now, sessions_dir)
        except _Unknown as exc:
            return False, "unknown", f"{exc}; overage not approved: {why}"
        if not spent:
            return True, "off", "no Codex usage window spent; " + why
        if not may_have_credits:
            return True, "off", "Codex " + "+".join(spent) + " window spent, no credits to spend; " + why
        return False, "off", ("Codex " + "+".join(spent) + " window spent, a launch would spend credits; "
                              "overage not approved: " + why)
    except Exception as exc:  # fail closed on anything unexpected
        return False, "unknown", f"codex gate failed ({type(exc).__name__})"


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    for verb, gate in (("cursor-gate", cursor_gate), ("codex-gate", codex_gate)):
        if a == [verb]:
            ok, state, why = gate()
            tag = verb.split("-")[0]
            print(f"{tag}_overage=" + state)
            print(f"{tag}_overage_reason=" + shlex.quote(why[:200]))
            return 0 if ok else 3
    if len(a) != 2 or a[0] != "check":
        print("usage: overage_approval.py check <account> | cursor-gate | codex-gate", file=sys.stderr)
        return 2
    ok, why, until = check(a[1])
    print(f"overage_approved={1 if ok else 0}")
    if ok and until is not None:
        print("overage_until=" + datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    else:
        print("overage_reason=" + shlex.quote(why[:120]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
