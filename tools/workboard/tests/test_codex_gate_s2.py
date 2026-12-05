"""WP-S2 fix r1 (gate F2): a Codex launch that would spend credits needs a Work page approval.

The signal is the newest Codex rate-limit snapshot in ~/.codex/sessions rollout files.
codexjob asks `overage_approval.py codex-gate` BEFORE its priority hook, pregate, lock,
log, tmux window or any file write. Every test runs in a temp HOME with stub codex, tmux
and jobadvance.py that record any call; nothing under the real home is read or written.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCHER = HERE.parent / "launcher"
READER = LAUNCHER / "overage_approval.py"
CODEXJOB = LAUNCHER / "codexjob"
# A made-up balance. It must never appear in any gate or launcher output.
FAKE_BALANCE = "987.65"
ABSENT = object()


def _tmpdir(prefix: str) -> str:
    # Left in place on purpose (KNOWN-TRAPS 33: never rm -rf under /tmp).
    d = tempfile.mkdtemp(prefix=f"wp-s2r1-{prefix}-")
    os.chmod(d, 0o700)
    return d


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def approval_body(account, at, until, **override):
    body = {"account": account, "user": "admin", "at": _stamp(at), "until": _stamp(until),
            "duration_s": int(until - at), "reason": "test"}
    body.update(override)
    return json.dumps(body)


def window(pct, reset_in, now, minutes=300):
    reset = now + reset_in
    return {"used_percent": pct, "window_minutes": minutes,
            "resets_at": int(reset) if math.isfinite(reset) else reset}


def snapshot_line(now, primary=(0.0, 3600), secondary=(10.0, 6 * 86400), credits=ABSENT,
                  limit_id="codex", raw_rl=ABSENT):
    if raw_rl is not ABSENT:
        rl = raw_rl
    else:
        rl = {"limit_id": limit_id, "limit_name": None,
              "primary": None if primary is None else window(primary[0], primary[1], now),
              "secondary": None if secondary is None else window(secondary[0], secondary[1], now, 10080),
              "credits": ({"has_credits": True, "unlimited": False, "balance": FAKE_BALANCE}
                          if credits is ABSENT else credits),
              "plan_type": "plus"}
        if limit_id is ABSENT:
            del rl["limit_id"]
        if credits == "drop":
            del rl["credits"]
    return json.dumps({"timestamp": _stamp(now), "type": "event_msg",
                       "payload": {"type": "token_count", "info": None, "rate_limits": rl}})


def write_rollout(home, lines, name="rollout-2026-12-05T01-00-00-a.jsonl", mtime=None):
    d = os.path.join(home, ".codex", "sessions", "2026", "12", "05")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"type": "session_meta", "payload": {"id": "x"}}\n')
        for line in lines:
            fh.write(line + "\n")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


TAIL = 256 * 1024  # the first tail window of the reader (old fixed window)
CAP = 8 * 1024 * 1024  # the widened window's hard cap


def pad_line(size):
    """One JSONL tool-output record of exactly `size` bytes, newline excluded."""
    head, tail = '{"type": "response_item", "payload": {"text": "', '"}}'
    return head + "y" * (size - len(head) - len(tail)) + tail


def write_raw_rollout(home, name, body, mtime):
    d = os.path.join(home, ".codex", "sessions", "2026", "12", "05")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    with open(path, "wb") as fh:
        fh.write(body)
    os.utime(path, (mtime, mtime))
    return path


def snapshot_at(line, from_eof, before=b'{"type": "session_meta", "payload": {"id": "x"}}\n'):
    """A rollout body whose `line` (one snapshot) starts exactly `from_eof` bytes before EOF.

    The bytes after it are whole JSONL records of at most 64 KiB each.
    """
    after = from_eof - len(line) - 1
    n_full, rem = divmod(after, 65536)
    sizes = [65536] * n_full
    if rem:
        if rem < 100:
            sizes[-1] -= 100
            rem += 100
        sizes.append(rem)
    pads = [pad_line(size - 1).encode() + b"\n" for size in sizes]
    body = before + line.encode() + b"\n" + b"".join(pads)
    assert len(body) - len(before) == from_eof
    return body


def make_home(approvals=None, lines=None):
    """approvals: {filename: raw text}; lines: rollout lines or None for no rollout."""
    home = _tmpdir("home")
    appr = os.path.join(home, "claude-jobs", "approvals")
    os.makedirs(appr, mode=0o700)
    for fname, raw in (approvals or {}).items():
        path = os.path.join(appr, fname)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw)
        os.chmod(path, 0o600)
    if lines is not None:
        write_rollout(home, lines)
    return home


def spent(now):
    return [snapshot_line(now, secondary=(100.0, 3 * 86400))]


def approval_cases(now):
    """(name, approvals) that must NOT approve codex. Each with a spent window."""
    a, u = now - 60, now + 3600
    return [
        ("no_approval", {}),
        ("malformed", {"overage-codex.json": "{oops"}),
        ("empty", {"overage-codex.json": ""}),
        ("expired", {"overage-codex.json": approval_body("codex", now - 7200, now - 1)}),
        ("names_p2", {"overage-codex.json": approval_body("p2", a, u)}),
        ("names_cursor", {"overage-codex.json": approval_body("cursor", a, u)}),
        ("only_p2_file", {"overage-p2.json": approval_body("p2", a, u)}),
        ("only_cursor_file", {"overage-cursor.json": approval_body("cursor", a, u)}),
        ("overlong", {"overage-codex.json": approval_body("codex", now - 60, now + 13 * 3600)}),
        ("oversize", {"overage-codex.json": approval_body("codex", a, u, reason="x" * 70000)}),
    ]


def run_reader(home, *args, extra_env=None):
    env = {"HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    env.update(extra_env or {})
    return subprocess.run([sys.executable, str(READER), *args], capture_output=True, text=True,
                          env=env, timeout=30)


class CodexGateCliTest(unittest.TestCase):
    def assertGate(self, r, rc, state):
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        self.assertIn(f"codex_overage={state}\n", r.stdout)
        self.assertNotIn(FAKE_BALANCE, r.stdout + r.stderr)
        for line in r.stdout.splitlines():
            self.assertTrue(line.startswith(("codex_overage=", "codex_overage_reason=")), line)

    def test_spent_window_refuses_without_a_valid_codex_approval(self):
        now = time.time()
        for name, approvals in approval_cases(now):
            with self.subTest(name):
                self.assertGate(run_reader(make_home(approvals, spent(now)), "codex-gate"), 3, "off")

    def test_primary_window_spent_also_refuses(self):
        now = time.time()
        home = make_home({}, [snapshot_line(now, primary=(100.0, 1800))])
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_unknown_reading_refuses(self):
        now = time.time()
        deep = '{"payload": {"rate_limits": ' + "[" * 5000 + "]" * 5000 + "}}"
        cases = [
            ("no_rollout", None),
            ("no_snapshot_lines", ['{"type": "event_msg", "payload": {"type": "agent_message"}}']),
            ("malformed_line", ['{"type": "event_msg", "payload": {"rate_limits": {"primary": ']),
            ("deep_nesting", [deep]),
            ("rate_limits_not_object", [snapshot_line(now, raw_rl=[1, 2])]),
            ("nan_pct", [snapshot_line(now, secondary=(float("nan"), 3600))]),
            ("inf_reset", [snapshot_line(now, secondary=(10.0, float("inf")))]),
            ("bool_pct", [snapshot_line(now, raw_rl={"primary": {"used_percent": True, "resets_at": int(now)}})]),
            ("string_reset", [snapshot_line(now, raw_rl={"primary": {"used_percent": 5, "resets_at": "soon"}})]),
            ("window_not_object", [snapshot_line(now, raw_rl={"primary": "full"})]),
            ("no_windows", [snapshot_line(now, primary=None, secondary=None)]),
            ("credits_not_object", [snapshot_line(now, credits="lots")]),
            ("has_credits_not_bool", [snapshot_line(now, credits={"has_credits": "yes"})]),
            ("only_foreign_limit", [snapshot_line(now, limit_id="other")]),
        ]
        for name, lines in cases:
            with self.subTest(name):
                self.assertGate(run_reader(make_home({}, lines), "codex-gate"), 3, "unknown")

    def test_allowed_cases(self):
        now = time.time()
        valid = {"overage-codex.json": approval_body("codex", now - 60, now + 3600)}
        cases = [
            ("approved_and_spent", valid, spent(now), "approved"),
            ("approved_and_unknown", valid, None, "approved"),
            ("not_spent", {}, [snapshot_line(now, secondary=(99.9, 3600))], "off"),
            ("spent_no_credits", {}, [snapshot_line(now, secondary=(100.0, 3600),
                                                    credits={"has_credits": False, "unlimited": False})], "off"),
            ("reset_window", {}, [snapshot_line(now, secondary=(100.0, -60))], "off"),
            ("limit_id_absent", {}, [snapshot_line(now, limit_id=ABSENT)], "off"),
            ("foreign_limit_newer", {}, [snapshot_line(now), snapshot_line(now, secondary=(100.0, 3600),
                                                                          limit_id="other")], "off"),
            ("snapshot_mentioned_elsewhere", {}, [snapshot_line(now),
                                                  '{"type": "x", "payload": {"type": "y"}, "z": {"rate_limits": 1}}'],
             "off"),
        ]
        for name, approvals, lines, state in cases:
            with self.subTest(name):
                self.assertGate(run_reader(make_home(approvals, lines), "codex-gate"), 0, state)

    def test_missing_credits_object_counts_as_may_have_credits(self):
        now = time.time()
        home = make_home({}, [snapshot_line(now, secondary=(100.0, 3600), credits="drop")])
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")
        home = make_home({}, [snapshot_line(now, secondary=(100.0, 3600), credits=None)])
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_last_snapshot_line_in_a_file_wins(self):
        now = time.time()
        home = make_home({}, [snapshot_line(now, secondary=(100.0, 3600)), snapshot_line(now)])
        self.assertGate(run_reader(home, "codex-gate"), 0, "off")
        home = make_home({}, [snapshot_line(now), snapshot_line(now, secondary=(100.0, 3600))])
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_newest_file_by_mtime_wins(self):
        now = time.time()
        home = make_home({}, None)
        write_rollout(home, spent(now), name="rollout-old.jsonl", mtime=now - 600)
        write_rollout(home, [snapshot_line(now)], name="rollout-new.jsonl", mtime=now - 60)
        self.assertGate(run_reader(home, "codex-gate"), 0, "off")
        home = make_home({}, None)
        write_rollout(home, [snapshot_line(now)], name="rollout-old.jsonl", mtime=now - 600)
        write_rollout(home, spent(now), name="rollout-new.jsonl", mtime=now - 60)
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_newest_file_without_a_snapshot_falls_back_to_the_next(self):
        now = time.time()
        home = make_home({}, None)
        write_rollout(home, spent(now), name="rollout-old.jsonl", mtime=now - 600)
        write_rollout(home, [], name="rollout-new.jsonl", mtime=now - 60)
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_snapshot_after_a_large_prefix_is_found_in_the_tail(self):
        now = time.time()
        filler = ['{"type": "response_item", "payload": {"text": "%s"}}' % ("y" * 1000)] * 600
        home = make_home({}, filler + spent(now))
        self.assertGate(run_reader(home, "codex-gate"), 3, "off")

    def test_codex_home_env_is_honoured(self):
        now = time.time()
        home = make_home({}, None)
        alt = _tmpdir("codexhome")
        write_rollout(home, [snapshot_line(now)])  # under ~/.codex: not spent
        d = os.path.join(alt, "sessions")
        os.makedirs(d)
        with open(os.path.join(d, "rollout-x.jsonl"), "w") as fh:
            fh.write(spent(now)[0] + "\n")
        self.assertGate(run_reader(home, "codex-gate", extra_env={"CODEX_HOME": alt}), 3, "off")

    def test_symlinked_rollout_is_not_followed(self):
        now = time.time()
        home = make_home({}, None)
        real = os.path.join(_tmpdir("elsewhere"), "rollout-real.jsonl")
        with open(real, "w") as fh:
            fh.write(snapshot_line(now) + "\n")
        d = os.path.join(home, ".codex", "sessions")
        os.makedirs(d)
        os.symlink(real, os.path.join(d, "rollout-link.jsonl"))
        self.assertGate(run_reader(home, "codex-gate"), 3, "unknown")

    def test_usage(self):
        self.assertEqual(run_reader(make_home(), "codex-gate", "extra").returncode, 2)


STUB_JOBLOCK = """# stub joblock.sh (WP-S2 fix r1 test): records calls, writes nothing itself
joblock_acquire() { echo "joblock_acquire $*" >> "$CALLS"; echo "$HOME/claude-jobs/.lock.s1"; }
joblock_slot_no() { echo 1; }
joblock_wait_handoff() { echo "joblock_wait_handoff" >> "$CALLS"; return 0; }
joblock_release() { echo "joblock_release" >> "$CALLS"; }
"""
STUB_CMD = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALLS"
exit 0
"""
# The Codex stub records the CODEX_HOME it runs with (WP-S2 fix r2, gate F1).
STUB_CODEX = """#!/bin/bash
echo "codex CODEX_HOME=${CODEX_HOME-<unset>} $*" >> "$CALLS"
exit 0
"""
# A tmux stub that runs the new-window command the way a running tmux server would:
# in its own environment, which has no CODEX_HOME (WP-S2 fix r2, gate F1).
STUB_TMUX_EXEC = """#!/bin/bash
echo "tmux $1" >> "$CALLS"
if [ "$1" = new-window ]; then
  for last; do :; done
  env -u CODEX_HOME bash -c "$last" </dev/null >/dev/null 2>&1
fi
exit 0
"""
STUB_JOBADVANCE = """import os, sys
with open(os.environ["CALLS"], "a") as fh:
    fh.write("jobadvance " + " ".join(sys.argv[1:]) + "\\n")
"""


