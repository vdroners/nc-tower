"""WP-S1 fix round 2 at the runner (rev-wp-s1 re-review F1-F4, F6-F8; items S1-S7).

Each test names the item it pins (s1..s7). Synthetic fixtures only: probes,
the launcher, the clock and the wake notifier are injected. No test reaches
the real webhook, the real gateway, a real approval file or ~/claude-jobs.
"""

import contextlib
import errno
import fcntl
import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner  # noqa: E402
import test_runner  # noqa: E402
import test_runner_s1 as s1  # noqa: E402
import test_runner_s1_fix as fix1  # noqa: E402  (module import: its classes are not re-collected)

NOW = s1.NOW
resolve_until = s1.resolve_until
REAL_WRITE = os.write
UNIT_DIR = Path(__file__).resolve().parents[1] / "launcher" / "systemd"


class Kill(BaseException):
    """Stands in for the process dying mid-ingest (not an Exception)."""


def one_byte_writes(fd, data):
    return REAL_WRITE(fd, bytes(data)[:1])


def _fd_path(fd):
    try:
        return os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return ""


def failing_writes_for(path, mode):
    """os.write that fails only for the fd open on ``path``.

    zero: returns 0 (no progress). short_then_error: the first call writes one
    byte, the remainder raises EIO.
    """
    target = str(path)

    def write(fd, data):
        if _fd_path(fd) != target:
            return REAL_WRITE(fd, data)
        if mode == "zero":
            return 0
        if bytes(data)[:1] == b"{":
            return REAL_WRITE(fd, bytes(data)[:1])
        raise OSError(errno.EIO, "injected")

    return write


# ---------------------------------------------------------------- S1 short writes

class S1ShortWriteTest(fix1.FixBase):
    def test_s1_one_byte_per_call_still_writes_whole_lines_and_files(self):
        line = json.dumps({"outcome": "ok", "pad": "x" * 300})
        target = self.tmp / "append.log"
        with mock.patch("os.write", one_byte_writes):
            runner._append_line(target, line)
            runner._atomic_json(self.tmp / "out" / "a.json", {"k": "v" * 200})
        self.assertEqual(target.read_text(encoding="utf-8"), line + "\n")
        self.assertEqual(json.loads((self.tmp / "out" / "a.json").read_text(encoding="utf-8")), {"k": "v" * 200})

    def test_s1_one_byte_per_call_end_to_end_resume(self):
        self.board()
        rec = self.confirmed("pushdeploy_resume", {})
        with mock.patch("os.write", one_byte_writes):
            name, outcome = self.run_one(rec)
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(self.done(name)["ok"])
        self.assertEqual([line["outcome"] for line in self.audit() if line.get("uuid") == name], ["started", "ok"])
        self.assertEqual(self.mirror()[-1]["outcome"], "ok")

    def test_s1_audit_started_false_on_zero_or_short_then_error(self):
        for mode in ("zero", "short_then_error"):
            self.cfg.audit_log.parent.mkdir(parents=True, exist_ok=True)
            self.cfg.audit_log.touch()
            err = io.StringIO()
            with contextlib.redirect_stderr(err), \
                    mock.patch("os.write", failing_writes_for(self.cfg.audit_log, mode)):
                ok = runner._audit_started(self.cfg, self.record("pushdeploy_resume", {}), "u-1")
            self.assertIs(ok, False, mode)
            self.assertIn("workboard-runner: audit log unavailable", err.getvalue())

    def test_s1_guarded_verbs_refuse_without_mutating_on_incomplete_write(self):
        for mode in ("zero", "short_then_error"):
            with self.subTest(mode=mode):
                path, row = self.flag_file()
                self.board(flags=[row])
                recs = [
                    self.confirmed("pushdeploy_resume", {}, idempotency_key=f"{mode}-1"),
                    self.confirmed("pushdeploy_run_now", {"repo": "gcs"}, idempotency_key=f"{mode}-2"),
                    self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}, idempotency_key=f"{mode}-3"),
                    self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                                   idempotency_key=f"{mode}-4"),
                ]
                self.cfg.audit_log.parent.mkdir(parents=True, exist_ok=True)
                self.cfg.audit_log.touch()
                with contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch("os.write", failing_writes_for(self.cfg.audit_log, mode)):
                    for rec in recs:
                        name, outcome = self.run_one(rec)
                        self.assertEqual(outcome["reason"], "audit_unavailable", rec["verb"])
                        self.assertEqual(self.done(name)["reason"], "audit_unavailable")
                self.assertFalse(self.cfg.pushdeploy_enabled.exists())
                self.assertEqual(self.argvs, [])
                self.assertTrue(path.exists())
                self.assertIsNone(self.approval())


