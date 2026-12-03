# -*- coding: utf-8 -*-
"""Unit tests for tools/workboard/reasons.py"""

import unittest
from tools.workboard.reasons import CAUSES, classify, group


class TestReasons(unittest.TestCase):

    def test_classify_all_causes(self):
        cases = [
            ({"outcome": "provider_wait", "reason": "rate_limit"}, "rate_limit"),
            ({"outcome": "context_overflow", "reason": "context_overflow"}, "request_too_large"),
            ({"note": "HTTP 413 payload"}, "request_too_large"),
            ({"outcome": "GATE_FAILED", "reason": "aborted_denied_execs"}, "denied_exec"),
            ({"outcome": "failed", "reason": "empty_reply"}, "empty_reply"),
            ({"reason": "no_commits"}, "no_commits"),
            ({"reason": "tests_failed"}, "tests_failed"),
            ({"outcome": "merge_conflict"}, "merge_conflict"),
            ({"outcome": "merge_test_failed"}, "merge_test_failed"),
            ({"note": "merge test failed"}, "merge_test_failed"),
            ({"gate_verdict": "fail"}, "gate_failed"),
            ({"note": "FIX NEEDED"}, "gate_fix_needed"),
            ({"reason": "timeout"}, "timeout"),
            ({"status": "blocked-secret-scan"}, "blocked_input"),
            ({"outcome": "built", "reason": "incomplete_unverified"}, "incomplete_unverified"),
            ({"reason": "provider_error"}, "provider_error"),
            ({"outcome": "weird", "reason": "mystery"}, "unknown"),
        ]
        seen = set()
        for row, expected in cases:
            res = classify(row)
            self.assertEqual(res["cause"], expected, f"Row {row} -> {res}")
            self.assertTrue(res["label"])
            self.assertNotEqual(res["label"].lower(), "ok")
            self.assertTrue(res["next_step"])
            seen.add(res["cause"])
        self.assertEqual(seen, set(CAUSES))

    def test_classify_unknown_kept(self):
        res = classify({"outcome": "success", "reason": "ok"})
        self.assertEqual(res["cause"], "unknown")
        self.assertEqual(res["label"], "unclassified: success/ok")
        self.assertEqual(classify({})["label"], "unclassified: unspecified")

    def test_group_dedupe_ordering_and_ages(self):
        now = 1_000_000.0
        items = [
            {"job": "j1", "ts_epoch": now - 1000, "row": {"reason": "rate_limit"}, "review_path": "r1"},
            {"job": "j1", "ts_epoch": now - 300, "row": {"reason": "rate_limit"}, "review_path": "r1"},
            {"job": "j2", "ts_epoch": now - 500, "row": {"outcome": "merge_conflict"}, "review_path": "r2"},
            {"job": "j3", "ts_epoch": now - 2000, "row": {"outcome": "merge_conflict"}, "review_path": "r3"},
            {"job": "j2", "ts_epoch": now - 120, "row": {"outcome": "weird", "reason": "x"}, "review_path": None},
        ]
        groups = group(items, now)
        self.assertEqual([g["cause"] for g in groups], ["merge_conflict", "rate_limit", "unknown"])
        self.assertEqual(groups[0]["count"], 2)
        self.assertEqual(groups[0]["jobs"], ["j2", "j3"])  # newest first
        self.assertEqual(groups[0]["newest_age_text"], "8m ago")
        self.assertEqual(groups[0]["oldest_age_text"], "33m ago")
        self.assertEqual(groups[0]["review_paths"], ["r2", "r3"])
        self.assertEqual(groups[1]["count"], 1)  # j1 deduped
        self.assertEqual(groups[1]["newest_age_text"], "5m ago")
        self.assertEqual(groups[2]["jobs"], ["j2"])  # different cause kept

    def test_group_empty_and_missing_ts(self):
        self.assertEqual(group([], 1000.0), [])
        groups = group([{"job": "j1", "ts_epoch": None, "row": {"reason": "timeout"}}], 1000.0)
        self.assertEqual(groups[0]["oldest_age_text"], "unknown")
        self.assertEqual(groups[0]["newest_age_text"], "unknown")


if __name__ == "__main__":
    unittest.main()