class _CodexjobHarness(unittest.TestCase):
    """The real codexjob, copied to a temp bin dir beside the reader (no tests here)."""

    def _setup(self, approvals, lines, with_reader=True, home=None, tmux=STUB_CMD):
        root = _tmpdir("codexjob")
        home = make_home(approvals, lines) if home is None else home
        bindir = os.path.join(root, "bin")
        stubs = os.path.join(root, "stubs")
        os.makedirs(bindir)
        os.makedirs(stubs)
        shutil.copy(CODEXJOB, os.path.join(bindir, "codexjob"))
        if with_reader:
            shutil.copy(READER, os.path.join(bindir, "overage_approval.py"))
        lbin = os.path.join(home, ".local", "bin")
        os.makedirs(lbin)
        with open(os.path.join(lbin, "joblock.sh"), "w") as fh:
            fh.write(STUB_JOBLOCK)
        with open(os.path.join(lbin, "jobadvance.py"), "w") as fh:
            fh.write(STUB_JOBADVANCE)
        os.chmod(os.path.join(lbin, "jobadvance.py"), 0o755)
        for name, body in (("tmux", tmux), ("codex", STUB_CODEX)):
            p = os.path.join(stubs, name)
            with open(p, "w") as fh:
                fh.write(body)
            os.chmod(p, 0o755)
        work = os.path.join(root, "work")
        os.makedirs(work)
        prompt = os.path.join(root, "prompt.md")
        with open(prompt, "w") as fh:
            fh.write("task\nPush allowed: NO\n")
        calls = os.path.join(root, "calls.log")
        env = {"HOME": home, "PATH": stubs + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
               "CALLS": calls, "CODEX_BIN": os.path.join(stubs, "codex")}
        argv = ["bash", os.path.join(bindir, "codexjob"), "s2r1test", prompt, work]
        return home, calls, env, argv

    def _snapshot(self, home):
        out = []
        for p in sorted(Path(home).rglob("*")):
            st = p.lstat()
            out.append((str(p.relative_to(home)), st.st_size, st.st_mtime_ns, stat.S_IFMT(st.st_mode)))
        return out

    def _calls(self, calls):
        return Path(calls).read_text() if os.path.exists(calls) else ""

    def assertRefused(self, approvals, lines, with_reader=True, home=None, extra_env=None):
        home, calls, env, argv = self._setup(approvals, lines, with_reader, home=home)
        env.update(extra_env or {})
        before = self._snapshot(home)
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLOCKED: Codex overage gate refused (rc=", r.stdout)
        self.assertEqual(self._calls(calls), "", "a stub was invoked before the gate")
        self.assertEqual(self._snapshot(home), before, "a file was written before the gate")
        self.assertFalse(os.path.exists(os.path.join(home, "claude-jobs", "notify")))
        self.assertNotIn(FAKE_BALANCE, r.stdout + r.stderr)
        return r

    def assertLaunched(self, approvals, lines, state, home=None):
        home, calls, env, argv = self._setup(approvals, lines, home=home)
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("BLOCKED", r.stdout)
        self.assertIn(f" overage={state} ", r.stdout)
        got = self._calls(calls)
        self.assertIn("jobadvance yield-check --name s2r1test", got)
        self.assertIn("tmux new-window", got)
        self.assertNotIn(FAKE_BALANCE, r.stdout + r.stderr)
        return r, got



class CodexjobGateTest(_CodexjobHarness):
    def test_spent_window_refuses_before_any_invocation_or_write(self):
        now = time.time()
        for name, approvals in approval_cases(now):
            with self.subTest(name):
                r = self.assertRefused(approvals, spent(now))
                self.assertIn("(rc=3)", r.stdout)

    def test_unknown_reading_refuses_before_any_invocation_or_write(self):
        for name, lines in (("no_rollout", None),
                            ("malformed_rollout", ['{"payload": {"rate_limits": {"primary": '])):
            with self.subTest(name):
                r = self.assertRefused({}, lines)
                self.assertIn("(rc=3)", r.stdout)

    def test_missing_reader_refuses(self):
        now = time.time()
        valid = {"overage-codex.json": approval_body("codex", now - 60, now + 3600)}
        self.assertRefused(valid, [snapshot_line(now)], with_reader=False)

    def test_allowed_launches(self):
        now = time.time()
        valid = {"overage-codex.json": approval_body("codex", now - 60, now + 3600)}
        cases = [
            ("valid_approval_spent_window", valid, spent(now), "approved"),
            ("no_spent_window", {}, [snapshot_line(now, secondary=(42.0, 3600))], "off"),
            ("spent_no_credits", {}, [snapshot_line(now, secondary=(100.0, 3600),
                                                    credits={"has_credits": False, "unlimited": False})], "off"),
            ("reset_window", {}, [snapshot_line(now, primary=(100.0, -5), secondary=(100.0, -60))], "off"),
        ]
        for name, approvals, lines, state in cases:
            with self.subTest(name):
                self.assertLaunched(approvals, lines, state)


def _load_reader():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_s2r2_overage_approval", READER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CodexHomeHandoffTest(_CodexjobHarness):
    """WP-S2 fix r2 (gate F1): the gate and the launched Codex use one Codex home.

    The tmux stub runs the window command in an environment without CODEX_HOME,
    like a tmux server started before the invoker set it.
    """

    def _homes(self, default_lines, alt_lines, alt_name=None):
        home = make_home({}, None)
        write_rollout(home, default_lines)
        alt = _tmpdir("codexhome")
        if alt_name:
            alt = os.path.join(alt, alt_name)
            os.makedirs(alt)
        d = os.path.join(alt, "sessions", "2026", "12", "05")
        os.makedirs(d)
        with open(os.path.join(d, "rollout-alt.jsonl"), "w") as fh:
            fh.write("\n".join(alt_lines) + "\n")
        return home, alt

    def _launch(self, home, codex_home):
        home, calls, env, argv = self._setup({}, None, home=home, tmux=STUB_TMUX_EXEC)
        env.pop("CODEX_HOME", None)
        if codex_home is not None:
            env["CODEX_HOME"] = codex_home
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=60)
        return r, self._calls(calls)

    def test_window_codex_sees_the_home_the_gate_read(self):
        now = time.time()
        for alt_name in (None, "codex home 'q'"):
            with self.subTest(alt_name=alt_name):
                home, alt = self._homes(spent(now), [snapshot_line(now)], alt_name)  # default spent, alternate not
                r, got = self._launch(home, alt)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(" overage=off ", r.stdout)
                self.assertIn(f"codex CODEX_HOME={alt} exec", got)
                self.assertNotIn(FAKE_BALANCE, r.stdout + r.stderr)

    def test_spent_snapshot_in_the_alternate_home_refuses(self):
        now = time.time()
        home, alt = self._homes([snapshot_line(now)], spent(now))  # alternate spent, default not
        r = self.assertRefused({}, None, home=home, extra_env={"CODEX_HOME": alt})
        self.assertIn("(rc=3)", r.stdout)

    def test_unset_codex_home_resolves_to_the_default_for_both(self):
        now = time.time()
        home, _alt = self._homes([snapshot_line(now)], spent(now))
        r, got = self._launch(home, None)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"codex CODEX_HOME={os.path.join(home, '.codex')} exec", got)


