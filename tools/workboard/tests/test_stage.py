#!/usr/bin/env python3
"""
Unit tests for tools/workboard/stage.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_stage.py
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import collect
from stage import stage_for, version_ge


class TestVersionGe(unittest.TestCase):
    def test_basic_comparison(self):
        self.assertTrue(version_ge("5.0.97", "5.0.96"))
        self.assertTrue(version_ge("5.0.97", "5.0.97"))
        self.assertFalse(version_ge("5.0.96", "5.0.97"))

    def test_different_lengths(self):
        self.assertTrue(version_ge("5.0.100", "5.0.99"))
        self.assertFalse(version_ge("5.0.99", "5.0.100"))

    def test_bad_input(self):
        self.assertFalse(version_ge("", "1.0"))
        self.assertFalse(version_ge("1.0", ""))
        self.assertFalse(version_ge("abc", "1.0"))
        self.assertFalse(version_ge(None, "1.0"))
        self.assertFalse(version_ge("1.0", None))


class TestStageFailed(unittest.TestCase):
    def test_failed_status(self):
        result = stage_for({"done_status": "failed"})
        self.assertEqual(result["stage"], "failed")
        self.assertEqual(result["problem"], "failed")

    def test_error_status(self):
        result = stage_for({"done_status": "error"})
        self.assertEqual(result["stage"], "failed")

    def test_maxturns_status(self):
        result = stage_for({"done_status": "maxturns"})
        self.assertEqual(result["stage"], "failed")

    def test_incomplete_status(self):
        result = stage_for({"done_status": "incomplete"})
        self.assertEqual(result["stage"], "failed")

    def test_incomplete_with_suffix(self):
        result = stage_for({"done_status": "incomplete_unverified"})
        self.assertEqual(result["stage"], "failed")

    def test_claw_failed(self):
        result = stage_for({"claw_status": "failed"})
        self.assertEqual(result["stage"], "failed")

    def test_claw_throttled(self):
        result = stage_for({"claw_status": "throttled"})
        self.assertEqual(result["stage"], "failed")

    def test_merge_test_failure(self):
        result = stage_for({"merge_test_rc": 1, "merge_test_new_failures": 5})
        self.assertEqual(result["stage"], "failed")

    def test_no_code_guard(self):
        result = stage_for({"build_ok": True, "commits_not_on_main": 0})
        self.assertEqual(result["stage"], "failed")
        self.assertEqual(result["detail"], "no commits")

    def test_merged_wins_over_no_commits(self):
        result = stage_for({
            "build_ok": True,
            "commits_not_on_main": 0,
            "merged_marker": True,
        })
        self.assertEqual(result["stage"], "merged")
        self.assertIsNone(result["problem"])

    def test_deployed_wins_over_no_commits(self):
        result = stage_for({
            "build_ok": True,
            "commits_not_on_main": 0,
            "deployed_version": "1.2.3",
            "live_version": "1.2.3",
        })
        self.assertEqual(result["stage"], "deployed")



class TestFinishedReview(unittest.TestCase):
    def test_verdict_takes_precedence_over_no_commits(self):
        for verdict, expected in (("PASS", "verifying"), ("FIX NEEDED", "fix_needed"),
                                  ("pending", "gate")):
            with self.subTest(verdict=verdict):
                result = stage_for({
                    "build_ok": True,
                    "commits_not_on_main": 0,
                    "review_completed": True,
                    "newest_review_verdict": verdict,
                })
                self.assertEqual(result["stage"], expected)

    def test_review_run_id_overrides_legacy_build_kind(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs = Path(directory) / "jobs"
            reviews = jobs / "reviews"
            reviews.mkdir(parents=True)
            config = collect.Config.from_env({"WORKBOARD_JOBS_DIR": str(jobs), "WORKBOARD_CACHE": str(jobs / "cache.json")})
            cache = collect.FileCache(config.cache)
            now = 1000
            build = {
                "item": "task", "kind": "build", "status": "ok",
                "started_at": 100, "ended_at": 200, "commits_on_branch": 1,
            }
            review = {
                **build, "run_id": "20261217-120000-openclaw-rev-task-1234",
                "started_at": 300, "ended_at": 400, "commits_on_branch": 0,
            }
            records = [build, review]
            pending = collect._make_item("task", {}, records, config, cache, now)
            self.assertEqual(pending["stage"], "gate")

            verdict = reviews / "rev-task.md"
            verdict.write_text("VERDICT: FIX NEEDED\n")
            os.utime(verdict, (500, 500))
            needs_fix = collect._make_item("task", {}, records, config, cache, now)
            self.assertEqual(needs_fix["stage"], "fix_needed")

            verdict.write_text("VERDICT: PASS WITH NOTES\n")
            os.utime(verdict, (600, 600))
            passed = collect._make_item("task", {}, records, config, cache, now)
            self.assertEqual(passed["stage"], "verifying")

            (jobs / "merged").mkdir()
            (jobs / "merged" / "task.merged").touch()
            merged = collect._make_item("task", {}, records, config, cache, now)
            self.assertEqual(merged["stage"], "merged")



class TestHousekeepingCounts(unittest.TestCase):
    def test_collector_counts_housekeeping_and_real_items_by_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = collect.Config.from_env({"HOME": directory, "WORKBOARD_OPS_ROOT": str(home / "ops")})
            config.jobs_dir.mkdir()
            (config.jobs_dir / "queue.json").write_text(json.dumps({"jobs": [
                {"id": name, "state": "queued"} for name in (
                    "ft-digest-20261217-1200", "catalog-20261217", "weekly-report-20261217",
                    "fix-digest-render", "report-export",
                )
            ]}))
            runs = config.jobs_dir / "runs"
            runs.mkdir()
            for name in ("digest-failed", "real-failed"):
                (runs / (name + ".json")).write_text(json.dumps({
                    "item": name, "kind": "build", "status": "failed",
                    "started_at": 900, "ended_at": 950,
                }))
            with patch.object(collect.locks, "running_claw_jobs", return_value=[]):
                board = collect.collect_board(config, now=1000)

        items = {item["id"]: item for item in board["items"]}
        self.assertEqual({name for name, item in items.items() if item.get("housekeeping")}, {
            "digest-20261217-1200", "catalog-20261217", "weekly-report-20261217", "digest-failed",
        })
        self.assertEqual(items["fix-digest-render"]["stage"], "queued")
        self.assertEqual(items["real-failed"]["stage"], "failed")
        self.assertEqual(board["stage_counts"], {
            "queued": {"real": 2, "housekeeping": 3},
            "failed": {"real": 1, "housekeeping": 1},
        })


class TestSidecarHousekeepingSanitizer(unittest.TestCase):
    def _clean(self, items, counts):
        from sidecar.workboard import sanitize_workboard
        return sanitize_workboard({"schema": 1, "items": items, "stage_counts": counts})

    def test_valid_values_kept(self):
        out = self._clean([{"id": "digest-1", "stage": "queued", "housekeeping": True},
                           {"id": "real", "housekeeping": False}],
                          {"queued": {"real": 1, "housekeeping": 2}})
        self.assertIs(out["items"][0]["housekeeping"], True)
        self.assertIs(out["items"][1]["housekeeping"], False)
        self.assertEqual(out["stage_counts"], {"queued": {"real": 1, "housekeeping": 2}})

    def test_malformed_values_dropped_not_coerced(self):
        out = self._clean([{"id": "a", "housekeeping": "true"}, {"id": "b", "housekeeping": 1}],
                          {"queued": {"real": -1, "housekeeping": 2},
                           "failed": {"real": "3", "housekeeping": 1},
                           "gate": {"real": True, "housekeeping": 0},
                           "ok": {"real": 0, "housekeeping": 0, "extra": 5},
                           "bad": 7})
        self.assertNotIn("housekeeping", out["items"][0])
        self.assertNotIn("housekeeping", out["items"][1])
        self.assertEqual(out["stage_counts"], {"ok": {"real": 0, "housekeeping": 0}})

    def test_load_workboard_serves_fields(self):
        from sidecar.workboard import load_workboard
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "workboard.json"
            path.write_text(json.dumps({"schema": 1, "items": [{"id": "digest-1", "housekeeping": True}],
                                        "stage_counts": {"queued": {"real": 0, "housekeeping": 1}}}))
            board = load_workboard(path)["data"]
        self.assertIs(board["items"][0]["housekeeping"], True)
        self.assertEqual(board["stage_counts"], {"queued": {"real": 0, "housekeeping": 1}})


class TestFirstMatchWins(unittest.TestCase):
    def test_failed_beats_fix_needed(self):
        # done_status failed should win over fix_needed
        result = stage_for({
            "done_status": "failed",
            "newest_review_verdict": "FIX NEEDED"
        })
        self.assertEqual(result["stage"], "failed")

    def test_failed_beats_stalled(self):
        result = stage_for({
            "done_status": "failed",
            "running": True,
            "log_idle_s": 1000,
            "builder": "openclaw"
        })
        self.assertEqual(result["stage"], "failed")


class TestFixNeeded(unittest.TestCase):
    def test_fix_needed(self):
        result = stage_for({
            "newest_review_verdict": "FIX NEEDED",
            "build_started_after_review": False
        })
        self.assertEqual(result["stage"], "fix_needed")

    def test_fix_needed_with_build_after(self):
        result = stage_for({
            "newest_review_verdict": "FIX NEEDED",
            "build_started_after_review": True
        })
        # Should not be fix_needed since build started after review
        self.assertNotEqual(result["stage"], "fix_needed")


class TestStalled(unittest.TestCase):
    def test_openclaw_stalled_900s(self):
        result = stage_for({
            "running": True,
            "builder": "openclaw",
            "log_idle_s": 900,
            "build_ok": True
        })
        self.assertEqual(result["stage"], "stalled")

    def test_openclaw_not_stalled_899s(self):
        result = stage_for({
            "running": True,
            "builder": "openclaw",
            "log_idle_s": 899,
            "build_ok": True
        })
        self.assertNotEqual(result["stage"], "stalled")

    def test_grok_stalled_600s(self):
        result = stage_for({
            "running": True,
            "builder": "grok",
            "log_idle_s": 600
        })
        self.assertEqual(result["stage"], "stalled")

    def test_grok_not_stalled_599s(self):
        result = stage_for({
            "running": True,
            "builder": "grok",
            "log_idle_s": 599
        })
        self.assertNotEqual(result["stage"], "stalled")

    def test_backoff_rate_limit(self):
        result = stage_for({
            "running": True,
            "builder": "openclaw",
            "log_idle_s": 1000,
            "backoff": {"waited": 300, "total": 600}
        })
        self.assertEqual(result["stage"], "building")
        self.assertEqual(result["detail"], "waiting (rate limit)")


class TestOrphaned(unittest.TestCase):
    def test_orphaned(self):
        result = stage_for({"lock_pid_dead": True})
        self.assertEqual(result["stage"], "orphaned")


class TestBuilding(unittest.TestCase):
    def test_holds_build_slot(self):
        result = stage_for({"holds_build_slot": True})
        self.assertEqual(result["stage"], "building")

    def test_requeue_loop_alive(self):
        result = stage_for({
            "requeue_loop_alive": True,
            "done_status": "requeued"
        })
        self.assertEqual(result["stage"], "building")


class TestGate(unittest.TestCase):
    def test_gate_running(self):
        result = stage_for({"gate_running": True})
        self.assertEqual(result["stage"], "gate")

    def test_review_without_verdict(self):
        result = stage_for({"review_without_verdict": True})
        self.assertEqual(result["stage"], "gate")


class TestVerifying(unittest.TestCase):
    def test_build_ok_no_review(self):
        result = stage_for({"build_ok": True})
        self.assertEqual(result["stage"], "verifying")

    def test_stage_marker_verifying(self):
        result = stage_for({"stage_marker": "verifying"})
        self.assertEqual(result["stage"], "verifying")


class TestMergeTest(unittest.TestCase):
    def test_merge_test_running(self):
        result = stage_for({"merge_test_running": True})
        self.assertEqual(result["stage"], "merge_test")


class TestMerged(unittest.TestCase):
    def test_merged_marker(self):
        result = stage_for({"merged_marker": True})
        self.assertEqual(result["stage"], "merged")


class TestDeployed(unittest.TestCase):
    def test_deployed_version_match(self):
        result = stage_for({
            "stage_marker": "deployed 5.0.97",
            "deployed_version": "5.0.97",
            "live_version": "5.0.97"
        })
        self.assertEqual(result["stage"], "deployed")

    def test_deployed_lower_than_live(self):
        result = stage_for({
            "stage_marker": "deployed 5.0.99",
            "deployed_version": "5.0.99",
            "live_version": "5.0.100"
        })
        self.assertEqual(result["stage"], "deployed")

    def test_deployed_higher_than_live(self):
        # Marker is higher than live, so not deployed yet
        result = stage_for({
            "stage_marker": "deployed 5.0.100",
            "deployed_version": "5.0.100",
            "live_version": "5.0.99"
        })
        self.assertNotEqual(result["stage"], "deployed")


class TestQueuedAndHeld(unittest.TestCase):
    def test_queued(self):
        result = stage_for({"queue_state": "queued"})
        self.assertEqual(result["stage"], "queued")

    def test_held(self):
        result = stage_for({"queue_state": "held"})
        self.assertEqual(result["stage"], "held")


class TestEmptyDict(unittest.TestCase):
    def test_empty_dict_defaults_to_queued(self):
        result = stage_for({})
        self.assertEqual(result["stage"], "queued")
        self.assertEqual(result["detail"], "no evidence")


if __name__ == "__main__":
    unittest.main()