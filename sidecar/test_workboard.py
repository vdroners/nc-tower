# Test suite for NC Tower sidecar workboard loader.

from __future__ import annotations

import json
import os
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

    def test_claude_profile_allowlist(self):
        secret = "sk-ant-api03-" + "a" * 48
        board = sanitize_workboard({"claude": {"stale": True, "profiles": {
            "p1": {"five_hour": 0.95, "seven_day": None, "stale": True,
                   "hold_until": "2026-12-02T23:00:00+00:00", "on_hold": True,
                   "status": secret, "overage": None, "extra": secret},
            "p2": {"five_hour": 2, "overage": False, "on_hold": True},
            "extra": {"status": secret},
        }}})["claude"]
        self.assertTrue(board["stale"])
        self.assertEqual(set(board["profiles"]), {"p1", "p2"})
        self.assertEqual(set(board["profiles"]["p1"]),
                         {"five_hour", "seven_day", "stale", "hold_until", "on_hold", "status", "overage"})
        self.assertNotIn(secret, json.dumps(board))
        self.assertEqual(board["profiles"]["p2"], {"overage": False})

    def test_pool_allowlist(self):
        secret = "sk-ant-api03-" + "a" * 48
        pools = sanitize_workboard({"pools": [
            {"id": "cursor-pool", "pct": float("nan"), "resets": secret, "stale": True, "raw": secret},
            {"id": "composer-trial", "count": False, "limit": 5},
            {"id": "grok-paid-wait", "reason": secret, "since": 5},
            {"id": secret},
        ]})["pools"]
        cursor, trial, grok = pools
        self.assertEqual(set(cursor), {"id", "pct", "resets", "stale"})
        self.assertIsNone(cursor["pct"])
        self.assertEqual(trial, {"id": "composer-trial", "count": None, "limit": 5})
        self.assertIsNone(grok["since"])
        self.assertNotIn(secret, json.dumps(pools))

    def test_needs_sarge_alert_fields(self):
        secret = "sk-ant-api03-" + "a" * 48
        alerts = sanitize_workboard({"needs_sarge": [
            {"id": "orphaned-slot-2", "severity": "error", "text": secret, "since": None, "raw": secret},
            {"id": "bad-fields", "severity": secret, "text": True, "since": 123},
        ]})["needs_sarge"]
        self.assertEqual(set(alerts[0]), {"id", "severity", "text", "since"})
        self.assertEqual(alerts[1], {"id": "bad-fields"})
        self.assertNotIn(secret, json.dumps(alerts))

    def test_provider_hints_are_allowlisted_and_masked(self):
        secret = "sk-ant-api03-" + "a" * 48
        good, bad = sanitize_workboard({"providers": [
            {"id": "grok", "state": "amber", "backoff_now": True, "reset_at": None,
             "blocked_reason": secret, "extra": secret},
            {"id": "codex", "state": secret, "backoff_now": 1, "reset_at": False},
        ]})["providers"]
        self.assertEqual(set(good), {"id", "state", "backoff_now", "reset_at", "blocked_reason"})
        self.assertEqual(bad, {"id": "codex"})
        self.assertNotIn(secret, json.dumps(good))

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

    def test_queue_rows_keep_id_title_state_only(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "queues": [
                {
                    "id": "fu",
                    "paused": False,
                    "remaining": 1,
                    "first": "Synthetic queued item",
                    "extra": "drop",
                    "rows": [
                        {
                            "id": "running-demo",
                            "title": "Live row",
                            "state": "STARTED",
                            "prompt": "drop-me",
                        },
                        {
                            "id": "waiting-demo",
                            "title": "Synthetic queued item",
                            "state": "held",
                            "note": "drop-me",
                        },
                        {"title": "no id"},
                        "not-a-row",
                    ],
                }
            ],
        }
        cleaned = sanitize_workboard(payload)
        queue = cleaned["queues"][0]
        self.assertNotIn("extra", queue)
        self.assertEqual(queue["first"], "Synthetic queued item")
        self.assertEqual(
            queue["rows"],
            [
                {"id": "running-demo", "title": "Live row", "state": "STARTED"},
                {"id": "waiting-demo", "title": "Synthetic queued item", "state": "held"},
            ],
        )

    def test_item_version_passes_sanitizer(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "items": [
                {"id": "job-1", "version": "1.2.3", "deploy_note": "drop"},
            ],
        }
        cleaned = sanitize_workboard(payload)
        item = cleaned["items"][0]
        self.assertEqual(item["version"], "1.2.3")
        self.assertNotIn("deploy_note", item)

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


