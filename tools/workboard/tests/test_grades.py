#!/usr/bin/env python3
"""
Unit tests for tools/workboard/grades.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_grades.py
"""

import os
import sys
import unittest
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - zoneinfo ships with the runtime we use
    ZoneInfo = None

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import grades
from grades import build_grades, grade_lane

PT = ZoneInfo("America/Los_Angeles") if ZoneInfo else timezone.utc
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=PT).timestamp()

LANES = [
    {"lane": "nemovl", "model": "nemotron-vl", "provider": "nvidia-trial", "enabled": True},
    {"lane": "flint", "model": "flint-v1", "provider": "openrouter", "enabled": False, "disabled_reason": "quota"},
    {"lane": "free-a", "model": "free-model-a", "provider": "free", "enabled": True},
]


def _row(ts, lane, step="build", outcome="ok", reason="", gate_verdict=""):
    return {"ts": ts, "job": "j", "step": step, "lane": lane, "outcome": outcome,
            "reason": reason, "gate_verdict": gate_verdict}


class TestGradeLane(unittest.TestCase):
    def test_insufficient_attempts_is_U(self):
        self.assertEqual(grade_lane({"attempts_reached": 2, "built": 2, "success": 1.0}), "U")
        self.assertEqual(grade_lane({"attempts_reached": 0}), "U")

    def test_a_threshold(self):
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 7, "success": 0.7}), "A")
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 6, "success": 0.69}), "B")

    def test_b_threshold(self):
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 5, "success": 0.5}), "B")
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 4, "success": 0.44}), "C")

    def test_c_threshold(self):
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 3, "success": 0.3}), "C")
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 2, "success": 0.24}), "D")

    def test_d_threshold(self):
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 1, "success": 0.1}), "D")
        self.assertEqual(grade_lane({"attempts_reached": 10, "built": 0, "success": 0.09}), "F")

    def test_zero_built_is_hard_f(self):
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 0, "success": 0.5}), "F")

    def test_plus_modifier(self):
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 5}), "A+")

    def test_minus_modifier_problems(self):
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 5,
                                     "empty_reply": True}), "A-")
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 5,
                                     "rate_limit": True}), "A-")
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 5,
                                     "denied_exec": True}), "A-")
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 5,
                                     "probe_only": True}), "A-")

    def test_unreliable_verdicts_block_plus(self):
        # Unreliable verdicts block "+" but do not add "-" on their own.
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": False, "verdict_n": 5}), "A")
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 4, "success": 0.8,
                                     "verdict_pass": True, "verdict_n": 3}), "A")

    def test_f_never_gets_modifier(self):
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 0, "success": 0.0,
                                     "empty_reply": True}), "F")
        self.assertEqual(grade_lane({"attempts_reached": 5, "built": 0, "success": 0.0,
                                     "rate_limit": True}), "F")


