#!/usr/bin/env python3
"""Synthetic end-to-end tests for the Work Board collector assembler."""

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT))
import collect


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.ops = self.root / "ops"
        self.jobs = self.home / "claude-jobs"
        self.jobs.mkdir(parents=True)
        self.ops.mkdir()
        self.old_env = os.environ.copy()
        os.environ.update({"HOME": str(self.home), "WORKBOARD_OPS_ROOT": str(self.ops)})
        self.now = datetime(2026, 11, 30, 14, 55).astimezone().timestamp()
        # Host /proc and live pids must not leak into a temp HOME/ops run.
        self.pids = mock.patch.object(collect.locks, "pid_alive", return_value=False)
        self.claw = mock.patch.object(collect.locks, "running_claw_jobs", return_value=[])
        self.pids.start()
        self.claw.start()

    def tearDown(self):
        self.claw.stop()
        self.pids.stop()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def config(self):
        return collect.Config.from_env()

    def fixture(self, status="failed", log_text="RATE-LIMITED attempt 2 waited 4 of 30 s\n"):
        stamp = "2026-11-30 14:55:00"
        log = self.home / "claw-jobs" / "demo.log"
        log.parent.mkdir(parents=True)
        log.write_text(log_text)
        (self.jobs / "done.log").write_text(
            f"{stamp} openclaw demo-kimi-a2 {log} status={status} reason=rate_limited\n")
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "fu.state.json").write_text(json.dumps({
            "id": "fu", "rows": [
                {"id": "running-demo", "state": "STARTED"},
                {"id": "waiting-demo", "state": "held", "title": "Synthetic queued item"},
            ]}))
        (self.jobs / ".lock").write_text("999999\n")
        (self.jobs / ".lock.name").write_text("openclaw:orphan-demo\n")
        return log

    def test_schema_window_and_helpers(self):
        log = self.fixture()
        with mock.patch.object(collect.stage, "stage_for", wraps=collect.stage.stage_for) as stage_for, \
             mock.patch.object(collect.percent, "percent_for", wraps=collect.percent.percent_for) as percent_for:
            board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["schema"], 1)
        self.assertEqual(set(board), {"schema", "generated_at", "collector", "claude", "slots",
                                      "queues", "items", "providers", "needs_sarge", "ledger"})
        demo = next(item for item in board["items"] if item["id"] == "demo")
        self.assertEqual(demo["stage"], "failed")
        self.assertEqual(demo["problem"], "failed")
        self.assertEqual(demo["reason"], "rate_limited")
        self.assertTrue(any(item["stage"] == "orphaned" for item in board["items"]))
        self.assertTrue(any(item["stage"] == "held" for item in board["items"]))
        self.assertEqual(board["queues"][0]["remaining"], 1)
        self.assertTrue(stage_for.called)
        self.assertTrue(percent_for.called)
        self.assertLessEqual(log.stat().st_size, collect.TAIL_BYTES)
        old_log = self.home / "claw-jobs/old-ok.log"
        old_log.write_text("")
        with (self.jobs / "done.log").open("a") as handle:
            handle.write(f"2026-11-29 14:00:00 openclaw old-ok {old_log} status=ok\n")
            handle.write(f"2026-11-29 14:00:00 openclaw old-failed {old_log} status=failed\n")
        board = collect.collect_board(self.config(), now=self.now)
        ids = {item["id"] for item in board["items"]}
        self.assertIn("old-failed", ids)
        self.assertNotIn("old-ok", ids)

    def test_atomic_replace_mode_and_stdout(self):
        self.fixture()
        target = self.ops / "state" / "workboard.json"
        target.parent.mkdir()
        target.write_text("old")
        target.chmod(0o600)
        board = collect.collect_board(self.config(), now=self.now)
        with mock.patch("os.replace", wraps=os.replace) as replace:
            collect.write_board(board, target)
        self.assertTrue(replace.called)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(json.loads(target.read_text())["schema"], 1)
        self.assertEqual(list(target.parent.glob("*.tmp")), [])
        bad_ops = self.root / "missing" / "read-only"
        os.environ["WORKBOARD_OPS_ROOT"] = str(bad_ops)
        os.environ.pop("WORKBOARD_BOARD_PATH", None)
        with mock.patch("sys.stdout", new=io.StringIO()) as stdout:
            self.assertEqual(collect.main(["--once", "--stdout"]), 0)
            self.assertEqual(json.loads(stdout.getvalue())["schema"], 1)
        self.assertFalse(bad_ops.exists())

    def test_run_record_and_cache_reuse(self):
        self.fixture(status="ok")
        runs = self.jobs / "runs"
        runs.mkdir()
        record = {"run_id": "run-1", "item": "demo-kimi-a2", "kind": "build",
                  "builder": "openclaw", "model": "synthetic/model", "provider": "synthetic",
                  "branch": "claw/demo", "status": "ok", "started_at": "2026-11-30T22:30:00+00:00",
                  "ended_at": "2026-11-30T22:55:00+00:00", "commits_on_branch": 1}
        (runs / "run-1.json").write_text(json.dumps(record))
        first = collect.collect_board(self.config(), now=self.now)
        demo = next(item for item in first["items"] if item["id"] == "demo")
        self.assertEqual(demo["model"], "synthetic/model")
        self.assertEqual(demo["branch"], "claw/demo")
        self.assertTrue((self.home / ".cache/workboard/state.json").is_file())
        with mock.patch.object(collect.donelog, "read_tail", side_effect=AssertionError("cache miss")):
            second = collect.collect_board(self.config(), now=self.now + 1)
        self.assertEqual(second["items"], first["items"])

    def test_bad_fixtures_do_not_abort(self):
        (self.jobs / "done.log").write_text("not a done row\n")
        (self.jobs / "queue.json").write_text("[]")
        (self.jobs / "needs-sarge.jsonl").write_text("not-json\n")
        board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["items"], [])
        self.assertEqual(board["slots"], {"used": 0, "max": 3})

    def test_once_writes_schema_v1(self):
        self.fixture()
        target = self.ops / "state" / "workboard.json"
        self.assertFalse(target.exists())
        self.assertEqual(collect.main(["--once"]), 0)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        written = json.loads(target.read_text())
        self.assertEqual(written["schema"], 1)
        self.assertNotIn("_ended", json.dumps(written))
        self.assertNotIn("_active", json.dumps(written))

    def test_stale_started_loses_to_done_log(self):
        stamp = "2026-11-30 14:50:00"
        log = self.home / "claw-jobs" / "stale.log"
        log.parent.mkdir(parents=True)
        log.write_text("finished\n")
        (self.jobs / "done.log").write_text(
            "%s grok grok-stale-item %s status=ok\n" % (stamp, log))
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({
            "id": "q", "rows": [{"id": "grok-stale-item", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "stale-item")
        self.assertEqual(item["stage"], "verifying")
        self.assertNotEqual(item["stage"], "building")

    def test_gate_name_is_not_building(self):
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            (self.jobs / ".lock").write_text("4242\n")
            (self.jobs / ".lock.name").write_text("cursor:revc1-demo-gate\n")
            board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "demo-gate")
        self.assertEqual(item["stage"], "gate")
        self.assertEqual(item["builder_label"], "Cursor")

    def test_secret_paths_are_not_opened(self):
        secret = self.home / ".secrets" / "key"
        secret.parent.mkdir()
        secret.write_text("RATE-LIMITED attempt 1 waited 1 of 9 s\nsk-supersecretvalue\n")
        stamp = "2026-11-30 14:55:00"
        (self.jobs / "done.log").write_text(
            "%s openclaw secret-job %s status=requeued reason=rate_limited\n" % (stamp, secret))
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "fu.state.json").write_text(json.dumps({
            "id": "fu", "rows": [{"id": "secret-job", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        blob = json.dumps(board)
        self.assertNotIn("sk-supersecretvalue", blob)
        self.assertNotIn("supersecret", blob)
        item = next(row for row in board["items"] if row["id"] == "secret-job")
        self.assertEqual(item["now"], "Working (no detail)")
        self.assertNotEqual(item["now"], "Waiting on rate limit (1/9 s)")


if __name__ == "__main__":
    unittest.main()