class TestWorkboardBF1Fixes(unittest.TestCase):
    """Tests for BF1-1, BF1-2, BF1-3 fixes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # --- Path jail tests ---

    def test_symlink_outside_state_dir_rejected(self):
        """Symlink pointing outside state dir -> invalid 'path outside state dir'."""
        outside_dir = Path(tempfile.mkdtemp())
        try:
            outside_file = outside_dir / "workboard.json"
            outside_file.write_text(json.dumps({"schema": 1, "generated_at": "2026-11-29T12:00:00Z"}))
            
            # Create symlink inside state dir pointing outside
            link_path = self.state_dir / "link.json"
            link_path.symlink_to(outside_file)
            
            res = load_workboard(link_path, state_dir=self.state_dir)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error"], "invalid")
            self.assertEqual(res["reason"], "path outside state dir")
        finally:
            import shutil
            shutil.rmtree(outside_dir, ignore_errors=True)

    def test_symlink_inside_state_dir_ok(self):
        """Symlink inside state dir pointing to another file inside -> ok."""
        real_file = self.state_dir / "real.json"
        real_file.write_text(json.dumps({"schema": 1, "generated_at": "2026-11-29T12:00:00Z"}))
        
        link_path = self.state_dir / "link.json"
        link_path.symlink_to(real_file)
        
        res = load_workboard(link_path, state_dir=self.state_dir)
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["schema"], 1)

    # --- Schema validation tests ---

    def test_schema_true_rejected(self):
        payload = {"schema": True, "generated_at": "2026-11-29T12:00:00Z"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")
        self.assertEqual(res["reason"], "unsupported schema")

    def test_schema_float_rejected(self):
        payload = {"schema": 1.0, "generated_at": "2026-11-29T12:00:00Z"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")
        self.assertEqual(res["reason"], "unsupported schema")

    def test_schema_string_rejected(self):
        payload = {"schema": "1", "generated_at": "2026-11-29T12:00:00Z"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid")
        self.assertEqual(res["reason"], "unsupported schema")

    # --- Type filtering / wrong-type drops ---

    def test_unknown_key_dropped_on_checklist_and_attempt(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "items": [{
                "id": "job-1",
                "checklist": [{"label": "step", "state": "done", "unknown_checklist_key": "drop"}],
                "attempts": [{"kind": "build", "n": 1, "status": "ok", "unknown_attempt_key": "drop"}],
            }],
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        item = res["data"]["items"][0]
        self.assertNotIn("unknown_checklist_key", item["checklist"][0])
        self.assertNotIn("unknown_attempt_key", item["attempts"][0])

    def test_dict_list_dropped_from_various_fields(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "items": [{
                "id": "job-1",
                "title": {"not": "a string"},
                "usage": ["not", "a string"],
            }],
            "queues": [{"id": {"not": "a string"}}],
            "ledger": {"today_usd": {"not": "a number"}},
            "providers": [{"id": "p1", "runs": ["not", "an int"]}],
            "claude": {"age_s": {"not": "an int"}},
            "needs_sarge": [{"id": "n1", "options": [{"not": "a string"}]}],
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        data = res["data"]
        # title should be dropped (not present) since it's not a string
        self.assertNotIn("title", data["items"][0])
        # usage should be dropped
        self.assertNotIn("usage", data["items"][0])
        # queues[0].id should be dropped
        self.assertNotIn("id", data["queues"][0])
        # ledger.today_usd should be dropped
        self.assertNotIn("today_usd", data["ledger"])
        # providers[0].runs should be dropped
        self.assertNotIn("runs", data["providers"][0])
        # claude.age_s should be dropped
        self.assertNotIn("age_s", data["claude"])
        # needs_sarge[0].options should be dropped (list of non-str)
        self.assertNotIn("options", data["needs_sarge"][0])

    def test_slots_class_counts_are_allowlisted_nonnegative_integers(self):
        slots = {"builders_used": 1, "builders_max": 3, "reviews": 2, "merge_tests": 0,
                 "free_lanes_running": 4, "paid_slots_used": 3}
        self.assertEqual(sanitize_workboard({"schema": 1, "slots": slots})["slots"], slots)
        malformed = dict.fromkeys(slots, True)
        malformed["reviews"] = -1
        self.assertEqual(sanitize_workboard({"schema": 1, "slots": malformed})["slots"], {})

    def test_item_profile_accepts_only_known_claude_profiles(self):
        items = [{"profile": "p2"}, {"profile": None}, {"profile": "unexpected"}]
        self.assertEqual(sanitize_workboard({"schema": 1, "items": items})["items"],
                         [{"profile": "p2"}, {"profile": None}, {}])

    def test_item_evidence_fields_are_allowlisted_and_scrubbed(self):
        secret = "ghp_FAKE123456789ABCDE"
        clean, malformed = sanitize_workboard({"schema": 1, "items": [{
            "family": "claude", "effort": secret, "account": "claude p2", "cost_usd": 0.5,
            "tokens": {"in": 0, "out": None, "extra": secret}, "verdict": "PASS", "review_age_s": 6,
        }, {"tokens": {"in": True, "out": -1}, "cost_usd": float("inf"), "review_age_s": -1,
            "family": {}, "account": True, "effort": 5}]})["items"]
        self.assertEqual(clean, {"family": "claude", "effort": "[MASKED]", "account": "claude p2",
                                 "cost_usd": 0.5, "tokens": {"in": 0, "out": None},
                                 "verdict": "PASS", "review_age_s": 6})
        self.assertEqual(malformed, {"tokens": {}})

    def test_freetier_daemon_and_jobtool_status_allowlist(self):
        data = {"digest": {"at": "recent", "line": None},
                "daemon": {"alive": None, "pid_alive": False, "since": "ghp_FAKE123456789ABCDE", "pid": 1},
                "jobtools": {"wakegate": {"present": True, "age_s": 0, "path": "private"},
                             "pregate": {"present": False, "age_s": None},
                             "poll_precheck": {"present": 1, "age_s": -1},
                             "unknown": {"present": True, "age_s": 1}}}
        ft = sanitize_workboard({"schema": 1, "freetier": data})["freetier"]
        self.assertEqual(ft, {"digest": {"at": "recent", "line": None},
                              "daemon": {"alive": None, "pid_alive": False, "since": "[MASKED]"},
                              "jobtools": {"wakegate": {"present": True, "age_s": 0},
                                           "pregate": {"present": False, "age_s": None},
                                           "poll_precheck": {}}})

    def test_slots_used_bool_dropped(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "slots": {"used": True, "max": 8},
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertNotIn("used", res["data"]["slots"])
        self.assertEqual(res["data"]["slots"]["max"], 8)

    def test_five_hour_wrong_types_dropped(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "claude": {"five_hour": 5},
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertNotIn("five_hour", res["data"]["claude"])

        payload2 = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "claude": {"five_hour": "nope"},
        }
        self.board_path.write_text(json.dumps(payload2))
        res2 = load_workboard(self.board_path)
        self.assertTrue(res2["ok"])
        self.assertNotIn("five_hour", res2["data"]["claude"])

    def test_claude_resets_int_and_object_dropped_secret_key_dropped(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "claude": {
                "resets": {
                    "valid_key": "valid_value",
                    "int_key": 123,
                    "obj_key": {"nested": "object"},
                    "sk-FAKEFAKEFAKE1234": "secret_value",
                }
            },
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        resets = res["data"]["claude"].get("resets", {})
        self.assertEqual(resets.get("valid_key"), "valid_value")
        self.assertNotIn("int_key", resets)
        self.assertNotIn("obj_key", resets)
        self.assertNotIn("sk-FAKEFAKEFAKE1234", resets)

    # --- Mask tests ---

    def test_mask_sk_fake(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "sk-FAKEKEY123"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_mask_xai_abcdefghi(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "xai-abcdefghi"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_mask_bearer_with_odd_chars(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "Bearer !@#FAKE!"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_mask_bearer_lowercase(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "bearer FAKEFAKE"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_mask_url_userinfo(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "https://u:p@example.test/x"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "https://[MASKED]@example.test/x")

    def test_mask_base64_run_with_plus_slash(self):
        # 40+ char base64 with + and /
        run = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijkl+/=="  # 40 chars with + and /
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_mask_base64url_run_upper_digit(self):
        # 34 char base64url with uppercase and digit
        run = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"  # 32 chars, has upper and digit
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    # --- Must-survive strings ---

    def test_must_survive_strings_unchanged(self):
        survive = [
            "Editing apps/nc_gcs/src/components/PreflightChecklist.vue",
            "src/components/PreflightChecklist",
            "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
            "/media/4TB/ops/state/workboard.json",
            "2026-11-29T13:45:00-08:00",
            "revc1-composer-w5-signed-checklist-amend-void",
            "2e28ceb6a",
        ]
        for s in survive:
            payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": s}
            self.board_path.write_text(json.dumps(payload))
            res = load_workboard(self.board_path)
            self.assertEqual(res["data"]["collector"], s, f"String changed: {s}")

    # --- String cap test ---

    def test_string_cap_300(self):
        # 400 char sentence of short words
        words = ["word"] * 80  # 80 * 5 = 400 chars with spaces
        long_str = " ".join(words)
        self.assertEqual(len(long_str), 399)  # 79 spaces + 320 letters = 399
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": long_str}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(len(res["data"]["collector"]), 300)
        self.assertEqual(res["data"]["collector"], long_str[:300])

    # --- Time parsing tests ---

    def test_naive_utc_generated_at_stale(self):
        from datetime import datetime, timezone, timedelta
        # Naive UTC (no timezone) 10 minutes old -> age_s ~ 600, stale True
        naive_dt = (datetime.now(timezone.utc) - timedelta(minutes=10)).replace(tzinfo=None).isoformat()
        payload = {"schema": 1, "generated_at": naive_dt}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertTrue(res["stale"])
        self.assertGreaterEqual(res["age_s"], 590)
        self.assertLessEqual(res["age_s"], 610)

    def test_naive_utc_generated_at_recent_not_stale(self):
        from datetime import datetime, timezone, timedelta
        # Naive UTC (no timezone) 5 seconds old -> age_s ~ 5, stale False
        naive_dt = (datetime.now(timezone.utc) - timedelta(seconds=5)).replace(tzinfo=None).isoformat()
        payload = {"schema": 1, "generated_at": naive_dt}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertFalse(res["stale"])
        self.assertGreaterEqual(res["age_s"], 0)
        self.assertLessEqual(res["age_s"], 10)

    def test_lowercase_z_generated_at_stale(self):
        from datetime import datetime, timezone, timedelta
        # Lowercase z 10 minutes old -> stale True
        dt = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat().replace("+00:00", "z")
        payload = {"schema": 1, "generated_at": dt}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertTrue(res["stale"])

    def test_future_timestamp_stale(self):
        from datetime import datetime, timezone, timedelta
        # 10 minutes in future -> stale True, age_s 0
        future_dt = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        payload = {"schema": 1, "generated_at": future_dt}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertTrue(res["stale"])
        self.assertEqual(res["age_s"], 0)


class TestWorkboardBF3Fixes(unittest.TestCase):
    """Tests for BF3-1, BF3-2, BF3-3 fixes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # --- BF3-1: Opaque run masks on matched run only ---

    def test_opaque_run_slug_plus_run2_unchanged(self):
        # slug with " Run 2" should not be masked
        slug = "revc1-composer-w5-signed-checklist-amend-void Run 2"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_opaque_run_slug_plus_fix_needed_unchanged(self):
        # slug with " FIX NEEDED" should not be masked
        slug = "revc1-composer-w5-signed-checklist-amend-void FIX NEEDED"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_opaque_run_no_digit_slug_plus_run2_unchanged(self):
        # hyphenated slug with no digit, plus " Run 2" should not be masked
        slug = "revc-composer-w-signed-checklist-amend-void-extra Run 2"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_opaque_run_path_with_slashes_unchanged(self):
        # plain lowercase path with slashes should not be masked
        path = "src/components/preflightchecklistpanel/overview"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_opaque_run_base64_with_plus_slash_masked(self):
        # 40+ base64 with + or / should be masked
        run = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijkl+/=="
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_opaque_run_41_char_a_masked(self):
        # 41-char run of 'a' (pattern a) should be masked
        run = "a" * 41
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    # --- BF3-2: Nullable fields keep JSON null ---

    def test_nullable_null_kept_on_claude_five_hour(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "claude": {"five_hour": None}}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("five_hour", res["data"]["claude"])
        self.assertIsNone(res["data"]["claude"]["five_hour"])

    def test_nullable_null_kept_on_claude_seven_day(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "claude": {"seven_day": None}}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("seven_day", res["data"]["claude"])
        self.assertIsNone(res["data"]["claude"]["seven_day"])

    def test_nullable_null_kept_on_claude_age_s(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "claude": {"age_s": None}}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("age_s", res["data"]["claude"])
        self.assertIsNone(res["data"]["claude"]["age_s"])

    def test_nullable_null_kept_on_item_title(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "items": [{"id": "job-1", "title": None}]}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("title", res["data"]["items"][0])
        self.assertIsNone(res["data"]["items"][0]["title"])

    def test_nullable_null_kept_on_item_problem(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "items": [{"id": "job-1", "problem": None}]}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("problem", res["data"]["items"][0])
        self.assertIsNone(res["data"]["items"][0]["problem"])

    def test_nullable_null_kept_on_ledger_week_usd(self):
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "ledger": {"week_usd": None}}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertIn("week_usd", res["data"]["ledger"])
        self.assertIsNone(res["data"]["ledger"]["week_usd"])

    def test_wrong_type_on_nullable_field_dropped(self):
        # Wrong types on nullable fields should still be dropped
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "test", "claude": {"five_hour": "not a number"}}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        self.assertNotIn("five_hour", res["data"]["claude"])

    # --- BF3-3: Reads use resolved path (symlink race) ---

    def test_symlink_race_reads_resolved_path(self):
        """After jail check on resolved path, all reads use the resolved path."""
        import os
        # Create a real file inside state dir
        real_file = self.state_dir / "real.json"
        real_file.write_text(json.dumps({"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "REAL_CONTENT"}))
        
        # Create symlink to it
        link_path = self.state_dir / "link.json"
        link_path.symlink_to(real_file)
        
        # This should work and read from the real file
        res = load_workboard(link_path, state_dir=self.state_dir)
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["collector"], "REAL_CONTENT")


class TestWorkboardBF4Fixes(unittest.TestCase):
    """Tests for BF4-1, BF4-2, BF4-3 fixes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # --- BF4-1: Tails/span merging ---

    def test_bf4_tails_data_equals_a32_slash_b20(self):
        # Data = + A*32 + / + B*20 + end -> Data [MASKED] end
        run = "=" + "A" * 32 + "/" + "B" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "Data " + run + " end"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "Data [MASKED] end")

    def test_bf4_tails_data_ab1_c27_dash_d20_slash_e20(self):
        # Data Ab1 + C*27 + - + D*20 + / + E*20 + end -> Data [MASKED] end
        run = "Ab1" + "C" * 27 + "-" + "D" * 20 + "/" + "E" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "Data " + run + " end"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "Data [MASKED] end")

    def test_bf4_tails_revc1_long_token_no_tail_left(self):
        # revc1-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/abcdefghijabcdefghij -> no abcdefghij left
        run = "revc1-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/abcdefghijabcdefghij"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")
        self.assertNotIn("abcdefghij", res["data"]["collector"])

    # --- BF4-2: Over-mask (path detection) ---

    def test_bf4_overmask_editing_preflight_item2_unchanged(self):
        # Editing src/components/PreflightChecklistPanel/Item2.vue is masked today -> unchanged
        path = "Editing src/components/PreflightChecklistPanel/Item2.vue"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_overmask_apps_nc_gcs_preflight_unchanged(self):
        # apps/nc_gcs/src/components/PreflightChecklist.vue unchanged
        path = "apps/nc_gcs/src/components/PreflightChecklist.vue"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_overmask_40char_with_one_slash_upper_digit_masked(self):
        # 40+ run with one '/', uppercase and a digit (e.g. AbC1*10 + /x) is still masked
        run = ("AbC1" * 10) + "/x"  # 40 chars + 2 = 42 chars
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    # --- BF4-3: Other required cases ---

    def test_bf4_slug_run2_unchanged(self):
        # revc1-composer-w5-signed-checklist-amend-void Run 2
        slug = "revc1-composer-w5-signed-checklist-amend-void Run 2"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_bf4_slug_fix_needed_unchanged(self):
        # same id + FIX NEEDED
        slug = "revc1-composer-w5-signed-checklist-amend-void FIX NEEDED"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_bf4_lowercase_path_unchanged(self):
        # src/components/preflightchecklistpanel/overview unchanged
        path = "src/components/preflightchecklistpanel/overview"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_a41_masked(self):
        # a*41 masked
        run = "a" * 41
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf4_40char_lowercase_hex_in_commit_kept(self):
        # 40-char lowercase hex in field 'commit' kept
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "items": [{"id": "job-1", "checklist": [{"label": "step", "state": "done", "commit": "a" * 40}]}]
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["items"][0]["checklist"][0]["commit"], "a" * 40)

    def test_bf4_sk_fake_masked(self):
        # sk-FAKEFAKEFAKE1234 masked
        secret = "sk-FAKEFAKEFAKE1234"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")


class TestWorkboardBF5Regression(unittest.TestCase):
    """Regression tests for BF5-2: ensure fix-round-4 tests stay green."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # --- BF4-1 regression tests ---

    def test_bf4_tails_data_equals_a32_slash_b20(self):
        # Data = + A*32 + / + B*20 + end -> Data [MASKED] end
        run = "=" + "A" * 32 + "/" + "B" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "Data " + run + " end"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "Data [MASKED] end")

    def test_bf4_tails_data_ab1_c27_dash_d20_slash_e20(self):
        # Data Ab1 + C*27 + - + D*20 + / + E*20 + end -> Data [MASKED] end
        run = "Ab1" + "C" * 27 + "-" + "D" * 20 + "/" + "E" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": "Data " + run + " end"}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "Data [MASKED] end")

    def test_bf4_tails_revc1_long_token_no_tail_left(self):
        # revc1-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/abcdefghijabcdefghij -> no abcdefghij left
        run = "revc1-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/abcdefghijabcdefghij"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")
        self.assertNotIn("abcdefghij", res["data"]["collector"])

    # --- BF4-2 regression tests ---

    def test_bf4_overmask_editing_preflight_item2_unchanged(self):
        # Editing src/components/PreflightChecklistPanel/Item2.vue is masked today -> unchanged
        path = "Editing src/components/PreflightChecklistPanel/Item2.vue"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_overmask_apps_nc_gcs_preflight_unchanged(self):
        # apps/nc_gcs/src/components/PreflightChecklist.vue unchanged
        path = "apps/nc_gcs/src/components/PreflightChecklist.vue"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_overmask_40char_with_one_slash_upper_digit_masked(self):
        # 40+ run with one '/', uppercase and a digit (e.g. AbC1*10 + /x) is still masked
        run = ("AbC1" * 10) + "/x"  # 40 chars + 2 = 42 chars
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    # --- BF4-3 regression tests ---

    def test_bf4_slug_run2_unchanged(self):
        # revc1-composer-w5-signed-checklist-amend-void Run 2
        slug = "revc1-composer-w5-signed-checklist-amend-void Run 2"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_bf4_slug_fix_needed_unchanged(self):
        # same id + FIX NEEDED
        slug = "revc1-composer-w5-signed-checklist-amend-void FIX NEEDED"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": slug}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], slug)

    def test_bf4_lowercase_path_unchanged(self):
        # src/components/preflightchecklistpanel/overview unchanged
        path = "src/components/preflightchecklistpanel/overview"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": path}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], path)

    def test_bf4_a41_masked(self):
        # a*41 masked
        run = "a" * 41
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": run}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf4_40char_lowercase_hex_in_commit_kept(self):
        # 40-char lowercase hex in field 'commit' kept
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "items": [{"id": "job-1", "checklist": [{"label": "step", "state": "done", "commit": "a" * 40}]}]
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["items"][0]["checklist"][0]["commit"], "a" * 40)


