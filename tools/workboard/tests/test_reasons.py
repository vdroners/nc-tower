#!/usr/bin/env python3
"""
Unit tests for tools/workboard/reasons.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_reasons.py
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reasons import CAUSES, classify, group

NOW = 1_800_000_000


class TestClassify(unittest.TestCase):
    def test_realistic_rows(self):
        cases = [
            ({"outcome": "failed", "reason": "empty_reply"}, "empty_reply"),
            ({"outcome": "context_overflow", "reason": "context_overflow"}, "request_too_large"),
            ({"outcome": "failed", "reason": "context_overflow"}, "request_too_large"),
            ({"outcome": "failed", "reason": "too_large", "note": "HTTP 413 while uploading"}, "request_too_large"),
            ({"outcome": "GATE_FAILED", "reason": "aborted_denied_execs"}, "denied_exec"),
            ({"outcome": "provider_wait", "reason": "rate_limit"}, "rate_limit"),
            ({"outcome": "failed", "reason": "throttled"}, "rate_limit"),
            ({"outcome": "failed", "reason": "provider_wait"}, "rate_limit"),
            ({"outcome": "failed", "note": "HTTP 429 too many requests"}, "rate_limit"),
            ({"outcome": "failed", "reason": "denied_execs"}, "denied_exec"),
            ({"outcome": "graded", "status": "denied_exec"}, "denied_exec"),
            ({"outcome": "failed", "note": "context_overflow while grading"}, "request_too_large"),
            ({"outcome": "failed", "reason": "merge_test_failed"}, "merge_test_failed"),
            ({"outcome": "failed", "reason": "merge_conflict"}, "merge_conflict"),
            ({"outcome": "failed", "reason": "tests_failed"}, "tests_failed"),
            ({"outcome": "graded", "gate_verdict": "GATE_FAILED"}, "gate_failed"),
            ({"outcome": "graded", "status": "FIX NEEDED"}, "gate_fix_needed"),
            ({"outcome": "built", "reason": "incomplete_unverified"}, "incomplete_unverified"),
            ({"outcome": "failed", "reason": "timeout"}, "timeout"),
            ({"outcome": "waiting", "reason": "blocked_input"}, "blocked_input"),
            ({"outcome": "failed", "reason": "no_commits"}, "no_commits"),
            ({"outcome": "failed", "reason": "provider_error"}, "provider_error"),
        ]
        for row, cause in cases:
            self.assertEqual(classify(row)["cause"], cause, row)

    def test_too_large_is_request_too_large(self):
        row = {"outcome": "failed", "reason": "too_large"}
        self.assertEqual(classify(row)["cause"], "request_too_large")

    def test_unknown_kept_and_shape(self):
        res = classify({"outcome": "exploded", "reason": "warp_core_leak"})
        self.assertEqual(res["cause"], "unknown")
        self.assertEqual(res["label"], "unclassified: exploded/warp_core_leak")
        self.assertIn(res["cause"], CAUSES)
        self.assertEqual(set(res), {"cause", "label", "next_step"})
        self.assertTrue(res["next_step"])
        empty = classify({})
        self.assertEqual(empty["cause"], "unknown")
        self.assertEqual(empty["label"], "unclassified: -/-")
        self.assertTrue(empty["next_step"])


class TestGroup(unittest.TestCase):
    def test_dedupe_ordering_ages(self):
        items = [
            {"job": "j1", "ts_epoch": NOW - 30, "row": {"outcome": "failed", "reason": "tests_failed"}, "review_path": None},
            {"job": "j1", "ts_epoch": NOW - 60, "row": {"outcome": "failed", "reason": "tests_failed"}, "review_path": "docs/r1.md"},
            {"job": "j2", "ts_epoch": NOW - 7260, "row": {"outcome": "failed", "reason": "tests_failed"}, "review_path": None},
            {"job": "j3", "ts_epoch": NOW - 120, "row": {"outcome": "GATE_FAILED", "reason": "aborted_denied_execs"}, "review_path": "docs/r2.md"},
            {"job": "j4", "ts_epoch": NOW - 108000, "row": {}, "review_path": None},
        ]
        got = group(items, NOW)
        self.assertEqual([g["cause"] for g in got], ["tests_failed", "denied_exec", "unknown"])
        tf = got[0]
        self.assertEqual(tf["count"], 2)
        self.assertEqual(tf["jobs"], ["j1", "j2"])
        self.assertEqual(tf["oldest_age_text"], "2 h 1 min ago")
        self.assertEqual(tf["newest_age_text"], "just now")
        self.assertEqual(tf["review_paths"], ["docs/r1.md"])
        self.assertEqual(got[2]["label"], "unclassified: -/-")
        self.assertTrue(all(g["next_step"] for g in got))

    def test_missing_and_future_ts(self):
        items = [
            {"job": "jA", "ts_epoch": None, "row": {"reason": "timeout"}, "review_path": None},
            {"job": "jB", "ts_epoch": NOW + 999, "row": {"reason": "timeout"}, "review_path": None},
        ]
        got = group(items, NOW)
        self.assertEqual(got[0]["cause"], "timeout")
        self.assertEqual(got[0]["count"], 2)
        self.assertEqual(got[0]["oldest_age_text"], "age unknown")
        self.assertEqual(got[0]["newest_age_text"], "age unknown")

    def test_empty(self):
        self.assertEqual(group([], NOW), [])


if __name__ == "__main__":
    unittest.main()