class CodexTailWindowTest(_CodexjobHarness):
    """WP-S2 fix r2 (gate F2): exact tail reading, widened window, fail closed past 8 MiB."""

    META = b'{"type": "session_meta", "payload": {"id": "x"}}\n{"type": "turn_context", "payload": {}}\n'

    def _home(self, newer_body, older_lines):
        now = time.time()
        home = make_home({}, None)
        write_rollout(home, older_lines, name="rollout-old.jsonl", mtime=now - 600)
        write_raw_rollout(home, "rollout-new.jsonl", newer_body, now - 60)
        return home

    def _both(self, newer_body, older_lines, rc, state):
        """The CLI and the real codexjob agree on one prepared home."""
        cli = run_reader(self._home(newer_body, older_lines), "codex-gate")
        self.assertEqual(cli.returncode, rc, cli.stdout + cli.stderr)
        self.assertIn(f"codex_overage={state}\n", cli.stdout)
        self.assertNotIn(FAKE_BALANCE, cli.stdout + cli.stderr)
        if rc:
            self.assertIn("(rc=3)", self.assertRefused({}, None, home=self._home(newer_body, older_lines)).stdout)
        else:
            self.assertLaunched({}, None, state, home=self._home(newer_body, older_lines))

    def test_complete_snapshot_starting_exactly_at_the_old_window_is_kept(self):
        now = time.time()
        body = snapshot_at(spent(now)[0], TAIL, before=self.META)
        self.assertEqual(body[-TAIL - 1:-TAIL], b"\n")
        self.assertTrue(body[-TAIL:].startswith(b'{"timestamp"'))
        self._both(body, [snapshot_line(now)], 3, "off")

    def test_spent_snapshot_past_256_kib_within_the_cap_refuses(self):
        now = time.time()
        for from_eof in (TAIL + 1, TAIL + 4096, 1024 * 1024, CAP - 4096):
            with self.subTest(from_eof=from_eof):
                self._both(snapshot_at(spent(now)[0], from_eof, before=self.META), [snapshot_line(now)], 3, "off")

    def test_unspent_snapshot_past_256_kib_within_the_cap_allows(self):
        now = time.time()
        body = snapshot_at(snapshot_line(now), 1024 * 1024, before=self.META)
        self._both(body, spent(now), 0, "off")

    def test_no_snapshot_within_the_cap_in_the_newest_file_is_unknown(self):
        now = time.time()
        body = snapshot_at(snapshot_line(now), CAP + 65536, before=self.META)
        self._both(body, [snapshot_line(now)], 3, "unknown")

    def test_fresh_newest_rollout_falls_back_to_the_older_file(self):
        now = time.time()
        small = self.META
        large = self.META + b"".join(pad_line(65535).encode() + b"\n" for _ in range(16))  # 1 MiB, no snapshot
        for name, body in (("small", small), ("large", large)):
            with self.subTest(name, older="spent"):
                self._both(body, spent(now), 3, "off")
            with self.subTest(name, older="unspent"):
                self._both(body, [snapshot_line(now)], 0, "off")


