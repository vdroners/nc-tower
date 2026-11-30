#!/usr/bin/env python3
"""
Unit tests for tools/workboard/percent.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_percent.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from percent import HASH_RE, verified_percent, phase_percent, percent_for


def _row(text, done=True):
    return {"done": done, "text": text}


class TestVerifiedPercent(unittest.TestCase):
    def test_done_with_verified_hash(self):
        rows = [_row("- [x] ship it abc1234")]
        res = verified_percent(rows, lambda h: True)
        self.assertEqual(res["percent"], 100)
        self.assertEqual(res["kind"], "verified")
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["verified"], 1)
        self.assertEqual(res["claimed_unverified"], 0)

    def test_done_without_hash_is_claimed(self):
        rows = [_row("- [x] ship it")]
        res = verified_percent(rows, lambda h: True)
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["verified"], 0)
        self.assertEqual(res["claimed_unverified"], 1)

    def test_done_with_unknown_hash_is_claimed(self):
        rows = [_row("- [x] ship it deadbee")]
        res = verified_percent(rows, lambda h: False)
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["verified"], 0)
        self.assertEqual(res["claimed_unverified"], 1)

    def test_not_done_row_never_checked(self):
        calls = []

        def cb(h):
            calls.append(h)
            return True

        rows = [_row("- [ ] pending abc1234", done=False)]
        res = verified_percent(rows, cb)
        self.assertEqual(calls, [])
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["claimed_unverified"], 0)
        self.assertEqual(res["total"], 1)

    def test_callback_raising_counts_as_unverified(self):
        def cb(h):
            raise RuntimeError("boom")

        rows = [_row("- [x] ship abc1234")]
        res = verified_percent(rows, cb)
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["claimed_unverified"], 1)

    def test_glued_hex_is_not_a_hash(self):
        self.assertIsNone(HASH_RE.search("abc1234x"))
        rows = [_row("- [x] ship abc1234x")]
        res = verified_percent(rows, lambda h: True)
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["claimed_unverified"], 1)

    def test_two_hashes_one_good(self):
        rows = [_row("- [x] ship deadbee abc1234")]
        res = verified_percent(rows, lambda h: h == "abc1234")
        self.assertEqual(res["percent"], 100)
        self.assertEqual(res["verified"], 1)

    def test_floor_rounding(self):
        rows = [
            _row("- [x] a abc1234"),
            _row("- [x] b abc1234"),
            _row("- [x] c abc1234"),
        ]
        res = verified_percent(rows, lambda h: False)
        # 0 verified of 3
        self.assertEqual(res["percent"], 0)
        rows2 = [
            _row("- [x] a abc1234"),
            _row("- [ ] b abc1234", done=False),
            _row("- [ ] c abc1234", done=False),
        ]
        res2 = verified_percent(rows2, lambda h: True)
        self.assertEqual(res2["percent"], 33)
        self.assertEqual(res2["verified"], 1)
        self.assertEqual(res2["total"], 3)

    def test_empty_rows(self):
        res = verified_percent([], lambda h: True)
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["total"], 0)
        self.assertEqual(res["kind"], "verified")


class TestPhasePercent(unittest.TestCase):
    def test_phase_values(self):
        expected = {
            "queued": 0,
            "verifying": 75,
            "gate": 80,
            "fix_needed": 70,
            "merge_test": 90,
            "merged": 95,
            "deployed": 100,
        }
        for stage, pct in expected.items():
            res = phase_percent(stage)
            self.assertEqual(res["percent"], pct, stage)
            self.assertEqual(res["kind"], "estimate")
            self.assertEqual(res["label"], "~%d%% est." % pct)

    def test_building_turns(self):
        res = phase_percent("building", turns=30, max_turns=60)
        self.assertEqual(res["percent"], 40)
        res = phase_percent("building", turns=60, max_turns=60)
        self.assertEqual(res["percent"], 70)

    def test_building_cap(self):
        res = phase_percent("building", turns=200, max_turns=60)
        self.assertEqual(res["percent"], 70)

    def test_building_missing_max_turns(self):
        self.assertEqual(phase_percent("building")["percent"], 10)
        self.assertEqual(phase_percent("building", turns=5, max_turns=0)["percent"], 10)

    def test_unknown_stage(self):
        res = phase_percent("bogus")
        self.assertEqual(res["percent"], 0)
        self.assertEqual(res["label"], "~0% est.")


class TestPercentFor(unittest.TestCase):
    def test_rows_present_uses_verified(self):
        res = percent_for("building", rows=[_row("- [x] a abc1234")], is_ancestor=lambda h: True)
        self.assertEqual(res["kind"], "verified")
        self.assertEqual(res["percent"], 100)

    def test_no_rows_uses_phase(self):
        res = percent_for("gate", rows=[], is_ancestor=lambda h: True)
        self.assertEqual(res["kind"], "estimate")
        self.assertEqual(res["percent"], 80)


if __name__ == "__main__":
    unittest.main()