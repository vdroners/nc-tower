"""WP-S2: launch guards read the Work page overage approval file (fail closed).

One shared fixture table (fixtures/overage_approval_cases.json) feeds the shared
reader, both Claude guards and the S1 collector, so the rule cannot drift between
copies (KNOWN-TRAPS 28). Every test uses a temp approvals dir; nothing under the
real ~/claude-jobs is read or written.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
WORKBOARD = HERE.parent
LAUNCHER = WORKBOARD / "launcher"
sys.path.insert(0, str(WORKBOARD))
sys.path.insert(0, str(LAUNCHER))

import accounts  # noqa: E402  (S1 collector rule)
import overage_approval as oa  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
TABLE = json.loads((HERE / "fixtures" / "overage_approval_cases.json").read_text(encoding="utf-8"))
NOW = float(TABLE["now"])


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_s2_{name}", LAUNCHER / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ccprofile = _load("ccprofile")
ccguard = _load("ccguard")


def _stamp(epoch: float, fmt: str = "%Y-%m-%dT%H:%M:%SZ") -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(fmt)


def _tmpdir(prefix: str) -> str:
    # Left in place on purpose (KNOWN-TRAPS 33: never rm -rf under /tmp).
    d = tempfile.mkdtemp(prefix=f"wp-s2-{prefix}-")
    os.chmod(d, 0o700)
    return d


def write_approval(directory: str, account: str, at: float, until: float, **override) -> str:
    body = {"account": account, "user": "admin", "at": _stamp(at), "until": _stamp(until),
            "duration_s": int(until - at), "reason": "test"}
    body.update(override)
    path = os.path.join(directory, f"overage-{account}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(body, fh)
    os.chmod(path, 0o600)
    return path


def build_row(row: dict, directory: str) -> None:
    """Materialise one fixture row in `directory`."""
    account = row["account"]
    path = os.path.join(directory, f"overage-{account}.json")
    kind = row.get("kind")
    if kind == "directory":
        os.mkdir(path)
        return
    if "raw" in row:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(row["raw"])
        os.chmod(path, 0o600)
        return
    if "body" in row and row["body"] is None:
        return
    at, until = NOW + row["at"], NOW + row["until"]
    body = {"account": account, "user": "admin", "at": _stamp(at), "until": _stamp(until),
            "duration_s": int(until - at), "reason": "fixture"}
    if row.get("override_until_fmt"):
        body["until"] = _stamp(until, row["override_until_fmt"])
    if row.get("override_until_epoch"):
        body["until"] = until
    body.update(row.get("override") or {})
    body.update(row.get("extra") or {})
    for key in row.get("drop") or []:
        body.pop(key, None)
    target = path
    if kind == "symlink":
        target = os.path.join(directory, f"real-{account}.json")
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(body, fh)
    os.chmod(target, int(row.get("file_mode", "0o600"), 8))
    if kind == "symlink":
        os.symlink(target, path)
    if row.get("dir_mode"):
        os.chmod(directory, int(row["dir_mode"], 8))


class SharedTableTest(unittest.TestCase):
    """Each row through every reader. Guard answers must agree exactly."""

    def test_rows_cover_the_required_cases(self):
        names = {r["name"] for r in TABLE["rows"]}
        for required in ("expired", "missing_file", "malformed_json", "p1_with_its_own_file",
                         "p2_file_names_codex", "past_12h_from_at", "until_over_12h_from_now", "valid_p2"):
            self.assertIn(required, names)

    def test_every_row_through_every_reader(self):
        for row in TABLE["rows"]:
            with self.subTest(row=row["name"]):
                d = _tmpdir("row")
                build_row(row, d)
                ok, why, _until = oa.check(row["account"], now=NOW, approvals_dir=d)
                self.assertIs(ok, row["guard"], why)
                if row["account"] == "p2":
                    now_dt = datetime.fromtimestamp(NOW, PT)
                    with mock.patch.object(ccprofile, "APPROVALS_DIR", d):
                        self.assertIs(ccprofile.p2_overage_approved(now_dt), row["guard"])
                    with mock.patch.object(ccguard, "APPROVALS_DIR", d), \
                            mock.patch.dict(os.environ, {"CC_PROFILE": "2"}):
                        self.assertIs(ccguard.p2_overage_approved_file(now_dt), row["guard"])
                        self.assertIs(ccguard.p2_overage_allowed(now_dt), row["guard"])
                capable = row["account"] != "p1"
                state = accounts.overage_state(row["account"], capable, d, NOW)["state"]
                self.assertEqual(state, row["collector"])
                if row["guard"]:
                    # The board never shows "off" for an approval the guards honour.
                    self.assertIn(state, ("on", "expiring"))
                if row.get("dir_mode"):
                    os.chmod(d, 0o700)

    def test_table_collector_agrees_with_guard(self):
        """WT-14 (fix r1, gate F5): one decision. on/expiring iff the guards approve."""
        bad = []
        for row in TABLE["rows"]:
            if row["guard"]:
                ok = row["collector"] in ("on", "expiring")
            else:
                ok = row["collector"] == ("never" if row["account"] == "p1" else "off")
            if not ok:
                bad.append(row["name"])
        self.assertEqual(bad, [])

    def test_board_reader_error_is_off(self):
        d = _tmpdir("boarderr")
        write_approval(d, "p2", NOW - 60, NOW + 3600)
        self.assertEqual(accounts.overage_state("p2", True, d, NOW)["state"], "on")
        with mock.patch.object(accounts, "_approval_reader", side_effect=ImportError("gone")):
            self.assertEqual(accounts.overage_state("p2", True, d, NOW),
                             {"capable": True, "state": "off", "until": None, "remaining_s": None})
        broken = types.SimpleNamespace(check=mock.Mock(side_effect=RuntimeError("boom")))
        with mock.patch.object(accounts, "_approval_reader", return_value=broken):
            self.assertEqual(accounts.overage_state("p2", True, d, NOW)["state"], "off")

    def test_board_never_reads_p1_or_non_capable(self):
        d = _tmpdir("boardp1")
        write_approval(d, "p1", NOW - 60, NOW + 3600)
        with mock.patch.object(accounts, "_approval_reader", side_effect=AssertionError("read")):
            self.assertEqual(accounts.overage_state("p1", True, d, NOW)["state"], "never")
            self.assertEqual(accounts.overage_state("p2", False, d, NOW)["state"], "never")

    def test_board_loads_the_launcher_reader_by_path(self):
        mod = accounts._approval_reader()
        self.assertEqual(Path(mod.__file__).resolve(), (LAUNCHER / "overage_approval.py").resolve())

    def test_board_shape_and_expiring(self):
        d = _tmpdir("boardshape")
        write_approval(d, "codex", NOW - 60, NOW + 600)
        self.assertEqual(accounts.overage_state("codex", True, d, NOW),
                         {"capable": True, "state": "expiring", "until": accounts._iso(NOW + 600),
                          "remaining_s": 600})

    def test_reader_never_raises(self):
        d = _tmpdir("raise")
        write_approval(d, "p2", NOW - 60, NOW + 60)
        with mock.patch.object(oa, "_read", side_effect=RuntimeError("boom")):
            self.assertEqual(oa.check("p2", now=NOW, approvals_dir=d)[0], False)
        self.assertEqual(oa.check(None, now=NOW, approvals_dir=d)[0], False)
        self.assertEqual(oa.check("p2", now=NOW, approvals_dir=os.path.join(d, "missing"))[0], False)

    def test_deeply_nested_json_is_a_refusal(self):
        d = _tmpdir("nested")
        path = os.path.join(d, "overage-p2.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[" * 5000 + "]" * 5000)
        os.chmod(path, 0o600)
        self.assertEqual(oa.check("p2", now=NOW, approvals_dir=d)[0], False)

    def test_oversized_file_is_a_refusal(self):
        d = _tmpdir("big")
        path = write_approval(d, "p2", NOW - 60, NOW + 60, reason="x" * (oa.READ_CAP + 10))
        self.assertGreater(os.path.getsize(path), oa.READ_CAP)
        self.assertEqual(oa.check("p2", now=NOW, approvals_dir=d), (False, "approval file too large", None))

    def test_p1_file_is_never_opened(self):
        d = _tmpdir("p1open")
        write_approval(d, "p1", NOW - 60, NOW + 60)
        with mock.patch.object(oa.os, "open", side_effect=AssertionError("opened")) as m:
            self.assertEqual(oa.check("p1", now=NOW, approvals_dir=d)[0], False)
        m.assert_not_called()

    def test_runner_payload_shape_is_accepted(self):
        """The exact payload tools/workboard/runner.py writes is approved."""
        import runner
        d = _tmpdir("runner")
        record = {"args": {"account": "p2", "until": _stamp(NOW + 5400)}, "user": "admin", "reason": "night run"}
        payload = runner._overage_payload(None, record, NOW + 5400, NOW)
        runner.write_approval(Path(d) / "overage-p2.json", payload)
        self.assertEqual(oa.check("p2", now=NOW, approvals_dir=d)[0], True)
        self.assertEqual(oa.check("p2", now=NOW + 5400, approvals_dir=d)[0], False)
        # Fix r1 (R3): the board reads the runner's own file as on, with the reader's until.
        self.assertEqual(accounts.overage_state("p2", True, Path(d), NOW),
                         {"capable": True, "state": "on", "until": accounts._iso(NOW + 5400), "remaining_s": 5400})
        self.assertEqual(accounts.overage_state("p2", True, Path(d), NOW + 5400)["state"], "off")

    def test_allowlist_matches_the_sidecar(self):
        sys.path.insert(0, str(WORKBOARD.parent.parent / "sidecar"))
        import workboard_command as wc
        self.assertEqual(tuple(wc.OVERAGE_ACCOUNTS), oa.OVERAGE_ACCOUNTS)
        self.assertEqual(wc.OVERAGE_MAX_S, oa.MAX_S)
        self.assertTrue(wc.never_account("p1"))
        self.assertNotIn("p1", oa.OVERAGE_ACCOUNTS)


def _reading(**kw):
    base = {"util": 0.50, "weekly": 0.50, "overage": True, "status": "allowed",
            "fh_status": "allowed", "seen_epoch": time.time(), "note": "t"}
    base.update(kw)
    return base


class CcprofileGateTest(unittest.TestCase):
    def setUp(self):
        self.d = _tmpdir("ccprofile")
        self.now = datetime.fromtimestamp(NOW, PT)
        patcher = mock.patch.object(ccprofile, "APPROVALS_DIR", self.d)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_file_blocks_p2_overage(self):
        self.assertIn("fresh reading: overage in use", ccprofile.gate_reasons(_reading(), profile=2, now=self.now))

    def test_valid_file_lets_p2_overage_launch(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        self.assertEqual(ccprofile.gate_reasons(_reading(status="rejected"), profile=2, now=self.now), [])

    def test_expired_file_blocks(self):
        write_approval(self.d, "p2", NOW - 3600, NOW - 1)
        self.assertIn("fresh reading: overage in use", ccprofile.gate_reasons(_reading(), profile=2, now=self.now))

    def test_p1_with_files_still_blocked(self):
        write_approval(self.d, "p1", NOW - 60, NOW + 3600)
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        why = ccprofile.gate_reasons(_reading(status="rejected"), profile=1, now=self.now)
        self.assertIn("fresh reading: overage in use", why)
        self.assertTrue(any("status rejected" in w for w in why))

    def test_five_hour_98_still_blocks_when_approved(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        why = ccprofile.gate_reasons(_reading(util=0.98, overage=False), profile=2, now=self.now)
        self.assertTrue(any("launch limit" in w for w in why), why)

    def test_weekly_98_still_blocks_when_approved(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        why = ccprofile.gate_reasons(_reading(weekly=0.98, overage=False), profile=2, now=self.now)
        self.assertTrue(any("weekly" in w for w in why), why)

    def test_missing_reader_module_fails_closed(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        with mock.patch.object(ccprofile, "_approval_module", return_value=None):
            self.assertIn("fresh reading: overage in use", ccprofile.gate_reasons(_reading(), profile=2, now=self.now))

    def test_old_date_constant_is_gone(self):
        self.assertFalse(hasattr(ccprofile, "P2_OVERAGE_OK_UNTIL"))
        self.assertFalse(hasattr(ccprofile, "p2_overage_window_open"))

    def test_resolve_with_readings_forced_p1_does_not_read_a_file(self):
        write_approval(self.d, "p1", NOW - 60, NOW + 3600)
        with mock.patch.object(ccprofile, "profile1_on_hold", return_value=False):
            res = ccprofile.resolve_with_readings("1", {1: _reading(), 2: _reading()}, now=self.now)
        self.assertEqual((res["profile"], res["gate"]), (1, "blocked"))

    def test_self_test_passes(self):
        self.assertEqual(ccprofile._self_test(), 0)


INFO_OVERAGE = {
    "isUsingOverage": True, "overageStatus": "allowed", "overageEnabled": True, "status": "allowed",
    "unifiedWindows": {"five_hour": {"utilization": 0.90, "status": "allowed"},
                       "seven_day": {"utilization": 0.50}},
}


def _info(fh=0.90, sd=0.50, status="allowed", fh_status="allowed"):
    info = json.loads(json.dumps(INFO_OVERAGE))
    info["status"] = status
    info["unifiedWindows"]["five_hour"].update(utilization=fh, status=fh_status)
    info["unifiedWindows"]["seven_day"]["utilization"] = sd
    return info


class CcguardTripTest(unittest.TestCase):
    def setUp(self):
        self.d = _tmpdir("ccguard")
        self.now = datetime.fromtimestamp(NOW, PT)
        for p in (mock.patch.object(ccguard, "APPROVALS_DIR", self.d),
                  mock.patch.dict(os.environ, {"CC_PROFILE": "2"})):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("CC_GUARD_SKIP_WEEKLY", None)

    def test_no_file_stops_overage(self):
        self.assertEqual(ccguard.trip(_info(), now=self.now), "overage in use")

    def test_valid_file_allows_overage(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        self.assertIsNone(ccguard.trip(_info(status="rejected"), now=self.now))

    def test_expiry_mid_job_stops_on_next_reading(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        self.assertIsNone(ccguard.trip(_info(), now=self.now))
        later = datetime.fromtimestamp(NOW + 3600, PT)
        self.assertEqual(ccguard.trip(_info(), now=later), "overage in use")

    def test_revoke_mid_job_stops_on_next_reading(self):
        path = write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        self.assertIsNone(ccguard.trip(_info(), now=self.now))
        os.unlink(path)
        self.assertEqual(ccguard.trip(_info(), now=self.now), "overage in use")

    def test_five_hour_98_stops_when_approved(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        self.assertEqual(ccguard.trip(_info(fh=0.98), now=self.now), "five_hour 98% >= 98%")
        self.assertEqual(ccguard.trip(_info(fh=1.0, status="rejected", fh_status="rejected"), now=self.now),
                         "five_hour 100% >= 98%")

    def test_weekly_98_stops_when_approved_even_with_skip_env(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        with mock.patch.dict(os.environ, {"CC_GUARD_SKIP_WEEKLY": "1", "CC_GUARD_ALLOW_OVERAGE": "1"}):
            self.assertEqual(ccguard.trip(_info(sd=0.98), now=self.now), "seven_day 98% >= 98%")

    def test_p1_with_files_stops(self):
        write_approval(self.d, "p1", NOW - 60, NOW + 3600)
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        with mock.patch.dict(os.environ, {"CC_PROFILE": "1", "CC_GUARD_MDU": "1", "CC_GUARD_ALLOW_OVERAGE": "1"}):
            self.assertFalse(ccguard.p2_overage_allowed(self.now))
            self.assertEqual(ccguard.trip(_info(), now=self.now), "overage in use")

    def test_foreign_file_ignored(self):
        write_approval(self.d, "codex", NOW - 60, NOW + 3600)
        write_approval(self.d, "cursor", NOW - 60, NOW + 3600)
        self.assertEqual(ccguard.trip(_info(), now=self.now), "overage in use")

    def test_payment_required_stops_when_approved(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        info = _info()
        info["overageStatus"] = "payment_required"
        self.assertEqual(ccguard.trip(info, now=self.now), "overage status payment_required")

    def test_missing_reader_module_fails_closed(self):
        write_approval(self.d, "p2", NOW - 60, NOW + 3600)
        with mock.patch.object(ccguard, "_approval_module", return_value=None):
            self.assertEqual(ccguard.trip(_info(), now=self.now), "overage in use")

    def test_old_window_and_skip_override_are_gone(self):
        self.assertFalse(hasattr(ccguard, "OVERAGE_OK_UNTIL"))
        self.assertFalse(hasattr(ccguard, "p2_overage_window_open"))
        src = (LAUNCHER / "ccguard.py").read_text(encoding="utf-8")
        self.assertNotIn('os.environ.get("CC_GUARD_SKIP_WEEKLY")', src)

    def test_self_test_passes(self):
        self.assertEqual(ccguard._self_test(), 0)


class CliTest(unittest.TestCase):
    def _run(self, *args, home):
        env = dict(os.environ, HOME=home)
        return subprocess.run([sys.executable, str(LAUNCHER / "overage_approval.py"), *args],
                              capture_output=True, text=True, env=env, timeout=30)

    def _home(self, approve=None, pool=None):
        home = _tmpdir("home")
        appr = os.path.join(home, "claude-jobs", "approvals")
        os.makedirs(appr, mode=0o700)
        now = time.time()
        for account in approve or ():
            write_approval(appr, account, now - 60, now + 3600)
        if pool is not None:
            os.makedirs(os.path.join(home, "claude-jobs", "queue"))
            with open(os.path.join(home, "claude-jobs", "queue", "cursor-pool.json"), "w") as fh:
                fh.write(pool if isinstance(pool, str) else json.dumps(pool))
        return home

    def test_check_exit_codes(self):
        home = self._home(approve=("codex", "p1"))
        r = self._run("check", "codex", home=home)
        self.assertEqual(r.returncode, 0)
        self.assertIn("overage_approved=1", r.stdout)
        self.assertEqual(self._run("check", "p1", home=home).returncode, 1)
        self.assertEqual(self._run("check", "cursor", home=home).returncode, 1)
        self.assertEqual(self._run("check", home=home).returncode, 2)

    def test_check_output_never_echoes_reason_text(self):
        home = self._home(approve=("p2",))
        r = self._run("check", "p2", home=home)
        self.assertNotIn("test", r.stdout)

    def test_cursor_gate(self):
        now = time.time()
        cases = [
            ("spent_unapproved", None, {"pct": 100, "as_of_epoch": now}, 3, "off"),
            ("spent_approved", ("cursor",), {"pct": 104.5, "as_of_epoch": now}, 0, "approved"),
            ("under", None, {"pct": 99.9, "as_of_epoch": now}, 0, "off"),
            # Fix r1 (gate F1): an unknown reading with no approval fails closed.
            ("stale", None, {"pct": 10, "as_of_epoch": now - 25 * 3600}, 3, "unknown"),
            ("missing", None, None, 3, "unknown"),
            ("malformed", None, "{oops", 3, "unknown"),
            ("bool_pct", None, {"pct": True, "as_of_epoch": now}, 3, "unknown"),
            ("nan_pct", None, '{"pct": NaN, "as_of_epoch": %d}' % now, 3, "unknown"),
            ("inf_age", None, '{"pct": 10, "as_of_epoch": Infinity}', 3, "unknown"),
            ("from_the_future", None, {"pct": 10, "as_of_epoch": now + 3600}, 3, "unknown"),
            ("not_an_object", None, "[10]", 3, "unknown"),
            ("approved_with_unknown", ("cursor",), None, 0, "approved"),
            ("approved_with_stale", ("cursor",), {"pct": 100, "as_of_epoch": now - 25 * 3600}, 0, "approved"),
            ("p2_file_not_cursor", ("p2",), {"pct": 100, "as_of_epoch": now}, 3, "off"),
            ("p2_file_unknown", ("p2",), None, 3, "unknown"),
        ]
        for name, approve, pool, rc, state in cases:
            with self.subTest(name):
                r = self._run("cursor-gate", home=self._home(approve=approve, pool=pool))
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                self.assertIn(f"cursor_overage={state}\n", r.stdout)

    def test_cursor_gate_negative_reading_is_unknown(self):
        """WP-S2 fix r2 (gate F3): a negative pool percentage is unknown and refuses."""
        now = time.time()
        cases = [
            ("minus_one", None, {"pct": -1, "as_of_epoch": now}, 3, "unknown"),
            ("minus_small", None, {"pct": -0.001, "as_of_epoch": now}, 3, "unknown"),
            ("minus_tiny", None, {"pct": -1e-9, "as_of_epoch": now}, 3, "unknown"),
            ("minus_one_float", None, {"pct": -1.0, "as_of_epoch": now}, 3, "unknown"),
            ("approved_negative", ("cursor",), {"pct": -1, "as_of_epoch": now}, 0, "approved"),
            ("zero", None, {"pct": 0, "as_of_epoch": now}, 0, "off"),
            ("zero_float", None, {"pct": 0.0, "as_of_epoch": now}, 0, "off"),
            ("under", None, {"pct": 99.9, "as_of_epoch": now}, 0, "off"),
        ]
        for name, approve, pool, rc, state in cases:
            with self.subTest(name):
                r = self._run("cursor-gate", home=self._home(approve=approve, pool=pool))
                self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                self.assertIn(f"cursor_overage={state}\n", r.stdout)


class CursorjobRefusalTest(unittest.TestCase):
    """cursorjob refuses before its first write (lock, log, notify, wrap file)."""

    def _snapshot(self, root):
        return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*"))

    def _home(self, pool):
        home = _tmpdir("cursorjob")
        os.makedirs(os.path.join(home, "claude-jobs", "queue"))
        os.makedirs(os.path.join(home, "claude-jobs", "approvals"), mode=0o700)
        if pool is not None:
            with open(os.path.join(home, "claude-jobs", "queue", "cursor-pool.json"), "w") as fh:
                json.dump(pool, fh)
        with open(os.path.join(home, "prompt.md"), "w") as fh:
            fh.write("task\n")
        return home

    def _run(self, script, home):
        env = {"HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        return subprocess.run(["bash", script, "s2test", os.path.join(home, "prompt.md"), home],
                              capture_output=True, text=True, env=env, timeout=60)

    def test_spent_pool_without_approval_refuses_before_any_write(self):
        home = self._home({"pct": 100, "as_of_epoch": time.time()})
        before = self._snapshot(home)
        r = self._run(str(LAUNCHER / "cursorjob"), home)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLOCKED: Cursor overage gate refused (rc=3)", r.stdout)
        self.assertEqual(self._snapshot(home), before)

    def test_missing_gate_refuses(self):
        home = self._home({"pct": 10, "as_of_epoch": time.time()})
        bindir = _tmpdir("cursorbin")
        shutil.copy(LAUNCHER / "cursorjob", os.path.join(bindir, "cursorjob"))
        before = self._snapshot(home)
        r = self._run(os.path.join(bindir, "cursorjob"), home)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLOCKED: Cursor overage gate refused", r.stdout)
        self.assertEqual(self._snapshot(home), before)

    def test_unknown_pool_without_approval_refuses_before_any_write(self):
        """Fix r1 (gate F1): missing or stale reading, no approval -> exit 2, BLOCKED, no write."""
        for name, pool in (("missing", None), ("stale", {"pct": 10, "as_of_epoch": time.time() - 25 * 3600}),
                           ("future", {"pct": 10, "as_of_epoch": time.time() + 3600})):
            with self.subTest(name):
                home = self._home(pool)
                before = self._snapshot(home)
                r = self._run(str(LAUNCHER / "cursorjob"), home)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("BLOCKED: Cursor overage gate refused (rc=3)", r.stdout)
                self.assertEqual(self._snapshot(home), before)

    def test_negative_pool_reading_refuses_before_any_write(self):
        """WP-S2 fix r2 (gate F3): a negative reading, no approval -> exit 2, BLOCKED, no write."""
        for name, pct in (("minus_one", -1), ("minus_small", -0.001), ("minus_tiny", -1e-9)):
            with self.subTest(name):
                home = self._home({"pct": pct, "as_of_epoch": time.time()})
                before = self._snapshot(home)
                r = self._run(str(LAUNCHER / "cursorjob"), home)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("BLOCKED: Cursor overage gate refused (rc=3)", r.stdout)
                self.assertEqual(self._snapshot(home), before)

    def test_host_cursorpool_set_minus_one_refuses(self):
        """The gate's repro: a copy of the host's cursorpool.py writes `set -1` into the temp HOME."""
        src = os.environ.get("WP_S2_CURSORPOOL") or os.path.expanduser("~/claude-jobs/queue/cursorpool.py")
        if not os.path.isfile(src):
            self.skipTest(f"cursorpool.py not found at {src}")
        copy = os.path.join(_tmpdir("cursorpool"), "cursorpool.py")
        shutil.copy(src, copy)
        home = self._home(None)
        w = subprocess.run([sys.executable, "-I", copy, "set", "-1", "test"], capture_output=True, text=True,
                           env={"HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}, timeout=30)
        self.assertEqual(w.returncode, 0, w.stdout + w.stderr)
        with open(os.path.join(home, "claude-jobs", "queue", "cursor-pool.json")) as fh:
            self.assertEqual(json.load(fh)["pct"], -1.0)
        before = self._snapshot(home)
        r = self._run(str(LAUNCHER / "cursorjob"), home)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLOCKED: Cursor overage gate refused (rc=3)", r.stdout)
        self.assertEqual(self._snapshot(home), before)


class PushdeployRunNowTest(unittest.TestCase):
    """run-now uses pushdeploy's own ENABLED / --live path; no second door."""

    @classmethod
    def setUpClass(cls):
        src = os.environ.get("WP_S2_PUSHDEPLOY") or os.path.expanduser("~/.local/bin/pushdeploy.py")
        if not os.path.isfile(src):
            raise unittest.SkipTest(f"pushdeploy.py not installed at {src}")
        home = _tmpdir("pdhome")
        with mock.patch.dict(os.environ, {"HOME": home}):
            spec = importlib.util.spec_from_file_location("_s2_pushdeploy", src)
            cls.pd = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.pd)
        cls.home = home

    def _args(self, live):
        return types.SimpleNamespace(dry_run=False, live=live, scheduled=False, force_batch=False,
                                     repo="tower", push_only=False, deploy_only=False)

    def _run(self, live, enabled):
        class Reached(Exception):
            pass
        flag = os.path.join(self.home, "ENABLED-test")
        if enabled:
            open(flag, "w").close()
        elif os.path.exists(flag):
            os.unlink(flag)
        handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
        try:
            with mock.patch.dict(self.pd.CFG, {"enabled_file": flag, "state_dir": self.home}), \
                    mock.patch.object(self.pd, "load_state", return_value={}), \
                    mock.patch.object(self.pd, "log", lambda *a, **k: None), \
                    mock.patch.object(self.pd, "Lock", side_effect=Reached):
                try:
                    self.pd.run(self._args(live))
                except Reached:
                    return "live"
                return "refused"
        finally:
            for s, h in handlers.items():
                signal.signal(s, h)

    def test_no_enabled_no_live_does_nothing(self):
        self.assertEqual(self._run(live=False, enabled=False), "refused")

    def test_runner_live_flag_proceeds_without_enabled(self):
        self.assertEqual(self._run(live=True, enabled=False), "live")

    def test_enabled_proceeds_without_live(self):
        self.assertEqual(self._run(live=False, enabled=True), "live")

    def test_runner_argv_is_the_only_live_door(self):
        import runner
        cfg = types.SimpleNamespace(pushdeploy_bin="/x/pushdeploy.py", systemd_run="/usr/bin/systemd-run")
        argv = runner.run_now_argv(cfg, {"args": {"repo": "tower"}}, NOW)
        self.assertEqual(argv.count("--live"), 1)
        self.assertEqual(argv[argv.index("run"):], ["run", "--live", "--repo", "tower"])
        src = (WORKBOARD / "runner.py").read_text(encoding="utf-8")
        self.assertEqual(src.count('"--live"'), 1)


if __name__ == "__main__":
    unittest.main()
