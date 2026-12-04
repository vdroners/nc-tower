#!/usr/bin/env python3
"""WP-D2 pipeline and triage block tests (bounded reads, cleared flags, FU item gone)."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT))
import collect
import pipeline
from sidecar.workboard import sanitize_workboard

NOW = datetime(2026, 12, 3, 14, 30).astimezone().timestamp()
REALISTIC = "alf51-p1-oest-fix-r2"


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.jobs = Path(self.temp.name) / "claude-jobs"
        for sub in ("queue", "reviews", "triage"):
            (self.jobs / sub).mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def queue(self, rows):
        (self.jobs / "queue" / "queue.json").write_text(json.dumps({"jobs": rows}))

    def job(self, name, status="finished", builder="codex", **extra):
        row = {"name": name, "status": status, "builder": builder, "model": "m",
               "launched_at": "2026-12-03 13:00:00", "finished_at": "2026-12-03 13:20:00"}
        row.update(extra)
        return row

    def test_counts_families_and_newest_verdict(self):
        self.queue([self.job("wp-u0", builder="cc"), self.job("rev-wp-u0", builder="cursor"),
                    self.job(REALISTIC), self.job("rev-" + REALISTIC, builder="cc", status="queued")])
        reviews = self.jobs / "reviews"
        (reviews / "rev-wp-u0.md").write_text("VERDICT: FIX NEEDED\n")
        (reviews / "rev-wp-u0.r1.md").write_text("VERDICT: PASS WITH NOTES\n\nbody")
        os.utime(reviews / "rev-wp-u0.md", (NOW - 500, NOW - 500))
        os.utime(reviews / "rev-wp-u0.r1.md", (NOW - 100, NOW - 100))
        (self.jobs / "queue" / "chains.json").write_text(json.dumps({"jobs": {
            "wp-u0": {"in_flight": True, "kind": "fix", "builder": "cc", "model": "sonnet", "next": "rev-wp-u0"},
            "idle": {"in_flight": False}}}))
        block = pipeline.build_pipeline(self.jobs, read_json, NOW)
        self.assertEqual(block["counts"]["by_status"], {"finished": 3, "queued": 1})
        self.assertEqual(block["in_flight"], [{"id": "wp-u0", "kind": "fix", "builder": "cc",
                                               "model": "sonnet", "next": "rev-wp-u0"}])
        items = {row["id"]: row for row in block["items"]}
        self.assertNotIn("rev-wp-u0", items)
        self.assertEqual(items["wp-u0"]["verdict"], "PASS WITH NOTES")
        self.assertEqual(items["wp-u0"]["builder_family"], "claude")
        self.assertEqual(items["wp-u0"]["reviewer_family"], "cursor")
        self.assertEqual(items[REALISTIC]["reviewer_family"], "claude")
        self.assertIsNone(items[REALISTIC]["verdict"])
        self.assertTrue(items["wp-u0"]["ended_at"].startswith("2026-12-03T13:20:00"))

    def test_superseded_flag(self):
        self.queue([self.job("a-r1", status="failed"), self.job("a-r2"), self.job("b-fix-r1"),
                    self.job("b", status="finished"), self.job("c", note="Superseded by c2")])
        items = {r["id"]: r for r in pipeline.build_pipeline(self.jobs, read_json, NOW)["items"]}
        self.assertTrue(items["a-r1"]["superseded"])
        self.assertFalse(items["a-r2"]["superseded"])
        self.assertTrue(items["b"]["superseded"])
        self.assertTrue(items["c"]["superseded"])

    def test_absent_files_give_absent_blocks(self):
        self.assertIsNone(pipeline.build_pipeline(self.jobs, read_json, NOW))
        (self.jobs / "triage").rmdir()
        self.assertIsNone(pipeline.build_triage(self.jobs))

    def test_cleared_flags_excluded_and_secret_scrubbed(self):
        triage = self.jobs / "triage"
        (triage / "STOP-alf51-a.md").write_text("# stop\n\nneeds Sarge\n")
        (triage / "STOP-alf51-b.md.cleared-20261203-0735").write_text("old")
        (triage / "PUSHDEPLOY-20261203-085401.md").write_text("# pushdeploy flag: rollback-gcs\n\nbad\n")
        (triage / "PUSHDEPLOY-old.md.cleared-1").write_text("old")
        (triage / "5042.md").write_text("not a flag")
        block = pipeline.build_triage(self.jobs)
        ids = sorted(flag["id"] for flag in block["flags"])
        self.assertEqual(ids, ["pushdeploy-20261203-085401", "stop-alf51-a"])
        kinds = {flag["id"]: flag["kind"] for flag in block["flags"]}
        self.assertEqual(kinds["stop-alf51-a"], "stop")
        reasons = {flag["id"]: flag["reason"] for flag in block["flags"]}
        self.assertEqual(reasons["stop-alf51-a"], "stop")
        self.assertEqual(reasons["pushdeploy-20261203-085401"], "pushdeploy flag: rollback-gcs")

    def test_digest_last_30_rows(self):
        rows = [json.dumps({"ts": f"2026-12-03 10:{i % 60:02d}:00", "job": f"j{i}", "level": "OK",
                            "reason": "ok", "next": "none"}) for i in range(100)]
        (self.jobs / "triage" / "suppressed.jsonl").write_text("\n".join(rows) + "\nnot json\n")
        digest = pipeline.build_triage(self.jobs)["digest"]
        self.assertEqual(len(digest), 30)
        self.assertEqual(digest[-1]["job"], "j99")

    def test_digest_tail_read_is_bounded(self):
        big = self.jobs / "triage" / "suppressed.jsonl"
        line = json.dumps({"ts": "t", "job": "x", "level": "OK", "reason": "r" * 100}) + "\n"
        big.write_text(line * 20000)  # ~2.3 MB
        reads = []
        real_open = open

        def spy(path, mode="r", *a, **k):
            handle = real_open(path, mode, *a, **k)
            if str(path).endswith("suppressed.jsonl"):
                orig = handle.read
                handle.read = lambda n=-1: (reads.append(n), orig(n))[1]
            return handle
        with mock.patch("builtins.open", spy):
            self.assertEqual(len(pipeline.build_triage(self.jobs)["digest"]), 30)
        self.assertTrue(reads and max(reads) <= pipeline.DIGEST_TAIL_BYTES)

    def test_large_directories_are_listed_not_opened(self):
        for i in range(1200):
            (self.jobs / "triage" / f"{5000 + i}.md").write_text("x")
            (self.jobs / "reviews" / f"rev-item{i}.md").write_text("VERDICT: PASS\n")
        self.queue([self.job("item7", builder="cc")])
        opened = []
        real_open = open

        def spy(path, *a, **k):
            opened.append(str(path))
            return real_open(path, *a, **k)
        with mock.patch("builtins.open", spy):
            block = pipeline.build_pipeline(self.jobs, read_json, NOW)
            pipeline.build_triage(self.jobs)
        review_opens = [p for p in opened if "/reviews/" in p]
        triage_opens = [p for p in opened if "/triage/" in p and not p.endswith("suppressed.jsonl")]
        self.assertEqual(len(review_opens), 1)
        self.assertEqual(triage_opens, [])
        self.assertEqual(block["items"][0]["verdict"], "PASS")

    def test_oversize_queue_is_skipped_by_collector_reader(self):
        path = self.jobs / "queue" / "queue.json"
        path.write_text('{"jobs": [' + '{"name":"x"},' * 400000 + '{"name":"y"}]}')
        self.assertGreater(path.stat().st_size, pipeline.JSON_MAX_BYTES)
        cache = collect.FileCache(Path(self.temp.name) / "cache.json")
        self.assertIsNone(collect._pipeline_json(path, cache))

    def test_sanitizer_keeps_blocks_and_ids(self):
        self.queue([self.job(REALISTIC, builder="cc")])
        (self.jobs / "triage" / "STOP-x.md").write_text("halt\n")
        board = {"schema": 1, "pipeline": pipeline.build_pipeline(self.jobs, read_json, NOW),
                 "triage": pipeline.build_triage(self.jobs)}
        out = sanitize_workboard(board)
        self.assertEqual(out["pipeline"]["items"][0]["id"], REALISTIC)
        self.assertEqual(out["pipeline"]["items"][0]["ended_at"], board["pipeline"]["items"][0]["ended_at"])
        self.assertIn("superseded", out["pipeline"]["items"][0])
        self.assertEqual(out["triage"]["flags"][0]["id"], "stop-x")
        self.assertNotIn("pipeline", sanitize_workboard({"schema": 1}))


class CollectorWiringTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.home, self.ops = root / "home", root / "ops"
        self.jobs = self.home / "claude-jobs"
        for sub in ("queue", "triage", "reviews"):
            (self.jobs / sub).mkdir(parents=True)
        self.ops.mkdir()
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "WORKBOARD_OPS_ROOT": str(self.ops)})
        self.env.start()
        for target, value in (("pid_alive", False), ("running_claw_jobs", [])):
            patcher = mock.patch.object(collect.locks, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.env.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_fu_queue_stop_file_raises_no_needs_sarge_item(self):
        (self.jobs / ".fu-queue.stop").touch()
        board = collect.collect_board(collect.Config.from_env(), now=NOW)
        self.assertNotIn("fu-queue-stopped", [row["id"] for row in board["needs_sarge"]])

    def test_board_carries_blocks_when_present_and_omits_when_absent(self):
        board = collect.collect_board(collect.Config.from_env(), now=NOW)
        self.assertNotIn("pipeline", board)
        (self.jobs / "triage" / "STOP-x.md").write_text("halt\n")
        (self.jobs / "triage" / "STOP-y.md.cleared-1").write_text("old")
        (self.jobs / "queue" / "queue.json").write_text(json.dumps({"jobs": [
            {"name": "wp-d2", "status": "launched", "builder": "cc", "launched_at": "2026-12-03 14:00:00"}]}))
        board = collect.collect_board(collect.Config.from_env(), now=NOW)
        self.assertEqual([f["id"] for f in board["triage"]["flags"]], ["stop-x"])
        self.assertEqual(board["pipeline"]["items"][0]["id"], "wp-d2")

    def test_collector_pass_stays_under_budget_with_large_state(self):
        for i in range(1200):
            (self.jobs / "triage" / f"{5000 + i}.md").write_text("x")
            (self.jobs / "reviews" / f"rev-item{i}.md").write_text("VERDICT: PASS\n")
        (self.jobs / "queue" / "queue.json").write_text(json.dumps({"jobs": [
            {"name": f"item{i}", "status": "finished", "builder": "cc",
             "launched_at": "2026-12-03 13:00:00", "finished_at": "2026-12-03 13:20:00"} for i in range(330)]}))
        started = time.monotonic()
        collect.collect_board(collect.Config.from_env(), now=NOW)
        self.assertLess(time.monotonic() - started, 8)  # same budget as test_armed


if __name__ == "__main__":
    unittest.main()