class TailLinesTest(unittest.TestCase):
    """WP-S2 fix r2 (gate F2): _tail_lines keeps a whole first line and drops a cut one."""

    @classmethod
    def setUpClass(cls):
        cls.oa = _load_reader()

    def _file(self, body):
        path = os.path.join(_tmpdir("tail"), "rollout-t.jsonl")
        with open(path, "wb") as fh:
            fh.write(body)
        return path

    def test_window_edges(self):
        path = self._file(b"aaa\nbbb\nccc\n")
        self.assertEqual(self.oa._tail_lines(path, 8), ([b"bbb", b"ccc", b""], False))
        self.assertEqual(self.oa._tail_lines(path, 7), ([b"ccc", b""], False))
        self.assertEqual(self.oa._tail_lines(path, 12), ([b"aaa", b"bbb", b"ccc", b""], True))
        self.assertEqual(self.oa._tail_lines(path, 100), ([b"aaa", b"bbb", b"ccc", b""], True))

    def test_reading_is_bounded(self):
        now = time.time()
        home = make_home({}, None)
        write_raw_rollout(home, "rollout-big.jsonl", snapshot_at(snapshot_line(now), 3 * CAP), now)
        real, total = os.read, [0]

        def counting(fd, n):
            b = real(fd, n)
            total[0] += len(b)
            return b

        from unittest import mock
        with mock.patch.object(os, "read", counting):
            with self.assertRaises(self.oa._Unknown):
                self.oa.codex_reading(now, os.path.join(home, ".codex", "sessions"))
        self.assertLessEqual(total[0], 2 * CAP + 64)