class TestWorkboardBF5Fixes(unittest.TestCase):
    """Tests for BF5-1: key-prefix tails in mask_secrets."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # --- BF5-1: Simple patterns with tails ---

    def test_bf5_sk_fake_slash_b20_masked(self):
        # sk-FAKE/ + B*20 -> [MASKED]
        secret = "sk-FAKE/" + "B" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf5_sk_fake_plus_qwerty_masked(self):
        # sk-FAKE+QWERTYUIOPASDFGHJKLZ -> [MASKED]
        secret = "sk-FAKE+QWERTYUIOPASDFGHJKLZ"
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf5_aiza_a20_slash_b20_masked(self):
        # AIza + A*20 + / + B*20 -> [MASKED]
        secret = "AIza" + "A" * 20 + "/" + "B" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf5_ghp_fake_fake_slash_c16_masked(self):
        # ghp_FAKEFAKE/ + C*16 -> [MASKED]
        secret = "ghp_FAKEFAKE/" + "C" * 16
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf5_b31_equals_a32_masked(self):
        # B*31 + =_ + A*32 -> [MASKED]
        secret = "B" * 31 + "=_" + "A" * 32
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")

    def test_bf5_bearer_fake_slash_z20_masked(self):
        # Bearer FAKE/ + Z*20 -> [MASKED]
        secret = "Bearer FAKE/" + "Z" * 20
        payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": secret}
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertEqual(res["data"]["collector"], "[MASKED]")


class TestWorkboardBF6Fixes(unittest.TestCase):
    """Tests for BF6-1, BF6-2, BF6-4 fixes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    # Trap 0 / Trap 1 / Trap 2 / Trap 4 tests

    def test_bf6_word_boundary_survives(self):
        for s in [
            "risk-assessment",
            "task-sk-board",
            "desk-lamp",
            "disk-usage-report",
            "revc1-composer-w5-signed-checklist-amend-void Run 2",
        ]:
            payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": s}
            self.board_path.write_text(json.dumps(payload))
            res = load_workboard(self.board_path)
            self.assertEqual(res["data"]["collector"], s, f"Word boundary violated for: {s}")

    def test_bf6_short_keys_and_joins(self):
        cases = [
            ("sk-abc/" + "B" * 20, "[MASKED]"),
            ("sk-/" + "QWERTYUIOPASDFGHJKLZ", "[MASKED]"),
            ("sk-+" + "QWERTYUIOPASDFGHJKLZ", "[MASKED]"),
            ("sk-=/" + "QWERTYUIOPASDFGHJKLZ", "[MASKED]"),
            ("xai-ab+" + "C" * 20, "[MASKED]"),
            ("AIza" + "A" * 19 + "/" + "B" * 20, "[MASKED]"),
            ("ghp_FAKEFAK/" + "C" * 16, "[MASKED]"),
            ("ghp_-/" + "C" * 8, "[MASKED]"),
            ("nvapi-" + "N" * 7 + "/" + "D" * 20, "[MASKED]"),
            ("AIza/QWERTYUI", "[MASKED]"),
            ("AIza_QWERTYUI", "[MASKED]"),
            ("BearerFAKE/" + "Z" * 20, "[MASKED]"),
            ("two sk-FAKE1/" + "Q" * 12 + " and xai-Z9/" + "R" * 12, "two [MASKED] and [MASKED]"),
            ("xai-Z9/" + "R" * 12, "[MASKED]"),
            ("sk-A+" + "B" * 16, "[MASKED]"),
            ("sk-ab", "sk-ab"),  # bare prefix with 1-3 chars and nothing joined stays
        ]
        for val, expected in cases:
            payload = {"schema": 1, "generated_at": "2026-11-29T12:00:00Z", "collector": val}
            self.board_path.write_text(json.dumps(payload))
            res = load_workboard(self.board_path)
            self.assertEqual(res["data"]["collector"], expected, f"Failed for val: {val}")

    def test_bf6_needs_sarge_allowlist_and_validation(self):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-29T12:00:00Z",
            "needs_sarge": [
                {
                    "id": "n1",
                    "question": "q",
                    "asked_at": "t1",
                    "answered_at": "t2",
                    "answer": "a",
                    "source": "s",
                    "options": ["opt1"],
                    "item": "item1",
                    "rec": "rec1",
                    "type": "ask",
                    "withdrawn_at": "t3",
                    "withdraw_reason": "r1",
                    "via": "board",
                    "option_index": 0,
                    "unknown_field": "drop",
                },
                {
                    "id": "n2",
                    "type": "invalid_type",
                    "via": "invalid_via",
                    "option_index": {"not": "int"},
                },
            ],
        }
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"])
        ns = res["data"]["needs_sarge"]
        self.assertEqual(ns[0]["item"], "item1")
        self.assertEqual(ns[0]["rec"], "rec1")
        self.assertEqual(ns[0]["type"], "ask")
        self.assertEqual(ns[0]["withdrawn_at"], "t3")
        self.assertEqual(ns[0]["withdraw_reason"], "r1")
        self.assertEqual(ns[0]["via"], "board")
        self.assertEqual(ns[0]["option_index"], 0)
        self.assertNotIn("unknown_field", ns[0])

        # invalid type/via dropped
        self.assertNotIn("type", ns[1])
        self.assertNotIn("via", ns[1])
        self.assertNotIn("option_index", ns[1])


