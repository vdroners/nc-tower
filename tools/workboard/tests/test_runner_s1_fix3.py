"""WP-S1 round 3 runner regressions with temporary files and injected probes."""

import contextlib
import errno
import fcntl
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner  # noqa: E402
import test_runner_s1_fix as fix1  # noqa: E402
import test_runner_s1_fix2 as fix2  # noqa: E402


class AuditAppendTest(fix1.FixBase):
    def test_t1_failed_append_truncates_only_the_partial_record(self):
        path = self.cfg.audit_log
        runner._append_line(path, '{"outcome":"ok"}')
        original = path.read_bytes()
        with mock.patch("os.write", fix2.failing_writes_for(path, "short_then_error")):
            with self.assertRaises(OSError):
                runner._append_line(path, '{"outcome":"started"}')
        self.assertEqual(path.read_bytes(), original)

    def test_t1_fsync_failure_rolls_back_the_record(self):
        path = self.cfg.audit_log
        runner._append_line(path, '{"outcome":"ok"}')
        original = path.read_bytes()
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "injected")):
            with self.assertRaises(OSError):
                runner._append_line(path, '{"outcome":"started"}')
        self.assertEqual(path.read_bytes(), original)

    def test_t1_append_separates_a_torn_tail_from_the_new_line(self):
        path = self.cfg.audit_log
        path.write_bytes(b'{"outco')
        runner._append_line(path, '{"outcome":"ok"}')
        self.assertEqual(path.read_bytes(), b'{"outco\n{"outcome":"ok"}\n')

    def test_t1_concurrent_three_byte_writes_do_not_interleave(self):
        write = os.write
        path = self.cfg.audit_log
        barrier = threading.Barrier(2)
        entries = [{"id": i, "text": str(i) * 300} for i in range(2)]

        def short_write(fd, data):
            written = write(fd, data[:3])
            time.sleep(0.0001)  # let the other writer try between writes
            return written

        def append(entry):
            barrier.wait(timeout=5)
            runner._append_line(path, json.dumps(entry))

        with mock.patch("os.write", short_write), ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(append, entries))
        self.assertCountEqual([json.loads(line) for line in path.read_bytes().splitlines()], entries)

    def test_t1_all_guarded_verbs_refuse_without_leaving_a_torn_line(self):
        flag, row = self.flag_file()
        self.board(flags=[row])
        records = [
            self.confirmed("pushdeploy_resume", {}),
            self.confirmed("pushdeploy_run_now", {"repo": "gcs"}),
            self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}),
            self.confirmed("approve_overage", {"account": "p2", "until": fix1.resolve_until("@+2h")}),
        ]
        with contextlib.redirect_stderr(io.StringIO()), mock.patch(
            "os.write", fix2.failing_writes_for(self.cfg.audit_log, "short_then_error")
        ):
            for record in records:
                uid, outcome = self.run_one(record)
                self.assertEqual(outcome["reason"], "audit_unavailable", record["verb"])
                self.assertEqual(self.done(uid)["reason"], "audit_unavailable")
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        self.assertEqual(self.argvs, [])
        self.assertTrue(flag.exists())
        self.assertIsNone(self.approval())
        self.assertEqual(self.cfg.audit_log.read_bytes(), b"")

    def test_t1_ingest_retries_the_line_after_a_partial_canonical_append(self):
        mod = runner.allowlist()
        mod.append_audit(self.cfg.audit_mirror, {"source": "sidecar", "verb": "ack_problem"})
        cursor = self.cfg.audit_mirror.parent / ".audit-ingest.cursor"
        with contextlib.redirect_stderr(io.StringIO()), mock.patch(
            "os.write", fix2.failing_writes_for(self.cfg.audit_log, "short_then_error")
        ):
            self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
        self.assertEqual(json.loads(cursor.read_bytes())["offset"], 0)
        self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 1)
        self.assertEqual(self.audit(), [{"source": "sidecar", "verb": "ack_problem"}])
        self.assertEqual(json.loads(cursor.read_bytes())["offset"], self.cfg.audit_mirror.stat().st_size)

    def test_t1_ingest_cursor_stays_before_an_unterminated_mirror_tail(self):
        mirror = self.cfg.audit_mirror
        cursor = mirror.parent / ".audit-ingest.cursor"
        mirror.write_bytes(b"{" + b" " * 300)
        with mock.patch.object(runner, "INGEST_MAX_BYTES", 128):
            self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 0)
            self.assertEqual(json.loads(cursor.read_bytes())["offset"], 0)
            runner.allowlist().append_audit(mirror, {"source": "sidecar", "verb": "ack_problem"})
            self.assertEqual(runner.ingest_sidecar_audit(self.cfg), 1)
        self.assertEqual(self.audit(), [{"source": "sidecar", "verb": "ack_problem"}])