class TestBuildGrades(unittest.TestCase):
    def test_basic_lane_grades(self):
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "failed", "boom"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "B")
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 2)
        self.assertEqual(by_id["nemovl"]["success_text"], "2/3 built (67%)")
        self.assertEqual(by_id["nemovl"]["last_error"], "boom")
        self.assertEqual(by_id["nemovl"]["verdict_text"], "\u2014")

    def test_basic_lane_grades_with_verdict_is_b_plus(self):
        # 2/3 built plus reliable verdicts (verdict_n >= attempts) -> B+.
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "failed", "boom"),
            _row("2026-12-01 10:03:00", "nemovl", "gate", "pass", gate_verdict="pass"),
            _row("2026-12-01 10:04:00", "nemovl", "gate", "pass", gate_verdict="pass"),
            _row("2026-12-01 10:05:00", "nemovl", "gate", "pass", gate_verdict="pass"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "B+")
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 2)
        self.assertEqual(by_id["nemovl"]["verdict_text"], "3/3 pass")

    def test_step_aggregation_build_vs_gate(self):
        # Three failed builds plus one PASS gate -> F, 0/3 built, no verdict
        # claimed from gate rows; gate PASS never counts as a build.
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "failed", "boom one"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "failed", "boom two"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "failed", "boom three"),
            _row("2026-12-01 10:03:00", "nemovl", "gate", "PASS", gate_verdict="pass"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "F")
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 0)
        self.assertEqual(by_id["nemovl"]["success_text"], "0/3 built (0%)")
        self.assertEqual(by_id["nemovl"]["verdict_text"], "1/1 pass")
        self.assertEqual(by_id["nemovl"]["last_error"], "boom three")

    def test_gate_verdict_column_only(self):
        # gate_verdict column without step=gate still contributes verdicts only.
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "ok",
                 gate_verdict=""),  # empty gate_verdict: no verdict data
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 3)
        self.assertEqual(by_id["nemovl"]["verdict_text"], "\u2014")

    def test_disabled_flint_stays_disabled(self):
        out = build_grades([], LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertTrue(by_id["flint"]["disabled"])
        self.assertEqual(by_id["flint"]["grade"], "U")
        self.assertEqual(by_id["flint"]["last_error"], "")
        self.assertEqual(by_id["flint"]["disabled_reason"], "quota")

    def test_missing_probation_shows_no_badge(self):
        out = build_grades([], LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertFalse(by_id["nemovl"]["probation"])
        self.assertFalse(by_id["free-a"]["probation"])

    def test_probation_badge(self):
        prob = {"nemovl": {"state": "probation", "probes_today": 2, "clean_streak": 0}}
        out = build_grades([], LANES, prob, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertTrue(by_id["nemovl"]["probation"])
        self.assertFalse(by_id["free-a"]["probation"])

    def test_empty_rows(self):
        out = build_grades([], LANES, {}, NOW)
        self.assertEqual(len(out), 3)
        for r in out:
            self.assertEqual(r["attempts"], 0)
            self.assertEqual(r["built"], 0)
            self.assertEqual(r["success_text"], "no attempts")
            self.assertEqual(r["verdict_text"], "\u2014")

    def test_window_cutoff(self):
        rows = [
            _row("2026-12-01 11:00:00", "nemovl", "build", "ok"),     # in window
            _row("2026-11-30 11:00:00", "nemovl", "build", "ok"),     # ~1 day before -> out of 24h window
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 1)

    def test_pt_timestamps(self):
        # 2026-12-01 10:00:00 PT == 2026-12-01 18:00:00 UTC. NOW is 12:00 PT,
        # so this is 2h ago, inside window.
        rows = [_row("2026-12-01 10:00:00", "nemovl", "build", "ok")]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 1)

    def test_last_error_most_recent_non_ok(self):
        rows = [
            _row("2026-12-01 09:00:00", "nemovl", "build", "failed", "old err"),
            _row("2026-12-01 11:00:00", "nemovl", "build", "failed", "new err"),
            _row("2026-12-01 11:30:00", "nemovl", "build", "ok"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["last_error"], "new err")

    def test_last_error_is_scrubbed(self):
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "failed",
                 "sk-antSDK03-skia908skia908leak secret here"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertNotIn("sk-ant", by_id["nemovl"]["last_error"])
        self.assertNotIn("secret", by_id["nemovl"]["last_error"].lower())

    def test_problem_modifiers_derive_from_rows(self):
        # rate_limit failure followed by two successful builds -> B- (problem).
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "failed", "rate limit exceeded"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "ok"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "B-")
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 2)

    def test_problem_modifier_denied_exec(self):
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "ok"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "failed", "denied_exec: sandbox"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "B-")

    def test_verdict_text(self):
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "gate", "pass", gate_verdict="pass"),
            _row("2026-12-01 10:01:00", "nemovl", "gate", "fail", gate_verdict="fail"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["verdict_text"], "1/2 pass")
        # Gate-only rows add no build attempts.
        self.assertEqual(by_id["nemovl"]["attempts"], 0)
        self.assertEqual(by_id["nemovl"]["grade"], "U")

    def test_disabled_lane_retains_state(self):
        rows = [
            _row("2026-12-01 10:00:00", "flint", "build", "ok"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertTrue(by_id["flint"]["disabled"])
        self.assertEqual(by_id["flint"]["disabled_reason"], "quota")


if __name__ == "__main__":
    unittest.main()