class TestPrefixLeadChars(unittest.TestCase):
    """Regression tests for /, + and = immediately before key prefixes."""

    PREFIXES = ("sk-", "xai-", "ghp_", "gho_", "AIza", "nvapi-")

    def mask(self, value):
        from workboard import mask_secrets

        return mask_secrets(value, "collector")

    def test_long_and_short_secrets_with_each_lead_and_embedding(self):
        for lead, prefix in ((lead, prefix) for lead in ("/", "+", "=")
                             for prefix in self.PREFIXES):
            bodies = (
                (prefix + "F" * 32 + "/" + "B" * 20, "B"),
                (prefix + "abc/" + "C" * 20, "C"),
            )
            for body, tail in bodies:
                for secret in (lead + body, "see " + lead + body + " now",
                               "token=" + lead + body):
                    with self.subTest(lead=lead, prefix=prefix, secret=secret):
                        masked = self.mask(secret)
                        self.assertIn("[MASKED]", masked)
                        self.assertNotIn(tail, masked)

    def test_reviewer_probes(self):
        for secret, tail in (
            ("token=/sk-/" + "Q" * 31, "Q"),
            ("/xai-Z9/" + "R" * 12, "R"),
            ("https://example.test/sk-abc/" + "B" * 8, "B"),
        ):
            with self.subTest(secret=secret):
                masked = self.mask(secret)
                self.assertIn("[MASKED]", masked)
                self.assertNotIn(tail, masked)

    def test_non_boundaries_and_words_stay_unchanged(self):
        for lead, prefix in ((lead, prefix) for lead in ("_", "-", "a")
                             for prefix in self.PREFIXES):
            secret = lead + prefix + "a/" + "B" * 20
            with self.subTest(lead=lead, prefix=prefix):
                self.assertEqual(self.mask(secret), secret)

        for word in ("task-sk-board", "risk-assessment", "desk-lamp",
                     "disk-usage-report", "flask-server", "whisk-broom",
                     "relaxai-bot", "anvapi-documentation"):
            with self.subTest(word=word):
                self.assertEqual(self.mask(word), word)