# ---------------------------------------------------------------- S2 at-least-once ingest

class S2IngestTest(fix1.FixBase):
    def line(self, verb, outcome="queued"):
        runner.allowlist().append_audit(self.cfg.audit_mirror, {"at": "2023-11-14T22:13:20Z", "source": "sidecar",
                                                                "verb": verb, "outcome": outcome})

    def verbs(self):
        if not self.cfg.audit_log.is_file():
            return []
        return [line.get("verb") for line in self.audit() if line.get("source") == "sidecar"]

    def test_s2_interrupt_after_first_line_loses_nothing(self):
        for verb in ("ack_problem", "mark_grade", "move_builder"):
            self.line(verb)
        real = runner._append_line
        calls = []

        def dying(path, text):
            calls.append(text)
            if len(calls) == 2:
                raise Kill()
            return real(path, text)

        with mock.patch.object(runner, "_append_line", dying):
            with self.assertRaises(Kill):
                runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(self.verbs(), ["ack_problem"])
        # A fresh runner process, same files.
        self.cfg = runner.Config(**{**self.cfg.__dict__})
        runner.ingest_sidecar_audit(self.cfg)
        got = self.verbs()
        self.assertEqual(set(got), {"ack_problem", "mark_grade", "move_builder"})
        self.assertEqual(got.count("mark_grade"), 1)
        self.assertEqual(got.count("move_builder"), 1)
        self.assertIn(got.count("ack_problem"), (1, 2))  # at-least-once: a duplicate is allowed

    def test_s2_failed_append_advances_only_past_appended_lines(self):
        for verb in ("ack_problem", "mark_grade", "move_builder"):
            self.line(verb)
        real = runner._append_line
        calls = []

        def failing(path, text):
            calls.append(text)
            if len(calls) == 2:
                raise OSError(errno.EIO, "injected")
            return real(path, text)

        with contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(runner, "_append_line", failing):
                self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 1)
        runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(self.verbs(), ["ack_problem", "mark_grade", "move_builder"])

    def test_s2_completed_ingest_is_not_repeated(self):
        for verb in ("ack_problem", "mark_grade", "move_builder"):
            self.line(verb)
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 3)
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
        self.cfg = runner.Config(**{**self.cfg.__dict__})
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
        self.assertEqual(self.verbs(), ["ack_problem", "mark_grade", "move_builder"])

    def test_s2_shrunk_or_replaced_mirror_resets(self):
        self.line("ack_problem")
        self.line("mark_grade")
        runner.ingest_sidecar_audit(self.cfg)
        self.cfg.audit_mirror.write_text("", encoding="utf-8")  # shrunk in place
        self.line("move_builder")
        runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(self.verbs(), ["ack_problem", "mark_grade", "move_builder"])
        # Replaced by a new file (new inode) that is longer than the cursor offset.
        fresh = self.cfg.audit_mirror.with_name("audit.new")
        rows = [{"at": "2023-11-14T22:13:20Z", "source": "sidecar", "verb": v, "outcome": "queued"}
                for v in ("requeue_findings", "pushdeploy_pause", "revoke_overage")]
        fresh.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        os.replace(fresh, self.cfg.audit_mirror)
        runner.ingest_sidecar_audit(self.cfg)
        runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(self.verbs()[3:], ["requeue_findings", "pushdeploy_pause", "revoke_overage"])

    def test_s2_docstring_promises_at_least_once(self):
        doc = runner.ingest_sidecar_audit.__doc__ or ""
        self.assertIn("at-least-once", doc)
        self.assertNotIn("never ingested twice", doc)


# ---------------------------------------------------------------- S3 ingest without a queued command

