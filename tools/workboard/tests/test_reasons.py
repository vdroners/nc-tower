# -*- coding: utf-8 -*-
"""
tools/workboard/tests/test_reasons.py
Unit tests for tools/workboard/reasons.py
"""

import unittest
from tools.workboard.reasons import CAUSES, classify, group


class TestReasons(unittest.TestCase):

    def test_classify_causes(self):
        # Realistic rows matching required causes
        test_cases = [
            ({"outcome": "failed", "reason": "empty_reply"}, "empty_reply"),
            ({"reason": "context_overflow", "note": "hit limit"}, "request_too_large"),
            ({"note": "contains 413 error"}, "request_too_large"),
            ({"gate_verdict": "fail", "reason": "aborted_denied_execs"}, "denied_exec"),
            ({"reason": "provider_wait"}, "rate_limit"),
            ({"reason": "rate_limit"}, "rate_limit"),
            ({"outcome": "merge_test_failed"}, "merge_test_failed"),
            ({"note": "FIX NEEDED"}, "gate_fix_needed"),
            ({"status": "built/incomplete_unverified"}, "incomplete_unverified"),
            ({"outcome": "success", "reason": "ok"}, "unknown"),
        ]

        for row, expected_cause in test_cases:
            res = classify(row)
            self.assertEqual(res["cause"], expected_cause, f"Row {row} expected {expected_cause}, got {res}")
            self.assertIn("next_step", res)
            self.assertIn("label", res)

    def test_classify_unknown(self):
        row = {"outcome": "weird", "reason": "unknown_bug"}
        res = classify(row)
        self.assertEqual(res["cause"], "unknown")
        self.assertTrue(res["label"].startswith("unclassified:"))

    def test_group_and_ordering(self):
        now = 1000000.0
        items = [
            {"job": "job1", "ts_epoch": 999000.0, "row": {"reason": "rate_limit"}, "review_path": "rev1"},
            {"job": "job2", "ts_epoch": 999500.0, "row": {"outcome": "merge_conflict"}, "review_path": "rev2"},
            {"job": "job3", "ts_epoch": 998000.0, "row": {"outcome": "merge_conflict"}, "review_path": "rev3"},
            {"job": "job1", "ts_epoch": 999100.0, "row": {"reason": "rate_limit"}, "review_path": "rev1"}, # duplicate job+cause should be deduped
        ]

        groups = group(items, now)
        self.assertEqual(len(groups), 2)
        
        # merge_conflict has higher severity (0) than rate_limit (6)
        self.assertEqual(groups[0]["cause"], "merge_conflict")
        self.assertEqual(groups[0]["count"], 2)  # job2, job3
        self.assertEqual(groups[1]["cause"], "rate_limit")
        self.assertEqual(groups[1]["count"], 1)  # job1

        self.assertIn("oldest_age_text", groups[0])
        self.assertIn("newest_age_text", groups[0])
        self.assertIn("review_paths", groups[0])

    def test_group_empty_and_ages(self):
        self.assertEqual(group([], 1000.0), [])
        
        items = [{"job": "j1", "ts_epoch": 500.0, "row": {"reason": "timeout"}}]
        groups = group(items, 1000.0)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["cause"], "timeout")
        self.assertTrue(groups[0]["oldest_age_text"].endswith("ago"))


if __name__ == "__main__":
    unittest.main()