class CompletionRecoveryTest(fix1.FixBase):
    def strand(self, record):
        uid = self.plant(record)
        pending = self.commands / "pending" / f"{uid}.json"
        claimed = self.commands / "processing" / pending.name
        claimed.parent.mkdir(exist_ok=True)
        pending.rename(claimed)
        return uid, claimed

    def test_t2_failed_resume_completion_keeps_audit_and_later_pause_runs(self):
        self.board()
        record = self.confirmed("pushdeploy_resume", {}, idempotency_key="resume",
                                requested_at=runner._iso(fix1.NOW - 1))
        resume = self.plant(record)
        pause = self.plant(self.record("pushdeploy_pause", {}, idempotency_key="pause",
                                      requested_at=runner._iso(fix1.NOW)))
        write = os.write
        short_writes = []
        enabled_at_pause = []
        actions = runner._ACTIONS
        real_pause, real_resume = actions["pushdeploy_pause"], actions["pushdeploy_resume"]

        def write_with_failed_done(fd, data):
            if f"/tmp/.{resume}.json." not in fix2._fd_path(fd):
                return write(fd, data)
            if bytes(data).startswith(b"{"):
                short_writes.append(fd)
                return write(fd, data[:5])
            raise OSError(errno.EIO, "injected")

        def observe_pause(cfg, record, board):
            enabled_at_pause.append(cfg.pushdeploy_enabled.exists())
            return real_pause(cfg, record, board)

        stderr = io.StringIO()
        do_resume = mock.Mock(wraps=real_resume)
        with (mock.patch("os.write", write_with_failed_done),
              mock.patch.dict(actions, {"pushdeploy_resume": do_resume, "pushdeploy_pause": observe_pause}),
              contextlib.redirect_stderr(stderr)):
            outcomes = runner.process_pending(self.cfg)
            self.assertEqual([row["uuid"] for row in outcomes], [resume, pause])
            self.assertEqual(len(short_writes), 2)
            self.assertEqual(stderr.getvalue(), "workboard-runner: done publish failed\n")
            self.assertEqual(enabled_at_pause, [True])
            self.assertFalse(self.cfg.pushdeploy_enabled.exists())
            self.assertTrue(self.done(pause)["ok"])
            self.assertFalse((self.commands / "done" / f"{resume}.json").exists())
            self.assertTrue((self.commands / "processing" / f"{resume}.json").is_file())
            self.assertEqual([row["outcome"] for row in self.audit() if row["uuid"] == resume],
                             ["started", "ok"])
        with mock.patch.dict(actions, {"pushdeploy_resume": do_resume}):
            runner.process_pending(self.cfg)
        do_resume.assert_called_once()
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        self.assertEqual(self.done(resume), {
            "ok": False, "state": "unknown", "reason": "runner_interrupted",
            "finished_at": runner._iso(fix1.NOW), "idempotency_key": record["idempotency_key"],
            "requested_at": record["requested_at"],
        })
        recovered = [row for row in self.audit() if row["uuid"] == resume and row["outcome"] == "unknown"]
        self.assertEqual([row["reason"] for row in recovered], ["runner_interrupted"])
        self.assertEqual(list((self.commands / "processing").iterdir()), [])

    def test_t2_one_failed_publish_retries_after_audit(self):
        self.board()
        uid = self.plant(self.record("pushdeploy_pause", {}))
        publish = runner._atomic_json
        attempts = []

        def fail_once(path, payload, *, shared):
            attempts.append(path)
            self.assertEqual([(row["uuid"], row["outcome"]) for row in self.audit()], [(uid, "ok")])
            if len(attempts) == 1:
                raise OSError(errno.EIO, "injected")
            publish(path, payload, shared=shared)

        with mock.patch.object(runner, "_atomic_json", side_effect=fail_once):
            runner.process_pending(self.cfg)
        self.assertEqual(attempts, [self.commands / "done" / f"{uid}.json"] * 2)
        self.assertTrue(self.done(uid)["ok"])
        self.assertEqual(list((self.commands / "processing").iterdir()), [])

    def test_t2_recovery_removes_processing_when_done_already_exists(self):
        uid, claimed = self.strand(self.record("pushdeploy_pause", {}))
        done = self.commands / "done" / claimed.name
        original = {"ok": True, "result": {"enabled": False}}
        runner._atomic_json(done, original, shared=True)
        self.assertEqual(runner.process_pending(self.cfg), [])
        self.assertFalse(claimed.exists())
        self.assertEqual(self.done(uid), original)
        self.assertFalse(self.cfg.audit_log.exists())

    def test_t2_recovery_twice_is_a_noop_on_the_second_pass(self):
        uid, claimed = self.strand(self.record("pushdeploy_pause", {}, reason="user supplied"))
        runner.process_pending(self.cfg)
        self.assertFalse(claimed.exists())
        self.assertEqual(self.done(uid)["state"], "unknown")
        self.assertEqual([(row["outcome"], row["reason"]) for row in self.audit()],
                         [("unknown", "runner_interrupted")])
        before = self.cfg.audit_log.read_bytes()
        self.assertEqual(runner.process_pending(self.cfg), [])
        self.assertEqual(self.cfg.audit_log.read_bytes(), before)

    def test_t2_held_runner_lock_skips_recovery_ingest_and_pending(self):
        self.board()
        pending = self.plant(self.record("pushdeploy_pause", {}))
        _, claimed = self.strand(self.record("pushdeploy_pause", {}))
        runner.allowlist().append_audit(self.cfg.audit_mirror, {"source": "sidecar", "verb": "ack_problem"})
        with (self.commands / ".runner.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(runner.process_pending(self.cfg), [])
        self.assertTrue(claimed.is_file())
        self.assertTrue((self.commands / "pending" / f"{pending}.json").is_file())
        self.assertFalse(self.cfg.audit_log.exists())
        self.assertFalse((self.cfg.audit_mirror.parent / ".ingest.lock").exists())

    def test_t2_ingest_only_leaves_orphans_and_runs_under_a_held_runner_lock(self):
        _, claimed = self.strand(self.record("pushdeploy_pause", {}))
        runner.allowlist().append_audit(self.cfg.audit_mirror, {"source": "sidecar", "verb": "ack_problem"})
        with (self.commands / ".runner.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(runner, "config_from_env", return_value=self.cfg):
                self.assertEqual(runner.main(["--ingest-only"]), 0)
        self.assertTrue(claimed.is_file())
        self.assertEqual(self.audit(), [{"source": "sidecar", "verb": "ack_problem"}])