class S3IngestOnlyTest(fix1.FixBase):
    def sidecar_line(self, verb="ack_problem"):
        runner.allowlist().append_audit(self.cfg.audit_mirror, {"at": "2023-11-14T22:13:20Z", "source": "sidecar",
                                                                "verb": verb, "outcome": "refused",
                                                                "reason": "never_account"})

    def sidecar_verbs(self):
        if not self.cfg.audit_log.is_file():
            return []
        return [line.get("verb") for line in self.audit() if line.get("source") == "sidecar"]

    def test_s3_ingest_only_ingests_and_processes_no_pending_command(self):
        self.board()
        name = self.plant(self.record("pushdeploy_pause", {}))
        self.sidecar_line()
        with mock.patch.object(runner, "config_from_env", lambda *a, **k: self.cfg):
            self.assertEqual(runner.main(["--ingest-only"]), 0)
        self.assertEqual(self.sidecar_verbs(), ["ack_problem"])
        self.assertTrue((self.commands / "pending" / f"{name}.json").is_file())
        self.assertFalse((self.commands / "done" / f"{name}.json").exists())
        self.assertTrue((self.cfg.audit_mirror.parent / ".ingest.lock").exists())

    def test_s3_default_argv_still_processes_pending(self):
        self.board()
        name = self.plant(self.record("pushdeploy_pause", {}))
        with mock.patch.object(runner, "config_from_env", lambda *a, **k: self.cfg):
            self.assertEqual(runner.main([]), 0)
        self.assertTrue(self.done(name)["ok"])

    def test_s3_held_ingest_lock_skips_quietly(self):
        self.sidecar_line()
        lock = self.cfg.audit_mirror.parent / ".ingest.lock"
        fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
            self.assertEqual(self.sidecar_verbs(), [])
            self.assertEqual(err.getvalue(), "")
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 1)
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
        self.assertEqual(self.sidecar_verbs(), ["ack_problem"])

    def test_s3_concurrent_ingest_during_an_ingest_adds_no_duplicate(self):
        for verb in ("ack_problem", "mark_grade"):
            self.sidecar_line(verb)
        real = runner._append_line
        nested = []

        def append_and_race(path, text):
            if not nested:
                nested.append(runner.ingest_sidecar_audit(self.cfg))  # the timer fires mid-ingest
            return real(path, text)

        with mock.patch.object(runner, "_append_line", append_and_race):
            runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(nested, [0])
        runner.ingest_sidecar_audit(self.cfg)
        self.assertEqual(self.sidecar_verbs(), ["ack_problem", "mark_grade"])

    @staticmethod
    def keys(text):
        out = {}
        section = None
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1]
                continue
            key, sep, value = line.partition("=")
            assert sep and section, raw
            out[(section, key)] = value
        return out

    def test_s3_unit_templates_parse_and_use_ingest_only(self):
        service_text = (UNIT_DIR / "workboard-audit-ingest.service").read_text(encoding="utf-8")
        timer_text = (UNIT_DIR / "workboard-audit-ingest.timer").read_text(encoding="utf-8")
        service, timer = self.keys(service_text), self.keys(timer_text)
        self.assertEqual(service[("Service", "Type")], "oneshot")
        self.assertEqual(service[("Service", "ExecStart")],
                         "/usr/bin/python3 @INSTALL_REPO@/tools/workboard/runner.py --ingest-only")
        self.assertEqual(service[("Service", "WorkingDirectory")], "@INSTALL_HOME@")
        self.assertNotIn(("Service", "User"), service)
        self.assertNotIn(("Service", "Group"), service)
        self.assertEqual(timer[("Timer", "OnBootSec")], "2min")
        self.assertEqual(timer[("Timer", "OnUnitActiveSec")], "60s")
        self.assertEqual(timer[("Timer", "AccuracySec")], "10s")
        self.assertEqual(timer[("Timer", "Unit")], "workboard-audit-ingest.service")
        self.assertEqual(timer[("Install", "WantedBy")], "timers.target")
        for line in (service_text + timer_text).splitlines():
            if "/media/4TB" in line:
                self.assertTrue(line.lstrip().startswith("#"), line)
        self.assertNotIn("systemctl", service_text + timer_text)


# ---------------------------------------------------------------- S5 clock after the lock