class TestWorkboardFreetier(unittest.TestCase):
    """Optional schema-1 freetier object. Unknown keys are dropped."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp_dir.name)
        self.board_path = self.state_dir / "workboard.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _load(self, payload):
        self.board_path.write_text(json.dumps(payload))
        res = load_workboard(self.board_path)
        self.assertTrue(res["ok"], res)
        return res["data"]

    def test_freetier_present_and_sanitized(self):
        secret_model = "sk-" + ("A" * 20)
        payload = {
            "schema": 1,
            "generated_at": "2026-11-30T08:48:00Z",
            "freetier": {
                "generated_at": "2026-11-30T08:48:00Z",
                "or_remaining": 3,
                "or_limit": None,
                "or_floor": "nope",
                "paid_slots": 0,
                "paid_max": 2,
                "paused": False,
                "cooldowns": [
                    {"id": "lane-a", "remaining_s": 12, "token": "drop-me"},
                    "not-a-dict",
                    {"id": None, "remaining_s": None},
                ],
                "lanes": [
                    {
                        "id": "ft-1",
                        "model": secret_model,
                        "provider": "openrouter",
                        "family": "free",
                        "trial": False,
                        "enabled": True,
                        "status": None,
                        "job": "Bearer " + ("Z" * 12),
                        "kind": 4,
                        "day_used": 1,
                        "day_cap": None,
                        "built": 2,
                        "failed": 0,
                        "gate_pass": 1,
                        "gate_fix": None,
                        "apiKey": "sk-" + ("B" * 20),
                    }
                ],
                "catalog": {
                    "age_s": None,
                    "new": ["model-a", 3, "model-b"],
                    "dead": [],
                    "disabled": "nope",
                    "proposed": ["model-c"],
                    "token": "drop-me",
                },
                "escalations": [
                    {"id": "esc-1", "state": "open"},
                    {"id": "esc-2", "state": None},
                ],
                "holds": [
                    {"id": "hold-1", "state": "waiting"},
                ],
                "digest": {
                    "at": "2026-11-30T08:48:00Z",
                    "line": "three models failed",
                    "garbage": "x",
                },
            },
        }
        data = self._load(payload)
        self.assertEqual(data["schema"], 1)
        ft = data["freetier"]
        self.assertEqual(ft["generated_at"], "2026-11-30T08:48:00Z")
        self.assertEqual(ft["or_remaining"], 3)
        self.assertIsNone(ft["or_limit"])
        self.assertNotIn("or_floor", ft)
        self.assertEqual(ft["paid_slots"], 0)
        self.assertEqual(ft["paid_max"], 2)
        self.assertIs(ft["paused"], False)

        self.assertEqual(len(ft["cooldowns"]), 2)
        self.assertEqual(ft["cooldowns"][0], {"id": "lane-a", "remaining_s": 12})
        self.assertNotIn("token", ft["cooldowns"][0])
        self.assertEqual(ft["cooldowns"][1], {"remaining_s": None})
        self.assertNotIn("id", ft["cooldowns"][1])

        lane = ft["lanes"][0]
        self.assertEqual(lane["id"], "ft-1")
        self.assertEqual(lane["model"], "[MASKED]")
        self.assertNotIn(secret_model, json.dumps(lane))
        self.assertEqual(lane["provider"], "openrouter")
        self.assertEqual(lane["family"], "free")
        self.assertIs(lane["trial"], False)
        self.assertIs(lane["enabled"], True)
        self.assertIsNone(lane["status"])
        self.assertEqual(lane["job"], "[MASKED]")
        self.assertNotIn("kind", lane)
        self.assertEqual(lane["day_used"], 1)
        self.assertIsNone(lane["day_cap"])
        self.assertEqual(lane["built"], 2)
        self.assertEqual(lane["failed"], 0)
        self.assertEqual(lane["gate_pass"], 1)
        self.assertIsNone(lane["gate_fix"])
        self.assertNotIn("apiKey", lane)

        catalog = ft["catalog"]
        self.assertIsNone(catalog["age_s"])
        self.assertEqual(catalog["new"], ["model-a", "model-b"])
        self.assertEqual(catalog["dead"], [])
        self.assertNotIn("disabled", catalog)
        self.assertEqual(catalog["proposed"], ["model-c"])
        self.assertNotIn("token", catalog)

        self.assertEqual(ft["escalations"][0], {"id": "esc-1", "state": "open"})
        self.assertEqual(ft["escalations"][1], {"id": "esc-2", "state": None})
        self.assertEqual(ft["holds"], [{"id": "hold-1", "state": "waiting"}])
        self.assertEqual(
            ft["digest"],
            {"at": "2026-11-30T08:48:00Z", "line": "three models failed"},
        )

        null_digest = sanitize_workboard({"schema": 1, "freetier": {"digest": None}})
        self.assertIsNone(null_digest["freetier"]["digest"])
        bad_digest = sanitize_workboard({"schema": 1, "freetier": {"digest": "nope"}})
        self.assertNotIn("digest", bad_digest["freetier"])
        self.assertEqual(bad_digest["schema"], 1)

    def test_freetier_extra_keys_dropped(self):
        secret = "sk-" + ("C" * 24)
        token = "ghp_" + ("D" * 20)
        data = self._load({
            "schema": 1,
            "generated_at": "2026-11-30T08:48:00Z",
            "freetier": {
                "generated_at": "2026-11-30T08:48:00Z",
                "apiKey": secret,
                "token": token,
                "garbage": {"nested": True},
                "paused": "yes",
                "or_remaining": True,
            },
        })
        self.assertEqual(data["schema"], 1)
        ft = data["freetier"]
        self.assertEqual(set(ft), {"generated_at"})
        blob = json.dumps(ft)
        self.assertNotIn(secret, blob)
        self.assertNotIn(token, blob)
        self.assertNotIn("apiKey", blob)
        self.assertNotIn("garbage", blob)

    def test_missing_freetier_still_loads(self):
        data = self._load({
            "schema": 1,
            "generated_at": "2026-11-30T08:48:00Z",
            "collector": "test-collector",
        })
        self.assertEqual(data["schema"], 1)
        self.assertNotIn("freetier", data)
        self.assertEqual(data["generated_at"], "2026-11-30T08:48:00Z")
        self.assertEqual(data["collector"], "test-collector")

        dropped = self._load({
            "schema": 1,
            "generated_at": "2026-11-30T08:48:00Z",
            "freetier": ["not-an-object"],
        })
        self.assertEqual(dropped["schema"], 1)
        self.assertNotIn("freetier", dropped)

    def test_freetier_generated_at_kept(self):
        stamp = "2026-11-30T16:48:00Z"
        data = self._load({
            "schema": 1,
            "generated_at": stamp,
            "freetier": {"generated_at": stamp},
        })
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["generated_at"], stamp)
        self.assertEqual(data["freetier"]["generated_at"], stamp)

    def test_freetier_list_caps(self):
        data = self._load({
            "schema": 1,
            "generated_at": "2026-11-30T08:48:00Z",
            "freetier": {
                "cooldowns": [
                    {"id": f"c{i}", "remaining_s": i} for i in range(501)
                ],
                "lanes": [
                    {
                        "id": f"l{i}",
                        "model": "m",
                        "provider": "p",
                        "family": "f",
                    }
                    for i in range(501)
                ],
                "escalations": [
                    {"id": f"e{i}", "state": "open"} for i in range(501)
                ],
                "holds": [
                    {"id": f"h{i}", "state": None} for i in range(501)
                ],
                "catalog": {
                    "new": [f"n{i}" for i in range(501)],
                    "dead": [f"d{i}" for i in range(501)],
                    "disabled": [f"x{i}" for i in range(501)],
                    "proposed": [f"p{i}" for i in range(501)],
                },
            },
        })
        self.assertEqual(data["schema"], 1)
        ft = data["freetier"]
        self.assertEqual(len(ft["cooldowns"]), 500)
        self.assertEqual(ft["cooldowns"][0]["id"], "c0")
        self.assertEqual(ft["cooldowns"][-1]["id"], "c499")
        self.assertEqual(len(ft["lanes"]), 500)
        self.assertEqual(ft["lanes"][-1]["id"], "l499")
        self.assertEqual(len(ft["escalations"]), 500)
        self.assertEqual(ft["escalations"][-1]["id"], "e499")
        self.assertEqual(len(ft["holds"]), 500)
        self.assertEqual(ft["holds"][-1]["id"], "h499")
        self.assertIsNone(ft["holds"][-1]["state"])
        for key, prefix in (
            ("new", "n"),
            ("dead", "d"),
            ("disabled", "x"),
            ("proposed", "p"),
        ):
            values = ft["catalog"][key]
            self.assertEqual(len(values), 500)
            self.assertEqual(values[0], f"{prefix}0")
            self.assertEqual(values[-1], f"{prefix}499")


class TestWorkboardS1FixHead(unittest.TestCase):
    """WP-S1 fix R1: repos[*].head passes only as 40 hex chars or null."""

    def test_head_kept_or_dropped(self):
        good = "a" * 40
        data = sanitize_workboard({"pushdeploy": {"enabled": True, "repos": {
            "gcs": {"ahead": 1, "head": good},
            "tower": {"ahead": 0, "head": None},
        }}})
        repos = data["pushdeploy"]["repos"]
        self.assertEqual(repos["gcs"]["head"], good)
        self.assertIsNone(repos["tower"]["head"])
        for bad in ("A" * 40, "a" * 39, "a" * 41, "g" * 40, 7, True, ["a" * 40], "a" * 39 + "\n"):
            data = sanitize_workboard({"pushdeploy": {"repos": {"gcs": {"ahead": 1, "head": bad}}}})
            self.assertNotIn("head", data["pushdeploy"]["repos"]["gcs"], repr(bad))
            self.assertEqual(data["pushdeploy"]["repos"]["gcs"]["ahead"], 1)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# WP-D5: D1-D4 sanitizers, ?view= slicing, ETag and 304.
# ---------------------------------------------------------------------------

from workboard import (  # noqa: E402
    SUMMARY_MAX_BYTES, VIEWS, ViewError, load_workboard_view, slice_workboard, validate_view_params,
)


def _d5_board():
    """Fixture shaped like the live board: 346 items plus every D1-D4 block."""
    items = []
    stages = ["building", "reviewing", "queued", "failed", "merged", "merged", "merged"]
    for n in range(346):
        items.append({
            "id": f"wp-item-{n:03d}", "stage": stages[n % len(stages)], "title": "Work page slice " + "x" * 60,
            "builder": "cc", "model": "sonnet", "reason": "r" * 80, "unknown_item_key": 1,
            "attempts": [{"n": 1}] * 3, "checklist": [{"text": "a" * 40, "done": True}] * 5,
            "superseded": n % 9 == 0, "ended_at": "2026-12-03T09:00:00Z",
        })
    return {
        "schema": 1, "generated_at": "2026-12-03T17:00:00Z", "collector": "workboard-collect",
        "claude": {"profiles": {"p1": {"status": "ok"}}}, "slots": {},
        "items": items, "needs_sarge": [{"id": "ns-1", "type": "ask", "question": "q?"}],
        "queues": [{"id": "ftq"}],
        "accounts": [
            {"id": "p1", "label": "Claude p1", "state": "ok", "evil": 1,
             "overage": {"capable": False, "state": "never", "until": None, "remaining_s": None, "x": 1},
             "cost": {"estimate_usd": None, "estimate_label": "estimate", "basis": "api_equiv", "junk": 2},
             "concurrency": {"used": 1, "max": 1}, "usage": {"pct": None, "jobs": 4}},
            {"id": "cursor", "state": "bogus-state", "overage": {"state": "sideways"}},
        ],
        "pipeline": {"counts": {"total": 5, "by_status": {"queued": 3}, "by_builder": {"cc": 2}},
                     "in_flight": [{"id": "c1", "kind": "build", "builder": "cc", "next": "review", "zz": 1}],
                     "items": [{"id": "wp-d5", "status": "merged", "verdict": "PASS", "builder_family": "claude",
                                "reviewer_family": "openai", "step": 2, "superseded": False,
                                "ended_at": "2026-12-03T16:00:00Z", "zz": 1}],
                     "zz": 1},
        "triage": {"flags": [{"id": "STOP-x", "kind": "stop", "reason": "why", "zz": 1}],
                   "digest": [{"ts": "2026-12-03T16:30:00Z", "job": "j1", "tool": "t", "status": "ok", "level": "OK",
                              "reason": "merged 3", "next": "n", "zz": 1}]},
        "pushdeploy": {"enabled": True, "last_run": 1764781200.5, "last_result": "ok",
                       "last_run_age_s": 12.5, "repos": {"gcs": {"ahead": 0, "zz": 1}}, "flags": {"STOP-x": 1764781200.0},
                       "blocked_since": {"gcs": 1764781000.0}, "secret": "no"},
        "freetier": {
            "generated_at": "2026-12-03T17:00:00Z", "or_remaining": 40, "or_limit": 50, "paused": False,
            "digest": {"at": "2026-12-03T16:30:00Z", "line": "digest line"},
            "lanes": [{"id": f"lane-{n}", "model": "m", "status": "idle"} for n in range(80)],
            "tiers": [{"lane": "a", "rank": 1, "rate": 0.9, "passes": 9, "jobs": 10, "model": "m", "enabled": True, "zz": 1}],
            "cascade": [{"t": 1764781200.0, "event": "e", "action": "handoff", "lane": "a", "reason": "429", "zz": 1}],
            "timeouts": [{"lane": "b", "until": 1764790000.0, "remaining_s": 90, "disabled": False, "probe_pending": True, "consec_fail": 2, "last_kind": "real", "zz": 1}],
            "testing": [{"lane": "c", "model": "m2", "state": "probation", "jobs_done": 8, "jobs_target": 10,
                         "passes": 8, "fails": 0, "distance": {"to_ranked": 2, "to_timeout": 2, "to_disabled": None, "zz": 1},
                         "probe_pending": False, "probe_job": None, "timeout_until": None,
                         "consec_fail": 0, "consec_ok": 8, "timeouts_in_7d": 0, "zz": 1},
                        {"lane": "d", "state": "exploded", "jobs_done": 1}],
            "summary": {"active": 6, "testing": 2, "timeout": 1,
                        "next_reset": {"provider": "openrouter", "until": 1764790000, "remaining_s": 600, "source": "cache", "zz": 1},
                        "top_ranked": {"lane": "a", "model": "m", "rate": 0.9, "zz": 1}, "zz": 1},
            "ladder": {"rungs": [{"lane": "a", "model": "m", "rank": 1, "status": "active", "zz": 1}],
                       "jobs": [{"id": "ftq-1", "lane": "a", "zz": 1, "handoffs": [
                           {"from": "a", "to": "b", "action": "handoff", "reason": "429", "t": 1764781200.0, "zz": 1},
                           {"from": "b", "to": "c", "action": "wait", "reason": "reset", "t": "2026-12-03T16:00:00Z"},
                           {"from": "c", "to": "d", "action": "teleport", "reason": "bad", "t": None}]}], "zz": 1},
            "resets": [{"provider": "openrouter", "model": "m", "kind": "daily", "until": 1764790000.0, "remaining_s": 77, "source": "cache", "zz": 1}],
            "queue": {"counts": {"queued": 3, "running": 1, "bad": "x"}, "next": [{"id": "j1", "state": "queued", "reason": "wait", "body": "NO"}], "zz": 1},
            "catalog": {"age_s": 5, "new": ["m"]},
        },
    }


class TestWorkboardD5Sanitizers(unittest.TestCase):
    def setUp(self):
        self.d = sanitize_workboard(_d5_board())

    def test_every_new_block_drops_unknown_keys(self):
        ft = self.d["freetier"]
        self.assertNotIn("zz", ft["tiers"][0])
        self.assertNotIn("zz", ft["cascade"][0])
        self.assertNotIn("zz", ft["timeouts"][0])
        self.assertNotIn("zz", ft["testing"][0])
        self.assertNotIn("zz", ft["testing"][0]["distance"])
        self.assertNotIn("zz", ft["summary"])
        self.assertNotIn("zz", ft["summary"]["next_reset"])
        self.assertNotIn("zz", ft["summary"]["top_ranked"])
        self.assertNotIn("zz", ft["ladder"])
        self.assertNotIn("zz", ft["ladder"]["rungs"][0])
        self.assertNotIn("zz", ft["ladder"]["jobs"][0])
        self.assertNotIn("zz", ft["ladder"]["jobs"][0]["handoffs"][0])
        self.assertNotIn("zz", ft["resets"][0])
        self.assertNotIn("zz", ft["queue"])
        self.assertNotIn("body", ft["queue"]["next"][0])
        self.assertNotIn("zz", self.d["pipeline"])
        self.assertNotIn("zz", self.d["pipeline"]["in_flight"][0])
        self.assertNotIn("zz", self.d["triage"]["flags"][0])
        self.assertNotIn("zz", self.d["pushdeploy"]["repos"]["gcs"])
        self.assertNotIn("secret", self.d["pushdeploy"])
        self.assertNotIn("evil", self.d["accounts"][0])
        self.assertNotIn("x", self.d["accounts"][0]["overage"])
        self.assertNotIn("junk", self.d["accounts"][0]["cost"])

    def test_known_keys_are_kept(self):
        ft = self.d["freetier"]
        t = ft["testing"][0]
        self.assertEqual((t["jobs_done"], t["jobs_target"], t["state"]), (8, 10, "probation"))
        self.assertEqual(t["distance"], {"to_ranked": 2, "to_timeout": 2, "to_disabled": None})
        self.assertEqual(ft["tiers"][0]["rate"], 0.9)
        self.assertEqual(ft["tiers"][0]["jobs"], 10)
        self.assertEqual(ft["cascade"][0]["t"], 1764781200.0)
        self.assertTrue(ft["timeouts"][0]["probe_pending"])
        self.assertEqual(ft["summary"]["next_reset"]["remaining_s"], 600)
        self.assertEqual(ft["summary"]["top_ranked"]["lane"], "a")
        self.assertEqual(ft["ladder"]["rungs"][0]["rank"], 1)
        self.assertEqual(ft["ladder"]["jobs"][0]["handoffs"][0]["reason"], "429")
        self.assertEqual(ft["queue"]["counts"], {"queued": 3, "running": 1})
        self.assertEqual(ft["resets"][0]["kind"], "daily")
        self.assertEqual(self.d["pipeline"]["in_flight"][0]["next"], "review")
        self.assertEqual(self.d["pushdeploy"]["last_run"], 1764781200.5)
        self.assertEqual(self.d["accounts"][0]["cost"]["estimate_label"], "estimate")
        self.assertIsNone(self.d["accounts"][0]["cost"]["estimate_usd"])
        self.assertEqual(self.d["accounts"][0]["overage"]["state"], "never")
        self.assertIs(self.d["items"][0]["superseded"], True)

    def test_collector_shaped_blocks_keep_emitted_fields(self):
        d = self.d
        self.assertEqual(d["pipeline"]["counts"]["total"], 5)
        self.assertEqual(d["pipeline"]["items"][0]["reviewer_family"], "openai")
        self.assertEqual(d["pipeline"]["items"][0]["step"], 2)
        self.assertEqual(d["triage"]["digest"][0]["reason"], "merged 3")
        self.assertEqual(d["triage"]["digest"][0]["job"], "j1")
        pd = d["pushdeploy"]
        self.assertEqual(pd["repos"], {"gcs": {"ahead": 0}})
        self.assertEqual(pd["flags"], {"STOP-x": 1764781200.0})
        self.assertEqual(pd["blocked_since"], {"gcs": 1764781000.0})
        self.assertEqual(pd["last_run_age_s"], 12.5)
        ft = d["freetier"]
        self.assertEqual((ft["timeouts"][0]["remaining_s"], ft["timeouts"][0]["disabled"]), (90, False))
        self.assertEqual(ft["resets"][0]["remaining_s"], 77)
        for st in ("green", "amber", "red", "stale"):
            out = sanitize_workboard({"schema": 1, "accounts": [{"id": "a", "state": st}]})
            self.assertEqual(out["accounts"][0]["state"], st)

    def test_bad_enum_values_are_dropped(self):
        ft = self.d["freetier"]
        self.assertNotIn("state", ft["testing"][1])
        actions = [h["action"] for h in ft["ladder"]["jobs"][0]["handoffs"] if "action" in h]
        self.assertEqual(actions, ["handoff", "wait"])
        self.assertNotIn("action", ft["ladder"]["jobs"][0]["handoffs"][2])
        self.assertNotIn("state", self.d["accounts"][1])
        self.assertNotIn("state", self.d["accounts"][1]["overage"])

    def test_wrong_types_drop_the_key_and_blocks_may_be_absent(self):
        out = sanitize_workboard({"schema": 1, "freetier": {"testing": "nope", "ladder": [], "summary": 5},
                                  "accounts": {"a": 1}, "pipeline": "x", "pushdeploy": None})
        self.assertEqual(out["freetier"], {})
        for k in ("accounts", "pipeline", "pushdeploy", "triage"):
            self.assertNotIn(k, out)

    def test_secrets_in_new_strings_are_masked(self):
        raw = _d5_board()
        raw["freetier"]["ladder"]["jobs"][0]["handoffs"][0]["reason"] = "sk-" + "A" * 24
        out = sanitize_workboard(raw)
        self.assertNotIn("AAAA", json.dumps(out))

    def test_realistic_ids_survive_masking(self):
        raw = _d5_board()
        raw["freetier"]["ladder"]["jobs"][0]["id"] = "ftq-20261203-094512-a1b2c3d4"
        out = sanitize_workboard(raw)
        self.assertEqual(out["freetier"]["ladder"]["jobs"][0]["id"], "ftq-20261203-094512-a1b2c3d4")
        self.assertEqual(out["items"][0]["id"], "wp-item-000")


class TestWorkboardD5Views(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "workboard.json"
        board = _d5_board()
        board["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.path.write_text(json.dumps(board))

    def tearDown(self):
        self.tmp.cleanup()

    def _get(self, view=None, params=None, inm=None):
        return load_workboard_view(self.path, view, params, inm)

    def test_unsliced_is_schema_one_document(self):
        code, payload, headers = self._get()
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["data"]["schema"], 1)
        self.assertEqual(len(payload["data"]["items"]), 346)
        self.assertIn("lanes", payload["data"]["freetier"])
        self.assertIn("ladder", payload["data"]["freetier"])
        self.assertIn("age_s", payload)
        self.assertNotIn("view", payload)
        self.assertIn("ETag", headers)

    def test_unknown_view_is_400(self):
        for bad in ("nope", "", "SUMMARY", "summary;x", "../x"):
            code, payload, _ = self._get(bad)
            self.assertEqual(code, 400, bad)
            self.assertFalse(payload["ok"])

    def test_bad_pipeline_params_are_400(self):
        for params in ({"limit": "0"}, {"limit": "x"}, {"cursor": "-1"}, {"stage": "A B"}):
            self.assertEqual(self._get("pipeline", params)[0], 400, params)

    def test_summary_size_and_contents(self):
        code, payload, _ = self._get("summary")
        self.assertEqual(code, 200)
        size = len(json.dumps(payload, separators=(",", ":")).encode())
        self.assertLess(size, SUMMARY_MAX_BYTES)
        self.assertLess(size, 40 * 1024)
        data = payload["data"]
        self.assertEqual(payload["view"], "summary")
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["freetier"], {"summary": self.d_summary()})
        self.assertNotIn("ladder", json.dumps(data))
        self.assertNotIn("lanes", data.get("freetier", {}))
        self.assertNotIn("lanes", data)
        self.assertNotIn("items", data)
        self.assertLessEqual(len(data["next"]), 5)
        self.assertTrue(all("attempts" not in i for i in data["running"]))
        self.assertIn("accounts", data)
        self.assertEqual(data["today"]["line"], "digest line")

    def d_summary(self):
        return sanitize_workboard(_d5_board())["freetier"]["summary"]

    def test_freeroute_view(self):
        _, payload, _ = self._get("freeroute")
        ft = payload["data"]["freetier"]
        for key in ("tiers", "testing", "ladder", "cascade", "resets", "catalog", "or_remaining", "or_limit"):
            self.assertIn(key, ft)
        self.assertNotIn("lanes", ft)
        self.assertNotIn("items", payload["data"])

    def test_other_views_are_slices(self):
        for view in VIEWS:
            code, payload, _ = self._get(view)
            self.assertEqual(code, 200, view)
            self.assertNotIn("lanes", payload["data"].get("freetier", {}), view)
        self.assertIn("pushdeploy", self._get("ship")[1]["data"])
        self.assertIn("digest", self._get("digest")[1]["data"]["triage"])
        self.assertIn("accounts", self._get("accounts")[1]["data"])
        self.assertIn("queue", self._get("queue")[1]["data"]["freetier"])

    def test_pipeline_paging_and_stage_filter(self):
        _, payload, _ = self._get("pipeline", {"limit": "10"})
        self.assertEqual(len(payload["data"]["items"]), 10)
        self.assertEqual(payload["data"]["next_cursor"], "10")
        _, p2, _ = self._get("pipeline", {"stage": "failed", "limit": "500"})
        self.assertTrue(all(i["stage"] == "failed" for i in p2["data"]["items"]))
        self.assertIsNone(p2["data"]["next_cursor"])
        _, last, _ = self._get("pipeline", {"cursor": "340", "limit": "50"})
        self.assertEqual(len(last["data"]["items"]), 6)
        self.assertIsNone(last["data"]["next_cursor"])

    def test_pipeline_pages_jobadvance_only_board(self):
        board = json.loads(self.path.read_text())
        board["items"] = []
        board["pipeline"]["items"] = [
            {"id": "wait-first", "status": "held", "reviewer": "cc", "verdict": "FIX NEEDED"},
            {"id": "done", "status": "merged"},
            {"id": "wait-last", "status": "held"},
        ]
        self.path.write_text(json.dumps(board))

        params = {"stage": "held", "limit": "1"}
        _, payload, _ = self._get("pipeline", params)
        first = payload["data"]
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["items"], [])
        self.assertEqual(first["pipeline"]["items"], [board["pipeline"]["items"][0]])
        self.assertEqual(first["pipeline"]["counts"]["total"], 5)
        self.assertEqual(first["pipeline"]["in_flight"][0]["id"], "c1")
        self.assertEqual(first["next_cursor"], "1")

        _, payload, _ = self._get("pipeline", {**params, "cursor": first["next_cursor"]})
        last = payload["data"]
        self.assertEqual(last["total"], 2)
        self.assertEqual(last["pipeline"]["items"], [board["pipeline"]["items"][2]])
        self.assertIsNone(last["next_cursor"])

    def test_pipeline_limit_and_cursor_span_both_feeds(self):
        board = json.loads(self.path.read_text())
        board["items"] = [{"id": "board-first", "stage": "queued"}, {"id": "board-done", "stage": "merged"}]
        board["pipeline"]["items"] = [
            {"id": "queue-first", "status": "queued"},
            {"id": "queue-done", "status": "merged"},
            {"id": "queue-last", "status": "queued"},
        ]
        self.path.write_text(json.dumps(board))

        params = {"stage": "queued", "limit": "2"}
        _, payload, _ = self._get("pipeline", params)
        first = payload["data"]
        self.assertEqual(first["total"], 3)
        self.assertEqual([row["id"] for row in first["items"]], ["board-first"])
        self.assertEqual(first["pipeline"]["items"], [board["pipeline"]["items"][0]])
        self.assertEqual(first["next_cursor"], "2")

        _, payload, _ = self._get("pipeline", {**params, "cursor": first["next_cursor"]})
        last = payload["data"]
        self.assertEqual(last["total"], 3)
        self.assertEqual(last["items"], [])
        self.assertEqual(last["pipeline"]["items"], [board["pipeline"]["items"][2]])
        self.assertIsNone(last["next_cursor"])

    def test_etag_304_round_trip(self):
        code, _, headers = self._get("summary")
        etag = headers["ETag"]
        code, payload, h2 = self._get("summary", inm=etag)
        self.assertEqual(code, 304)
        self.assertIsNone(payload)
        self.assertEqual(h2["ETag"], etag)
        # another view or param has another tag
        self.assertEqual(self._get("freeroute", inm=etag)[0], 200)
        self.assertEqual(self._get("pipeline", {"limit": "5"}, inm=etag)[0], 200)
        # unsliced too
        _, _, hf = self._get()
        self.assertEqual(self._get(None, inm=hf["ETag"])[0], 304)
        self.assertEqual(self._get(None, inm='W/"other"')[0], 200)
        # new generated_at -> new tag
        board = json.loads(self.path.read_text())
        board["generated_at"] = "2099-01-01T00:00:00Z"
        self.path.write_text(json.dumps(board))
        self.assertEqual(self._get("summary", inm=etag)[0], 200)

    def test_error_documents_have_no_etag(self):
        self.path.unlink()
        code, payload, headers = self._get("summary")
        self.assertEqual(code, 200)
        self.assertEqual(payload["error"], "no_data")
        self.assertEqual(headers, {})

    def test_slice_rejects_unknown_view(self):
        with self.assertRaises(Exception):
            slice_workboard({}, "bogus")


from datetime import datetime, timezone  # noqa: E402


class TestWorkboardFixR1(unittest.TestCase):
    def _board(self):
        d = sanitize_workboard(_d5_board())
        d["items"] = [{"id": "a", "stage": "gate"}, {"id": "b", "stage": "merge_test"},
                      {"id": "c", "stage": "verifying"}, {"id": "d", "stage": "merged"}]
        d["queues"] = [{"id": "fu", "paused": False}, {"id": "queue"}, {"id": "fu-queue"}, {"id": "main"}]
        return d

    def test_summary_running_includes_active_job_stages(self):
        out = slice_workboard(self._board(), "summary")
        self.assertEqual([i["id"] for i in out["running"]], ["a", "b", "c"])

    def test_queue_view_ignores_retired_fu_rows(self):
        out = slice_workboard(self._board(), "queue")
        self.assertEqual([q["id"] for q in out["queues"]], ["main"])
        self.assertEqual(out["pipeline"]["in_flight"][0]["id"], "c1")

    def test_query_validated_without_a_board(self):
        missing = "/nonexistent/workboard.json"
        bad = [("summary", {"stage": "x"}), ("summary", {"junk": "1"}), ("pipeline", {"stage": ""}),
               ("pipeline", {"limit": "501"}), ("pipeline", {"limit": ""}), ("pipeline", {"cursor": "-1"}),
               ("pipeline", {"nope": "1"}), ("", {}), (None, {"stage": "x"})]
        for view, params in bad:
            code, _, _ = load_workboard_view(missing, view, params)
            self.assertEqual(code, 400, (view, params))
        self.assertEqual(load_workboard_view(missing, "pipeline", {"limit": "500"})[0], 200)


class TestWorkboardFixR2(unittest.TestCase):
    def _board(self):
        d = sanitize_workboard(_d5_board())
        d["items"] = [{"id": "a", "stage": "gate"}]
        return d

    def test_summary_carries_triage_flags_without_failed_job(self):
        d = self._board()
        d["triage"] = {"flags": [{"kind": "stop", "id": "stop-x", "since": "2026-12-03T09:00:00Z", "reason": "r"}],
                       "digest": [{"job": "j"}]}
        out = slice_workboard(d, "summary")
        self.assertEqual(out["attention"], [])
        self.assertEqual(out["triage"]["flags"][0]["id"], "stop-x")
        self.assertNotIn("digest", out["triage"])

    def test_summary_resolves_answers_withdrawals_before_cap(self):
        d = self._board()
        rows = []
        for n in range(12):  # 12 answered asks, each with its own answer event
            rows.append({"id": f"old-{n}", "question": "q", "type": "ask"})
            rows.append({"id": f"old-{n}", "type": "answer", "answer": "yes"})
        rows.append({"id": "gone", "question": "q", "type": "ask"})
        rows.append({"id": "gone", "type": "withdraw"})
        rows.append({"id": "fu-queue-stopped", "text": "FU queue stopped", "severity": "warn"})
        rows.append({"id": "alert-1", "text": "disk", "severity": "warn"})
        rows.append({"id": "live", "question": "q", "type": "ask"})
        rows.append({"id": "live", "question": "q", "type": "ask"})  # duplicate id
        d["needs_sarge"] = rows
        out = slice_workboard(d, "summary")
        self.assertEqual([n["id"] for n in out["needs_sarge"]], ["alert-1", "live"])

    def test_stage_rejects_trailing_newline(self):
        for params in ({"stage": "gate\n"}, {"stage": "gate\n\n"}):
            with self.assertRaises(ViewError):
                validate_view_params("pipeline", params)
            with self.assertRaises(ViewError):
                slice_workboard(self._board(), "pipeline", params)
        validate_view_params("pipeline", {"stage": "gate"})


class TestWorkboardFixR3(unittest.TestCase):
    def test_pipeline_count_maps_drop_secret_keys(self):
        # The full key masks as a URL credential. A 40-character prefix
        # ends before the @ and would escape URL credential masking.
        secret_key = "https://" + "lowercase" * 5 + "@example.invalid"
        long_label = "long-builder-" + "worker-" * 5
        data = sanitize_workboard({"pipeline": {"counts": {
            "by_status": {"queued": 3, secret_key: 2},
            "by_builder": {"cc": 1, secret_key: 2, long_label: 4},
        }}})

        for view in (data, slice_workboard(data, "pipeline"), slice_workboard(data, "queue")):
            counts = view["pipeline"]["counts"]
            self.assertEqual(counts["by_status"], {"queued": 3})
            self.assertEqual(counts["by_builder"], {"cc": 1, long_label[:40]: 4})

    def test_summary_attention_includes_problem_flags_and_unverified_claims(self):
        data = sanitize_workboard({"items": [
            *({"id": f"healthy-{n}", "stage": "building"} for n in range(20)),
            {"id": "claims", "stage": "verifying", "claimed_unverified": 2},
            {"id": "flagged", "stage": "gate", "problem": "review needed"},
            {"id": "failed", "stage": "failed"},
            {"id": "clear", "stage": "verifying", "problem": None, "claimed_unverified": 0},
            {"id": "unchecked", "stage": "verifying", "claimed_unverified": None},
        ]})

        rows = slice_workboard(data, "summary")["attention"]
        self.assertEqual([row["id"] for row in rows], ["claims", "flagged", "failed"])
        self.assertEqual(rows[0]["claimed_unverified"], 2)
        self.assertEqual(rows[1]["problem"], "review needed")

    def test_summary_next_includes_free_tier_queue_reasons_within_limit(self):
        raw = {"freetier": {"queue": {"next": [
            {"id": "free-1", "state": "blocked_input", "reason": "waiting on lane", "body": "drop"},
        ]}}}
        data = sanitize_workboard(raw)
        next_rows = slice_workboard(data, "summary")["next"]
        self.assertEqual(next_rows, [
            {"id": "free-1", "state": "blocked_input", "reason": "waiting on lane"},
        ])

        raw["items"] = [{"id": f"job-{n}", "stage": "queued"} for n in range(6)]
        next_rows = slice_workboard(sanitize_workboard(raw), "summary")["next"]
        self.assertEqual(len(next_rows), 5)
        self.assertEqual([r["id"] for r in next_rows], ["free-1", "job-0", "job-1", "job-2", "job-3"])

    def test_queue_keeps_waiting_pipeline_items_within_sanitizer_limit(self):
        data = sanitize_workboard({"pipeline": {
            "counts": {"total": 113},
            "in_flight": [{"id": "chain", "next": "review"}],
            "items": [
                {"id": "held", "status": "held", "builder": "cc", "body": "drop"},
                {"id": "active", "status": "running"},
                {"id": "done", "status": "merged"},
                *({"id": f"job-{n}", "status": "queued"} for n in range(110)),
            ],
        }})
        pipe = slice_workboard(data, "queue")["pipeline"]
        self.assertEqual(pipe["counts"]["total"], 113)
        self.assertEqual(pipe["in_flight"], [{"id": "chain", "next": "review"}])
        self.assertEqual(pipe["items"], [
            {"id": "held", "status": "held", "builder": "cc"},
            *({"id": f"job-{n}", "status": "queued"} for n in range(97)),
        ])

    def test_summary_next_includes_jobadvance_when_free_route_fills_the_cap(self):
        data = sanitize_workboard({
            "freetier": {"queue": {"next": [
                {"id": f"free-{n}", "state": "queued", "reason": "waiting on lane"} for n in range(5)
            ]}},
            "items": [{"id": "board-queued", "stage": "queued"}],
            "pipeline": {"items": [
                {"id": "jobadvance-paid", "status": "paid_wait", "builder": "codex"},
                {"id": "jobadvance-running", "status": "launched"},
                {"id": "jobadvance-held", "status": "held"},
            ]},
        })

        rows = slice_workboard(data, "summary")["next"]
        self.assertEqual([row["id"] for row in rows], [
            "free-0", "jobadvance-paid", "board-queued", "free-1", "jobadvance-held",
        ])
        self.assertEqual(rows[0]["reason"], "waiting on lane")
        self.assertEqual(rows[1], {"id": "jobadvance-paid", "stage": "paid_wait", "builder": "codex"})

    def test_queue_includes_jobadvance_paid_wait(self):
        data = sanitize_workboard({"pipeline": {"items": [
            {"id": "jobadvance-paid", "status": "paid_wait", "builder": "codex"},
            {"id": "jobadvance-running", "status": "launched"},
        ]}})

        self.assertEqual(slice_workboard(data, "queue")["pipeline"]["items"], [
            {"id": "jobadvance-paid", "status": "paid_wait", "builder": "codex"},
        ])

    def test_summary_checks_needs_sarge_eligibility_before_dedup_and_cap(self):
        data = sanitize_workboard({"needs_sarge": [
            *({"id": f"blank-{n}"} for n in range(10)),
            {"id": "question"},
            {"id": "blanks", "text": "  "},
            {"id": "question", "question": "Which lane?"},
            {"id": "alert", "text": "Check disk space"},
            {"id": "options", "options": ["one", "two"]},
            {"id": "asked", "asked_at": "2026-12-03T09:00:00Z"},
            {"id": "typed", "type": "ask", "question": "Proceed?"},
        ]})

        rows = slice_workboard(data, "summary")["needs_sarge"]
        self.assertEqual([row["id"] for row in rows], ["question", "alert", "options", "asked", "typed"])
        self.assertEqual(rows[0]["question"], "Which lane?")

    def test_pipeline_total_is_optional_and_preserves_zero(self):
        maps = {"by_status": {"queued": 3}, "by_builder": {}}
        for fields in ({}, {"total": None}, {"total": "9"}, {"total": False}, {"total": -1}):
            with self.subTest(fields=fields):
                data = sanitize_workboard({"pipeline": {"counts": {**maps, **fields}}})
                self.assertEqual(data["pipeline"]["counts"], maps)

        reported = {**maps, "total": 0}
        data = sanitize_workboard({"pipeline": {"counts": reported}})
        self.assertEqual(data["pipeline"]["counts"], reported)


def _dispatch_keys(value):
    """Every dict key in a sanitized dispatch block."""
    found = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(key)
            found.update(_dispatch_keys(item))
    elif isinstance(value, list):
        for item in value:
            found.update(_dispatch_keys(item))
    return found


_DISPATCH_ALLOWED_KEYS = {
    "schema", "read_at", "queue_mtime", "read", "count", "truncated", "inputs",
    "chains", "tick_state", "held", "slices", "needs_sarge", "landed", "alerts",
    "items", "id", "column", "step", "round", "name", "label", "waiting", "kind",
    "text", "priority", "repo", "branch", "chain", "land", "state",
    "allow_sensitive_land", "allow_sensitive_land_by", "requires", "push_policy",
    "free_rescue", "at", "time", "why", "self_review", "queue_pos", "pos", "of",
    "lane", "role", "slice", "since", "detail", "outcome", "commit", "ts", "note",
    "severity",
}


class TestDispatchAllowlist(unittest.TestCase):
    """TFS-15: board.dispatch is an allowlist. The existing GET serves sanitize_workboard."""

    def _note(self):
        tail = "TAILMARKER-END-OF-NOTE"
        note = (("gate is waiting " * 400)[:5000 - len(tail)]) + tail
        self.assertEqual(len(note), 5000)
        self.assertTrue(note.endswith(tail))
        return note

    def _raw(self):
        note = self._note()
        return {
            "schema": 1,
            "generated_at": "2026-12-14T17:00:00Z",
            "prompt": "do not forward",
            "dispatch": {
                "schema": 1,
                "read_at": 1765000000,
                "queue_mtime": 1764990000,
                "read": True,
                "count": 1,
                "truncated": False,
                "inputs": {"chains": True, "tick_state": True, "held": False, "prompt": "no"},
                "jobs": [{"name": "hidden"}],
                "slices": [{
                    "id": "nc-tower-tfs-15",
                    "column": "review",
                    "step": {"name": "review", "round": 2, "label": "Review r2", "prompt": "no"},
                    "round": 2,
                    "waiting": {"kind": "grant", "text": "awaiting Sarge grant", "prompt": "no"},
                    "priority": "front",
                    "repo": "nc-tower",
                    "branch": "feat/nc-tower-tfs-15-free",
                    "chain": "tfs",
                    "land": {
                        "state": "awaiting_sarge_grant",
                        "allow_sensitive_land": True,
                        "allow_sensitive_land_by": "sarge",
                        "requires": "tests",
                        "push_policy": "handback",
                        "prompt": "no",
                    },
                    "free_rescue": {"id": "ftq-1", "at": "2026-12-14 09:00:00", "why": "replan failed", "prompt": "no"},
                    "self_review": False,
                    "queue_pos": {"pos": 2, "of": 9, "lane": "supergrok", "role": "build", "prompt": "no"},
                    "prompt": "do not copy the row body",
                    "notes": note,
                }],
                "needs_sarge": {"read": True, "items": [{
                    "id": "grant:nc-tower-tfs-15", "kind": "grant", "slice": "nc-tower-tfs-15",
                    "branch": "feat/nc-tower-tfs-15-free", "repo": "nc-tower",
                    "since": "2026-12-14 09:00:00", "detail": "awaiting Sarge grant", "prompt": "no",
                }], "count": 1, "truncated": False, "prompt": "no"},
                "landed": {"read": True, "items": [{
                    "slice": "older", "outcome": "landed", "branch": "feat/older", "repo": "nc-tower",
                    "commit": "abc1234", "ts": "2026-12-13 09:00:00", "note": note, "prompt": "no",
                }], "count": 1, "truncated": False},
                "alerts": {"read": True, "items": [{
                    "id": "failed:other", "kind": "failed", "severity": "error", "slice": "other",
                    "ts": "2026-12-14 08:00:00", "text": "see sk-FAKEFAKEFAKE1234 now", "prompt": "no",
                }], "count": 1, "truncated": False},
            },
        }

    def test_unknown_key_is_dropped(self):
        out = sanitize_workboard(self._raw())
        block = out["dispatch"]
        self.assertNotIn("prompt", out)
        self.assertNotIn("jobs", block)
        self.assertNotIn("prompt", block["inputs"])
        row = block["slices"][0]
        self.assertNotIn("prompt", row)
        self.assertNotIn("notes", row)
        self.assertNotIn("prompt", row["step"])
        self.assertNotIn("prompt", row["waiting"])
        self.assertNotIn("prompt", row["land"])
        self.assertNotIn("prompt", row["free_rescue"])
        self.assertNotIn("prompt", row["queue_pos"])
        self.assertNotIn("prompt", block["needs_sarge"])
        self.assertNotIn("prompt", block["needs_sarge"]["items"][0])
        self.assertNotIn("prompt", block["landed"]["items"][0])
        self.assertNotIn("prompt", block["alerts"]["items"][0])
        self.assertTrue(_dispatch_keys(block) <= _DISPATCH_ALLOWED_KEYS)

    def test_five_thousand_character_note_is_cut(self):
        note = self._note()
        out = sanitize_workboard(self._raw())["dispatch"]
        kept = out["landed"]["items"][0]["note"]
        self.assertEqual(len(kept), 120)
        self.assertEqual(kept, note[:120])
        self.assertNotIn("TAILMARKER-END-OF-NOTE", kept)
        self.assertNotIn(note, json.dumps(out))

    def test_key_shaped_value_is_masked(self):
        out = sanitize_workboard(self._raw())["dispatch"]
        text = out["alerts"]["items"][0]["text"]
        self.assertIn("[MASKED]", text)
        self.assertNotIn("sk-FAKE", text)
        self.assertNotIn("sk-FAKEFAKEFAKE1234", json.dumps(out))
        self.assertTrue(text.startswith("see "))
        self.assertTrue(text.endswith(" now"))

    def test_known_slice_fields_survive(self):
        block = sanitize_workboard(self._raw())["dispatch"]
        self.assertEqual(block["schema"], 1)
        self.assertEqual(block["read_at"], 1765000000)
        self.assertEqual(block["queue_mtime"], 1764990000)
        self.assertIs(block["read"], True)
        self.assertEqual(block["count"], 1)
        self.assertIs(block["truncated"], False)
        self.assertEqual(block["inputs"], {"chains": True, "tick_state": True, "held": False})
        row = block["slices"][0]
        self.assertEqual(row["id"], "nc-tower-tfs-15")
        self.assertEqual(row["column"], "review")
        self.assertEqual(row["step"], {"name": "review", "round": 2, "label": "Review r2"})
        self.assertEqual(row["round"], 2)
        self.assertEqual(row["waiting"], {"kind": "grant", "text": "awaiting Sarge grant"})
        self.assertEqual(row["priority"], "front")
        self.assertEqual(row["repo"], "nc-tower")
        self.assertEqual(row["branch"], "feat/nc-tower-tfs-15-free")
        self.assertEqual(row["chain"], "tfs")
        self.assertEqual(row["land"], {
            "state": "awaiting_sarge_grant",
            "allow_sensitive_land": True,
            "allow_sensitive_land_by": "sarge",
            "requires": "tests",
            "push_policy": "handback",
        })
        self.assertEqual(row["free_rescue"], {"id": "ftq-1", "at": "2026-12-14 09:00:00", "why": "replan failed"})
        self.assertIs(row["self_review"], False)
        self.assertEqual(row["queue_pos"], {"pos": 2, "of": 9, "lane": "supergrok", "role": "build"})
        need = block["needs_sarge"]["items"][0]
        self.assertEqual(need["kind"], "grant")
        self.assertEqual(need["slice"], "nc-tower-tfs-15")
        self.assertEqual(block["landed"]["items"][0]["commit"], "abc1234")
        self.assertEqual(block["landed"]["items"][0]["outcome"], "landed")

    def test_null_lists_stay_null(self):
        out = sanitize_workboard({"schema": 1, "dispatch": {
            "read_at": 1765000000,
            "slices": None,
            "needs_sarge": {"read": False, "items": None},
            "landed": None,
            "alerts": {"read": False, "items": None},
        }})["dispatch"]
        self.assertIsNone(out["slices"])
        self.assertIsNone(out["landed"])
        self.assertEqual(out["needs_sarge"], {"read": False, "items": None})
        self.assertEqual(out["alerts"], {"read": False, "items": None})
        self.assertNotIn("count", out["needs_sarge"])

    def test_empty_list_is_not_rewritten_as_null(self):
        out = sanitize_workboard({"dispatch": {
            "landed": {"read": True, "items": [], "count": 0},
        }})["dispatch"]
        self.assertEqual(out["landed"], {"read": True, "items": [], "count": 0})

    def test_landed_is_capped_at_50(self):
        items = [{"slice": "s%02d" % n, "note": "kept", "prompt": "no"} for n in range(60)]
        out = sanitize_workboard({"dispatch": {"landed": {
            "read": True, "items": items, "count": 60, "truncated": False,
        }}})["dispatch"]["landed"]
        self.assertEqual(len(out["items"]), 50)
        self.assertEqual(out["items"][0]["slice"], "s00")
        self.assertEqual(out["items"][-1]["slice"], "s49")
        self.assertIs(out["truncated"], True)
        self.assertEqual(out["count"], 60)
        self.assertNotIn("prompt", out["items"][0])

    def test_bad_dispatch_shape_is_omitted(self):
        for bad in ("x", ["slices"], 1, None, True):
            out = sanitize_workboard({"schema": 1, "dispatch": bad})
            self.assertNotIn("dispatch", out, bad)

    def test_missing_dispatch_is_not_invented(self):
        out = sanitize_workboard({"schema": 1, "generated_at": "2026-12-14T17:00:00Z"})
        self.assertNotIn("dispatch", out)

    def test_unknown_column_is_dropped_and_rescue_time_alias_survives(self):
        out = sanitize_workboard({"dispatch": {"slices": [{
            "id": "s1", "column": "launching",
            "free_rescue": {"id": "ftq-9", "time": "2026-12-14 09:00:00", "why": "short why"},
        }]}})["dispatch"]["slices"][0]
        self.assertNotIn("column", out)
        self.assertEqual(out["free_rescue"], {"id": "ftq-9", "time": "2026-12-14 09:00:00", "why": "short why"})

    def test_existing_get_returns_the_block(self):
        raw = self._raw()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workboard.json"
            path.write_text(json.dumps(raw))
            res = load_workboard(path)
        self.assertTrue(res["ok"])
        block = res["data"]["dispatch"]
        self.assertEqual(block["slices"][0]["id"], "nc-tower-tfs-15")
        self.assertNotIn("prompt", json.dumps(block))
        self.assertNotIn("sk-FAKEFAKEFAKE1234", json.dumps(block))
        self.assertEqual(len(block["landed"]["items"][0]["note"]), 120)
