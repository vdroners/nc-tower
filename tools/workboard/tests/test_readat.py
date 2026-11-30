#!/usr/bin/env python3
"""
Unit tests for tools/workboard/readat.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_readat.py
"""

import sys
import os
import unittest
import time

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from readat import AMBER_AFTER_S, stamp, age_text, level, stamp_all


class TestStamp(unittest.TestCase):
    def test_int_read_at(self):
        now = int(time.time())
        ts = stamp("test", now, "ccusage")
        self.assertEqual(ts["value"], "test")
        self.assertEqual(ts["read_at"], now)
        self.assertEqual(ts["source"], "ccusage")

    def test_float_read_at(self):
        now = float(time.time())
        ts = stamp("test", now, "ccusage")
        self.assertEqual(ts["value"], "test")
        self.assertEqual(ts["read_at"], int(now))
        self.assertEqual(ts["source"], "ccusage")

    def test_none_read_at(self):
        ts = stamp("test", None, "ccusage")
        self.assertEqual(ts["value"], "test")
        self.assertIsNone(ts["read_at"])
        self.assertEqual(ts["source"], "ccusage")

    def test_str_read_at_rejected(self):
        ts = stamp("test", "2024-01-01", "ccusage")
        self.assertEqual(ts["value"], "test")
        self.assertIsNone(ts["read_at"])
        self.assertEqual(ts["source"], "ccusage")

    def test_bool_read_at_rejected(self):
        ts = stamp("test", True, "ccusage")
        self.assertEqual(ts["value"], "test")
        self.assertIsNone(ts["read_at"])
        self.assertEqual(ts["source"], "ccusage")

    def test_source_stripped(self):
        ts = stamp("test", int(time.time()), "  ccusage  ")
        self.assertEqual(ts["source"], "ccusage")

    def test_source_trimmed(self):
        ts = stamp("test", int(time.time()), "ccusage" * 10)
        # "ccusage" * 10 = 50 chars, truncated to 40 chars = 6 full repetitions + 2 chars of 7th
        self.assertEqual(ts["source"], "ccusageccusageccusageccusageccusageccusa")

    def test_source_empty(self):
        ts = stamp("test", int(time.time()), "")
        self.assertEqual(ts["source"], "unknown")

    def test_source_none(self):
        ts = stamp("test", int(time.time()), None)
        self.assertEqual(ts["source"], "unknown")

    def test_source_non_str(self):
        ts = stamp("test", int(time.time()), 123)
        self.assertEqual(ts["source"], "unknown")


class TestAgeText(unittest.TestCase):
    def test_none_read_at(self):
        self.assertEqual(age_text(None, int(time.time())), "read time unknown")

    def test_future_read_at(self):
        now = int(time.time())
        future = now + 120
        self.assertEqual(age_text(future, now), "read time unknown")

    def test_small_future_skew(self):
        now = int(time.time())
        future = now + 30
        self.assertEqual(age_text(future, now), "read just now")

    def test_just_now(self):
        now = int(time.time())
        self.assertEqual(age_text(now, now), "read just now")

    def test_59_seconds(self):
        now = int(time.time())
        ts = now - 59
        self.assertEqual(age_text(ts, now), "read just now")

    def test_60_seconds(self):
        now = int(time.time())
        ts = now - 60
        self.assertEqual(age_text(ts, now), "read 1 min ago")

    def test_3599_seconds(self):
        now = int(time.time())
        ts = now - 3599
        self.assertEqual(age_text(ts, now), "read 59 min ago")

    def test_3600_seconds(self):
        now = int(time.time())
        ts = now - 3600
        self.assertEqual(age_text(ts, now), "read 1 h ago")

    def test_3660_seconds(self):
        now = int(time.time())
        ts = now - 3660
        self.assertEqual(age_text(ts, now), "read 1 h 1 min ago")

    def test_7200_seconds(self):
        now = int(time.time())
        ts = now - 7200
        self.assertEqual(age_text(ts, now), "read 2 h ago")

    def test_7260_seconds(self):
        now = int(time.time())
        ts = now - 7260
        self.assertEqual(age_text(ts, now), "read 2 h 1 min ago")


class TestLevel(unittest.TestCase):
    def test_none_read_at(self):
        self.assertEqual(level(None, int(time.time())), "unknown")

    def test_ok_within_amber(self):
        now = int(time.time())
        ts = now - 1000
        self.assertEqual(level(ts, now), "ok")

    def test_exactly_amber_after(self):
        now = int(time.time())
        ts = now - AMBER_AFTER_S
        self.assertEqual(level(ts, now), "ok")

    def test_exactly_amber_after_plus_one(self):
        now = int(time.time())
        ts = now - AMBER_AFTER_S - 1
        self.assertEqual(level(ts, now), "amber")

    def test_just_amber(self):
        now = int(time.time())
        ts = now - AMBER_AFTER_S - 1
        self.assertEqual(level(ts, now), "amber")

    def test_deep_amber(self):
        now = int(time.time())
        ts = now - AMBER_AFTER_S - 10000
        self.assertEqual(level(ts, now), "amber")

    def test_just_ok(self):
        now = int(time.time())
        ts = now - AMBER_AFTER_S + 1
        self.assertEqual(level(ts, now), "ok")


class TestStampAll(unittest.TestCase):
    def test_dict(self):
        now = int(time.time())
        fields = {"usage": "1.2", "cost": "0.5", "items": 3}
        stamped = stamp_all(fields, now, "ccusage")
        self.assertEqual(stamped["usage"]["value"], "1.2")
        self.assertEqual(stamped["usage"]["read_at"], now)
        self.assertEqual(stamped["usage"]["source"], "ccusage")
        self.assertEqual(stamped["cost"]["value"], "0.5")
        self.assertEqual(stamped["items"]["value"], 3)
        self.assertEqual(stamped["items"]["read_at"], now)
        self.assertEqual(stamped["items"]["source"], "ccusage")

    def test_non_dict(self):
        now = int(time.time())
        result = stamp_all("not a dict", now, "ccusage")
        self.assertEqual(result, {})

    def test_empty_dict(self):
        now = int(time.time())
        result = stamp_all({}, now, "ccusage")
        self.assertEqual(result, {})


if __name__ == "__main__":
    unittest.main()
