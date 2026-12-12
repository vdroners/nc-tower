#!/usr/bin/env python3
"""TFS-1 tests: board.free_health from quota-health.json. Fake lane names only.

Run from repo root: python3 -m unittest tools/workboard/tests/test_free_health.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sidecar"))
import collect
import free_health
from sidecar.workboard import sanitize_workboard

LANE = {
    "lane": "fake-lane-a", "provider": "fakeprov", "model": "fakeprov/model-x", "enabled": True,
    "disabled_reason": None, "role": "build+review", "used_today": 2, "limit_today": 5,
    "provider_used_today": 2, "provider_limit_today": 9, "cooldown_until": "Sun Dec 13 1:00 AM PT",
    "hold": {"kind": "daily", "until": "Sun Dec 13 12:00 AM PT", "reason": "daily quota hold"},
    "timeout_disabled": False, "last_success": None, "trains_on_prompts": "unknown",
    "model_origin": "FakeLab / Nowhere", "switch_skip": "skip_training_hosts",
    "brief_cap": 4000, "brief_cap_source": "default", "prompt": "SECRET PROMPT TEXT", "extra": 1,
}
REPORT = {
    "generated": "Sat Dec 12 12:24 PM PT", "generated_epoch": 1796000000.5, "day": "2026-12-12",
    "switches": {"skip_training_hosts": False, "allow_chinese_models": True},
    "auto_split": {"enabled": False, "rate": 0.75, "n": 8, "landed": 6, "master": False,
                   "reason": "kept off", "checked": "x", "started": {"a": 1}},
    "retire_candidates": [], "claude_stamps": [{"profile": "p1", "util_5h": 0.06, "weekly": 0.9,
                                                "overage": False, "status": "allowed", "stale": False}],
    "lanes": [LANE], "unknown_top": "x",
}


class FreeHealthTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / "home"
        self.report = self.home / "claw" / "freetier" / "reports" / "quota-health.json"
        self.config = collect.Config(
            home=self.home, ops_root=root / "ops", jobs_dir=self.home / "cj",
            claw_jobs_dir=self.home / "cl", output=root / "o.json", cache=root / "c.json",
            done_log=self.home / "cj" / "done.log")

    def attach(self):
        board = {}
        collect._attach_free_health(board, self.config, _NoCache())
        return board

    def write(self, text):
        self.report.parent.mkdir(parents=True, exist_ok=True)
        self.report.write_text(text)

    def test_missing_file_leaves_key_off(self):
        self.assertNotIn("free_health", self.attach())

    def test_non_object_file_leaves_key_off(self):
        for text in ("[1, 2]", '"x"', "not json", "null"):
            self.write(text)
            self.assertNotIn("free_health", self.attach(), text)
        self.assertIsNone(free_health.build_free_health([]))

    def test_lane_row_keeps_fields_and_drops_prompt(self):
        self.write(json.dumps(REPORT))
        fh = self.attach()["free_health"]
        row = fh["lanes"][0]
        for key in ("cooldown_until", "hold", "limit_today", "used_today", "model_origin", "switch_skip", "brief_cap"):
            self.assertEqual(row[key], LANE[key])
        self.assertEqual(fh["switches"], {"skip_training_hosts": False, "allow_chinese_models": True})
        self.assertEqual(fh["generated_epoch"], 1796000000.5)
        self.assertEqual(fh["generated"], REPORT["generated"])
        self.assertNotIn("prompt", row)
        self.assertNotIn("extra", row)
        self.assertNotIn("unknown_top", fh)
        self.assertNotIn("started", fh["auto_split"])

    def test_switch_not_invented(self):
        rep = dict(REPORT, switches={"skip_training_hosts": "yes", "error": "switches unreadable"})
        fh = free_health.build_free_health(rep)
        self.assertEqual(fh["switches"], {})

    def test_sidecar_sanitizer_drops_unknown_key(self):
        fh = free_health.build_free_health(REPORT)
        fh["lanes"][0]["sneaky"] = "x"
        fh["sneaky_top"] = 1
        fh["switches"]["other"] = True
        fh["lanes"][0]["prompt"] = "PROMPT"
        out = sanitize_workboard({"schema": 1, "free_health": fh})["free_health"]
        self.assertNotIn("sneaky_top", out)
        self.assertNotIn("sneaky", out["lanes"][0])
        self.assertNotIn("prompt", out["lanes"][0])
        self.assertNotIn("other", out["switches"])
        self.assertEqual(out["lanes"][0]["hold"]["kind"], "daily")
        self.assertEqual(out["generated_epoch"], 1796000000.5)
        self.assertEqual(out["switches"]["allow_chinese_models"], True)


class _NoCache:
    def get(self, path, loader):
        return loader(path)


if __name__ == "__main__":
    unittest.main()
