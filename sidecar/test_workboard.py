# Test suite for NC Tower sidecar workboard loader.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent))

from workboard import load_workboard, sanitize_workboard


class TestWorkboard(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_missing_file(self):
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "no_data")

    def test_invalid_json(self):
        self.board_path.write_text("not json{{{")
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")
        self.assertNotIn("not json", res["reason"])

    def test_schema_two(self):
        payload = {"schema": 2, "generated_at": "2026-11-29T12:00:00Z"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")

    def test_oversize_file(self):
        # > 2 MB
        self.board_path.write_text("a" * (2 * 1024 * 1024 + 10))
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")

    def test_unknown_keys_and_sanitization(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "unknown_top_key": "dropme",
            "collector": "test-collector",
            "claude": {
                "five_hour": 0.5,
                "unknown_claude": "drop",
            },
            "slots": {"used": 2, "max": 8, "bad": 99},
            "items": [
                {
                    "id": "job-1",
                    "title": "A" * 500,  # should be capped at 300
                    "unknown_item_key": "drop",
                    "attempts": [
                        {
                            "kind": "build",
                            "n": 1,
                            "status": "ok",
                            "secret_field": "sk-FAKEFAKEFAKEAKLSDJFLAKSDJFLKASJDF",
                        }
                    ],
                    "checklist": [
                        {
                            "label": "step 1",
                            "state": "done",
                            "commit": "2e28ceb6a",  # should be kept
                        },
                        {
                            "label": "step 2",
                            "state": "done",
                            "commit": "not-a-hash-but-secret-Bearer FAKEFAKEFAKE",
                        },
                    ],
                }
            ],
            "ledger": {"today_usd": 1.23, "unknown_ledger": 99},
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        data = res["data"]

        self.assertNotIn("unknown_top_key", data)
        self.assertNotIn("unknown_claude", data.get("claude", {}))
        self.assertNotIn("bad", data.get("slots", {}))
        
        item = data["items"][0]
        self.assertNotIn("unknown_item_key", item)
        self.assertTrue(len(item["title"]) <= 300)
        
        # Check commit preserved vs secret masked
        self.assertEqual(item["checklist"][0]["commit"], "2e28ceb6a")
        self.assertIn("[MASKED]", item["checklist"][1]["commit"])
        self.assertNotIn("secret_field", item["attempts"][0])

    def test_stale_flag(self):
        from datetime import datetime, timezone, timedelta

        # 5 seconds old -> not stale
        recent_dt = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        payload = {"schema": 1, "generated_at": recent_dt}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertFalse(res["stale"])

        # 10 minutes old -> stale
        old_dt = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        payload2 = {"schema": 1, "generated_at": old_dt}
        self.board_path.write_text(json.dumps(payload2))
        res2 = load_workboard(self.board_path)
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["stale"])


if __name__ == "__main__":
    unittest.main()