class CodexBadPercentTest(_CodexjobHarness):
    """WP-S2 fix r2 (gate F3): a used_percent below 0 or above 1000 is unknown and refuses."""

    def test_cli(self):
        now = time.time()
        valid = {"overage-codex.json": approval_body("codex", now - 60, now + 3600)}
        cases = [
            ("minus_one", {}, [snapshot_line(now, secondary=(-1, 3600))], 3, "unknown"),
            ("minus_small", {}, [snapshot_line(now, secondary=(-0.001, 3600))], 3, "unknown"),
            ("primary_negative", {}, [snapshot_line(now, primary=(-5.0, 3600))], 3, "unknown"),
            ("huge", {}, [snapshot_line(now, secondary=(1e9, 3600))], 3, "unknown"),
            ("just_over_1000", {}, [snapshot_line(now, secondary=(1000.001, 3600))], 3, "unknown"),
            ("huge_but_reset", {}, [snapshot_line(now, secondary=(1e9, -60))], 3, "unknown"),
            ("thousand_is_spent", {}, [snapshot_line(now, secondary=(1000, 3600))], 3, "off"),
            ("zero", {}, [snapshot_line(now, primary=(0, 3600), secondary=(0.0, 3600))], 0, "off"),
            ("under", {}, [snapshot_line(now, secondary=(99.9, 3600))], 0, "off"),
            ("approved_negative", valid, [snapshot_line(now, secondary=(-1, 3600))], 0, "approved"),
            ("approved_huge", valid, [snapshot_line(now, secondary=(1e9, 3600))], 0, "approved"),
        ]
        for name, approvals, lines, rc, state in cases:
            with self.subTest(name):
                r = run_reader(make_home(approvals, lines), "codex-gate")
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                self.assertIn(f"codex_overage={state}\n", r.stdout)

    def test_codexjob(self):
        now = time.time()
        for name, pct in (("minus_one", -1), ("minus_small", -0.001), ("huge", 1e9)):
            with self.subTest(name):
                r = self.assertRefused({}, [snapshot_line(now, secondary=(pct, 3600))])
                self.assertIn("(rc=3)", r.stdout)
        self.assertLaunched({}, [snapshot_line(now, secondary=(0, 3600))], "off")
        valid = {"overage-codex.json": approval_body("codex", now - 60, now + 3600)}
        self.assertLaunched(valid, [snapshot_line(now, secondary=(-1, 3600))], "approved")


if __name__ == "__main__":
    unittest.main()