class S5ClockTest(fix1.FixBase):
    def waiting_lock(self, jump):
        """The overage lock, with the clock moving ``jump`` seconds while we wait for it."""
        clock = {"t": NOW}
        self.cfg.now = lambda: clock["t"]
        real = runner._overage_lock

        @contextlib.contextmanager
        def waited(cfg):
            clock["t"] = NOW + jump
            with real(cfg) as fd:
                yield fd

        return mock.patch.object(runner, "_overage_lock", waited)

    def test_s5_live_approval_expiring_in_the_wait_vs_board_on_is_stale(self):
        self.board(accounts=self.on_accounts(NOW + 60))
        self.plant_approval(NOW + 60)
        before = (self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8")
        rec = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")})
        with self.waiting_lock(120):
            name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_overage")
        self.assertEqual((self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8"), before)

    def test_s5_live_approval_expiring_in_the_wait_is_no_approval(self):
        self.board()  # board says off
        self.plant_approval(NOW + 60)  # live at the old clock, lapsed once the lock is held
        rec = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")})
        with self.waiting_lock(120):
            name, outcome = self.run_one(rec)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["result"]["outcome"], "approved")
        self.assertIsNone(outcome["result"]["replaced_until"])
        self.assertEqual(outcome["result"]["duration_s"], 2 * 3600 - 120)
        self.assertEqual(self.approval()["at"], runner._iso(NOW + 120))

    def test_s5_shorten_whose_until_passed_in_the_wait_is_until_past(self):
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        rec = self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+1m")})
        before = (self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8")
        with self.waiting_lock(120):
            name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "until_past")
        self.assertNotEqual(outcome.get("outcome"), "adjusted")
        self.assertEqual((self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.cfg.approvals_dir.iterdir() if p.name.endswith(".tmp")], [])
        self.assertNotIn("adjusted", [line.get("outcome") for line in self.mirror()])


# ---------------------------------------------------------------- S6 malformed stored verb

class S6MalformedVerbTest(fix1.FixBase):
    def test_s6_bad_verb_types_are_refused_and_the_pass_continues(self):
        self.board()
        bad = {}
        for n, verb in enumerate((["x"], {"v": 1}, 7, None), start=1):
            rec = self.record("pushdeploy_pause", {}, idempotency_key=f"bad-{n}",
                              requested_at=f"2026-11-30T17:00:0{n}Z")
            rec["verb"] = verb
            bad[self.plant(rec, n=n)] = verb
        good = self.plant(self.record("pushdeploy_pause", {}, idempotency_key="good",
                                      requested_at="2026-11-30T18:00:00Z"), n=9)
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        self.cfg.pushdeploy_enabled.write_text("", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            outcomes = runner.process_pending(self.cfg)
        self.assertEqual([o["uuid"] for o in outcomes], list(bad) + [good])
        for outcome in outcomes[:4]:
            self.assertIn(outcome["reason"], ("bad_type:verb", "invalid_command"), outcome)
            self.assertFalse(self.done(outcome["uuid"])["ok"])
        self.assertTrue(outcomes[4]["ok"], outcomes[4])
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        audited = {line.get("uuid") for line in self.audit()}
        self.assertTrue(set(bad) <= audited, audited)
        self.assertEqual(list((self.commands / "processing").iterdir()), [])

    def test_s6_post_step_exception_is_logged_and_the_pass_continues(self):
        self.board()
        first = self.plant(self.record("pushdeploy_pause", {}, idempotency_key="p1",
                                       requested_at="2026-11-30T17:00:00Z"), n=1)
        second = self.plant(self.record("pushdeploy_pause", {}, idempotency_key="p2",
                                        requested_at="2026-11-30T17:00:01Z"), n=2)
        real = runner._audit
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom " + fix1.SECRET)
            return real(*args, **kwargs)

        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(runner, "_audit", flaky):
            outcomes = runner.process_pending(self.cfg)
        self.assertEqual([o["uuid"] for o in outcomes], [first, second])
        self.assertTrue(self.done(first)["ok"])
        self.assertTrue(self.done(second)["ok"])
        self.assertEqual(list((self.commands / "processing").iterdir()), [])
        self.assertIn("workboard-runner: audit step failed", err.getvalue())
        self.assertNotIn(fix1.SECRET, err.getvalue())
        self.assertNotIn("boom", err.getvalue())

    def test_s6_wake_ignores_a_non_str_verb(self):
        for verb in (["approve_overage"], {"approve_overage": 1}, 3, None):
            runner._wake(self.cfg, {"verb": verb}, True, "ok", None, {})
            runner._wake(self.cfg, {"verb": verb}, False, "refused", "x", None)
        self.assertEqual(self.notices, [])


# ---------------------------------------------------------------- S7 notifier return value

class S7WakeReturnTest(fix1.FixBase):
    def wake_with(self, notify):
        self.cfg.notify = notify
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            runner._wake(self.cfg, self.record("pushdeploy_resume", {}), True, "ok", None, {})
        return err.getvalue()

    def test_s7_non_2xx_or_none_warns_200_does_not(self):
        for value, warns in ((503, True), (None, True), (200, False), (299, False), (300, True), (199, True)):
            text = self.wake_with(lambda value=value, **kwargs: value)
            self.assertEqual("workboard-runner: wake notice failed" in text, warns, value)

    def test_s7_raising_notifier_warns_once(self):
        def boom(**kwargs):
            raise RuntimeError("hook down")

        text = self.wake_with(boom)
        self.assertEqual(text.count("wake notice failed"), 1)
        self.assertNotIn("hook down", text)

    def test_s7_outcome_unchanged_on_a_503(self):
        self.board()
        self.cfg.notify = lambda **kwargs: 503
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(self.cfg.pushdeploy_enabled.exists())
        self.assertEqual(len(re.findall("wake notice failed", err.getvalue())), 1)


if __name__ == "__main__":
    unittest.main()
