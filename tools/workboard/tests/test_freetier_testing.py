#!/usr/bin/env python3
"""WP-D1: testing / summary / ladder derivation and the collector wiring.

Fixtures are trimmed copies of the live ~/claw/freetier/state files (no keys).
Run from repo root: python3 -m unittest tools/workboard/tests/test_freetier_testing.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
for extra in (ROOT, ROOT / "tools" / "workboard"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import collect
import tools.workboard.freetier_testing as ftt

NOW = 1796331000.0  # 2026-12-03, inside the fixture timeout windows

TEST_QUEUE = {
    "at": "2026-12-03 08:05:56",
    "order": ["gemma31b", "flint-latest"],
    "tier": [
        {"lane": "ernie", "rate": 0.7, "passes": 7, "jobs": 10,
         "model": "openrouter/baidu/ernie:free", "enabled": True},
        {"lane": "kimi", "rate": 0.8, "passes": 8, "jobs": 10,
         "model": "nvidia-trial/kimi", "enabled": True},
        {"lane": "prob8", "rate": 1.0, "passes": 8, "jobs": 8,
         "model": "nvidia/prob8", "enabled": True},
        {"lane": "off", "rate": 0.9, "passes": 9, "jobs": 10,
         "model": "x/off", "enabled": False},
    ],
}
PROBATION = {"version": 1, "lanes": {
    "prob8": {"last_kind": "pass", "consec_ok": 3},
    "kimi": {"last_kind": "quality_fail", "consec_ok": 0},
    "gemma31b": {"last_kind": "infra"},
    "flint-latest": {"last_kind": "infra", "consec_ok": 0},
    "ernie": {"last_kind": "pass", "consec_ok": 9},
}}
TIMEOUTS = {"version": 1, "lanes": {
    "kimi": {"consec_fail": 0, "timeouts": [NOW - 3600], "timeout_until": NOW + 40000,
             "probe_pending": True},
    "flint-latest": {"consec_fail": 1, "timeouts": []},
    "two": {"consec_fail": 0, "timeouts": [NOW - 86400, NOW - 3600], "timeout_until": NOW - 10,
            "probe_pending": True},
    "old": {"consec_fail": 0, "timeouts": [NOW - 9 * 86400], "timeout_until": 0},
}}
RESETS = {
    "gemini:g": {"kind": "daily", "reset_s": 55.0, "source": "log", "until": NOW + 55},
    "nvidia": {"kind": "rate_limit", "source": "probe", "until": NOW + 600},
}
CASCADE = [
    {"event": "limit", "action": "handoff", "job": "j1", "lane": "gemma31b",
     "reason": "daily exhaustion: hand off now", "t": "2026-12-03 12:27:03", "reset_s": 55.1},
    {"event": "limit", "action": "wait", "job": "j1", "lane": "glm53",
     "reason": "reset in 40s: wait", "t": "2026-12-03 12:30:00"},
    {"event": "limit", "action": "handoff", "job": "j1", "lane": "glm53",
     "reason": "rate_limit: hand off", "t": "2026-12-03 12:40:00"},
    {"event": "timeout", "lane": "laguna", "reason": "2 real failures", "t": "2026-12-03 08:20:07"},
]
QUEUE = {"jobs": [
    {"id": "j1", "state": "building", "run": {"kind": "build", "lane": "minimax"},
     "body": "SECRET BODY", "history": [1, 2, 3]},
    {"id": "j2", "state": "pending", "last_error": "waiting on lane"},
    {"id": "old", "state": "merged", "title": "big", "history": ["x"] * 50},
]}


def blocks(**over):
    args = dict(test_queue=TEST_QUEUE, probation=PROBATION, timeouts=TIMEOUTS,
                reset_cache=RESETS, cascade_rows=CASCADE, queue=ftt.slim_queue(QUEUE),
                lanes=[{"id": "minimax", "job": "j1"}, {"id": "kimi", "job": None}], now=NOW)
    args.update(over)
    return ftt.build_blocks(**args)


class DerivationTests(unittest.TestCase):
    def test_tiers_sorted_by_rank(self):
        tiers = blocks()["tiers"]
        self.assertEqual([t["lane"] for t in tiers], ["prob8", "off", "kimi", "ernie"])
        self.assertEqual([t["rank"] for t in tiers], [1, 2, 3, 4])

    def test_epoch_floats_to_iso(self):
        row = next(r for r in blocks()["resets"] if r["key"] == "nvidia")
        self.assertRegex(row["until"], r"^2026-12-0\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertEqual(row["remaining_s"], 600)
        self.assertRegex(blocks()["cascade"][0]["t"], r"^2026-12-03T12:27:03-08:00$")

    def test_missing_file_means_block_absent(self):
        out = blocks(test_queue=None, probation=None, timeouts=None, reset_cache=None,
                     cascade_rows=None, queue=None)
        self.assertEqual(out, {})
        out = blocks(reset_cache=None, cascade_rows=None)
        self.assertNotIn("resets", out)
        self.assertNotIn("cascade", out)
        self.assertIn("tiers", out)

    def test_probation_eight_of_ten(self):
        row = next(r for r in blocks()["testing"] if r["lane"] == "prob8")
        self.assertEqual((row["jobs_done"], row["jobs_target"]), (8, 10))
        self.assertEqual(row["distance"]["to_ranked"], 2)
        self.assertEqual(row["state"], "probation")
        self.assertEqual((row["passes"], row["fails"]), (8, 0))

    def test_one_consecutive_failure(self):
        row = next(r for r in blocks()["testing"] if r["lane"] == "flint-latest")
        self.assertEqual(row["consec_fail"], 1)
        self.assertEqual(row["distance"]["to_timeout"], 1)
        self.assertEqual(row["state"], "testing")

    def test_two_timeouts_in_seven_days(self):
        row = next(r for r in blocks()["testing"] if r["lane"] == "two")
        self.assertEqual(row["timeouts_in_7d"], 2)
        self.assertEqual(row["distance"]["to_disabled"], 1)

    def test_old_timeout_outside_window_not_counted(self):
        rows = {r["lane"]: r for r in blocks()["testing"]}
        self.assertNotIn("old", rows)
        self.assertEqual(ftt._recent_timeouts(TIMEOUTS["lanes"]["old"], NOW), [])

    def test_probe_pending_listed_even_outside_test_queue(self):
        rows = {r["lane"]: r for r in blocks()["testing"]}
        self.assertTrue(rows["two"]["probe_pending"])
        self.assertEqual(rows["two"]["state"], "probe_pending")
        self.assertEqual(rows["two"]["distance"]["to_timeout"], 1)
        self.assertEqual(rows["kimi"]["state"], "timeout")
        self.assertIsNotNone(rows["kimi"]["timeout_until"])
        self.assertEqual(rows["off"]["state"], "disabled")
        self.assertIsNone(rows["off"]["distance"]["to_disabled"])
        self.assertNotIn("ernie", rows)  # ranked, restored: not testing

    def test_summary_matches_fixture(self):
        s = blocks()["summary"]
        self.assertEqual(s["active"], 1)
        # gemma31b, flint-latest, prob8 testing/probation + two probe_pending
        self.assertEqual(s["testing"], 4)
        self.assertEqual(s["timeout"], 1)
        self.assertEqual(s["top_ranked"], {"lane": "prob8", "model": "nvidia/prob8", "rate": 1.0})
        self.assertEqual(s["next_reset"]["provider"], "gemini:g")
        self.assertEqual(s["next_reset"]["remaining_s"], 55)

    def test_busy_count_equals_running_jobs(self):
        queue = ftt.slim_queue(QUEUE)
        running = [j for j in queue["jobs"] if j.get("run")]
        self.assertEqual(blocks()["summary"]["active"], len(running))

    def test_ladder_handoffs_keep_wait_and_reason(self):
        ladder = blocks()["ladder"]
        self.assertEqual([r["lane"] for r in ladder["rungs"]][:1], ["prob8"])
        job = next(j for j in ladder["jobs"] if j["id"] == "j1")
        self.assertEqual(job["lane"], "minimax")
        self.assertEqual([h["action"] for h in job["handoffs"]], ["handoff", "wait", "handoff"])
        self.assertEqual(job["handoffs"][0]["to"], "glm53")
        self.assertEqual(job["handoffs"][1]["reason"], "reset in 40s: wait")
        self.assertEqual(job["handoffs"][2]["to"], "minimax")
        self.assertNotIn("body", job)

    def test_missing_cascade_gives_empty_handoffs(self):
        job = blocks(cascade_rows=None)["ladder"]["jobs"][0]
        self.assertEqual(job["handoffs"], [])

    def test_ladder_rung_status(self):
        rungs = {r["lane"]: r["status"] for r in blocks()["ladder"]["rungs"]}
        self.assertEqual(rungs["kimi"], "timeout")
        self.assertEqual(rungs["off"], "disabled")
        self.assertEqual(rungs["ernie"], "ready")

    def test_slim_queue_drops_bodies(self):
        text = json.dumps(ftt.slim_queue(QUEUE))
        self.assertNotIn("SECRET BODY", text)
        self.assertNotIn("history", text)
        self.assertEqual(ftt.slim_queue(QUEUE)["jobs"][2], {"id": "old", "state": "merged"})

    def test_queue_block_counts_and_next(self):
        q = blocks()["queue"]
        self.assertEqual(q["counts"], {"building": 1, "pending": 1, "merged": 1})
        self.assertEqual(q["next"], [{"id": "j2", "state": "pending", "reason": "waiting on lane"}])


class CollectorTests(unittest.TestCase):
    def _home(self):
        home = Path(tempfile.mkdtemp(prefix="wp-d1-"))
        state = home / "claw" / "freetier" / "state"
        state.mkdir(parents=True)
        return home, state

    def _attach(self, home):
        cfg = SimpleNamespace(home=home, jobs_dir=home / "jobs")
        board = {"slots": {"paid_slots_used": 0, "builders_max": 3, "free_lanes_running": 0}}
        cache = collect.FileCache(home / "cache.json")
        collect._attach_freetier(board, cfg, collect._freetier_paths(cfg), cache, NOW, [],
                                 {"alive": None, "pid_alive": None, "since": None})
        return board

    def test_queue_over_two_mib_still_maps_lane_to_job(self):
        """F6: queue.json was 3 MB, over the 2 MiB generic cap, so it loaded as None."""
        home, state = self._home()
        claw = home / "claw" / "freetier"
        (claw / "lanes.json").write_text(json.dumps({"lanes": [
            {"lane": "glm53", "model": "m", "provider": "nvidia"}]}))
        jobs = [{"id": "run1", "state": "building", "run": {"kind": "build", "lane": "glm53"}}]
        jobs += [{"id": "m%d" % i, "state": "merged", "history": ["x" * 200] * 20}
                 for i in range(600)]
        raw = json.dumps({"jobs": jobs})
        self.assertGreater(len(raw), collect._FT_MAX_BYTES)
        (claw / "queue.json").write_text(raw)
        board = self._attach(home)
        lane = board["freetier"]["lanes"][0]
        self.assertEqual((lane["status"], lane["job"]), ("building", "run1"))
        self.assertEqual(board["slots"]["free_lanes_running"], 1)
        self.assertEqual(board["freetier"]["queue"]["counts"]["merged"], 600)

    def test_missing_state_files_leave_blocks_absent(self):
        home, _ = self._home()
        (home / "claw" / "freetier" / "lanes.json").write_text('{"lanes": []}')
        ft = self._attach(home)["freetier"]
        for key in ("tiers", "cascade", "timeouts", "resets", "queue", "testing", "summary",
                    "ladder"):
            self.assertNotIn(key, ft)

    def test_state_files_wire_through(self):
        home, state = self._home()
        (home / "claw" / "freetier" / "lanes.json").write_text('{"lanes": []}')
        (state / "test-queue.json").write_text(json.dumps(TEST_QUEUE))
        (state / "probation.json").write_text(json.dumps(PROBATION))
        (state / "model-timeouts.json").write_text(json.dumps(TIMEOUTS))
        (state / "reset-cache.json").write_text(json.dumps(RESETS))
        (state / "cascade-decisions.jsonl").write_text(
            "\n".join(json.dumps(r) for r in CASCADE) + "\nnot json\n")
        ft = self._attach(home)["freetier"]
        self.assertEqual(len(ft["cascade"]), 4)
        self.assertEqual(ft["summary"]["timeout"], 1)
        self.assertEqual(ft["ladder"]["jobs"], [])


if __name__ == "__main__":
    unittest.main()
