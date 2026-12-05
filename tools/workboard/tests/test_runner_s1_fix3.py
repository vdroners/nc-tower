"""WP-S1 round 3 runner regressions with temporary files and injected probes."""

import contextlib
import errno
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
