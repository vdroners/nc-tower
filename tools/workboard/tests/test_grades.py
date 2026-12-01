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

    def test_unknown_success_is_u_and_zero_built_is_f(self):
        self.assertEqual(grade_lane({
            "attempts_reached": 5, "built": 4, "success": None,
        }), "U")
        self.assertEqual(grade_lane({
            "attempts_reached": 5, "built": 0, "success": None,
        }), "F")
        self.assertEqual(grade_lane({
            "attempts_reached": 5, "built": 4, "success": float("nan"),
        }), "U")

    def test_real_build_outcomes(self):
        # built counts. tests_failed and failed/no_commits reached the model
        # and do not count as built. context_overflow reached and missed.
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "tests_failed", "tests_failed"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "failed", "no_commits"),
            _row("2026-12-01 10:03:00", "free-a", "build", "context_overflow", "context_overflow"),
            _row("2026-12-01 10:04:00", "free-a", "build", "context_overflow", "context_overflow"),
            _row("2026-12-01 10:05:00", "free-a", "build", "context_overflow", "context_overflow"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 1)
        self.assertEqual(by_id["nemovl"]["success_text"], "1/3 built (33%)")
        self.assertEqual(by_id["nemovl"]["grade"], "C")
        self.assertEqual(by_id["nemovl"]["last_error"], "no_commits")
        self.assertEqual(by_id["free-a"]["attempts"], 3)
        self.assertEqual(by_id["free-a"]["built"], 0)
        self.assertEqual(by_id["free-a"]["grade"], "F")
        self.assertEqual(by_id["free-a"]["last_error"], "context_overflow")

    def test_waits_and_blocks_stay_out_of_the_rate(self):
        rows = [
            _row("2026-12-01 09:00:00", "nemovl", "build", "provider_wait", "rate_limit"),
            _row("2026-12-01 09:10:00", "nemovl", "build", "provider_wait", "rate_limit"),
            _row("2026-12-01 10:00:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "built"),
            _row("2026-12-01 11:00:00", "free-a", "build", "blocked_input", "by_guard"),
            _row("2026-12-01 11:05:00", "free-a", "build", "harness_refused", "clawjob_no_record"),
            _row("2026-12-01 11:10:00", "flint", "build", "blocked_input", "clawjob_refused_model"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 3)
        self.assertEqual(by_id["nemovl"]["grade"], "A-")
        self.assertEqual(by_id["nemovl"]["last_error"], "rate_limit")
        self.assertEqual(by_id["free-a"]["attempts"], 0)
        self.assertEqual(by_id["free-a"]["grade"], "U")
        self.assertEqual(by_id["free-a"]["success_text"], "no attempts reached")
        self.assertEqual(by_id["free-a"]["last_error"], "clawjob_no_record")
        self.assertTrue(by_id["flint"]["disabled"])
        self.assertEqual(by_id["flint"]["attempts"], 0)
        self.assertEqual(by_id["flint"]["grade"], "U")
        self.assertEqual(by_id["flint"]["last_error"], "clawjob_refused_model")

    def test_pass_with_notes_counts_and_merge_does_not(self):
        rows = [
            _row("2026-12-01 10:00:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:01:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:02:00", "nemovl", "build", "built"),
            _row("2026-12-01 10:03:00", "nemovl", "gate", "PASS WITH NOTES",
                 gate_verdict="PASS WITH NOTES"),
            _row("2026-12-01 10:04:00", "nemovl", "gate", "PASS", gate_verdict="PASS"),
            _row("2026-12-01 10:05:00", "nemovl", "gate", "FIX NEEDED",
                 gate_verdict="FIX NEEDED"),
            _row("2026-12-01 10:06:00", "nemovl", "gate", "NO_VERDICT",
                 gate_verdict="NO_VERDICT"),
            _row("2026-12-01 10:07:00", "nemovl", "gate", "GATE_FAILED",
                 "aborted_denied_execs", gate_verdict="GATE_FAILED"),
            _row("2026-12-01 10:08:00", "nemovl", "merge", "hold_ready",
                 gate_verdict="PASS WITH NOTES"),
            _row("2026-12-01 10:09:00", "nemovl", "paid", "built"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 3)
        self.assertEqual(by_id["nemovl"]["built"], 3)
        # PASS and PASS WITH NOTES pass. FIX NEEDED does not.
        # GATE_FAILED, NO_VERDICT, and the copied merge verdict do not count.
        self.assertEqual(by_id["nemovl"]["verdict_text"], "2/3 pass")
        self.assertEqual(by_id["nemovl"]["grade"], "A-")
        self.assertEqual(by_id["nemovl"]["last_error"], "aborted_denied_execs")

    def test_window_boundary_and_future(self):
        inside = datetime.fromtimestamp(NOW - 86400, PT).strftime("%Y-%m-%d %H:%M:%S")
        outside = datetime.fromtimestamp(NOW - 86400 - 1, PT).strftime("%Y-%m-%d %H:%M:%S")
        future = datetime.fromtimestamp(NOW + 60, PT).strftime("%Y-%m-%d %H:%M:%S")
        rows = [
            _row(inside, "nemovl", "build", "built"),
            _row(outside, "nemovl", "build", "built"),
            _row(future, "nemovl", "build", "built"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 1)
        self.assertEqual(by_id["nemovl"]["built"], 1)

    def test_only_old_rows_say_outside_the_window(self):
        rows = [_row("2026-11-29 10:00:00", "nemovl", "build", "built")]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 0)
        self.assertEqual(by_id["nemovl"]["grade"], "U")
        self.assertEqual(by_id["nemovl"]["success_text"], "no attempts in window")

    def test_epoch_and_utc_timestamps(self):
        epoch = datetime(2026, 12, 1, 10, 0, 0, tzinfo=PT).timestamp()
        rows = [
            _row(epoch, "nemovl", "build", "built"),
            _row("2026-12-01T18:00:00Z", "free-a", "build", "built"),
            _row(str(int(epoch)), "flint", "build", "failed", "boom"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 1)
        # 18:00 UTC is 10:00 PT on this date, inside the window.
        self.assertEqual(by_id["free-a"]["attempts"], 1)
        self.assertEqual(by_id["flint"]["attempts"], 1)
        self.assertEqual(by_id["flint"]["last_error"], "boom")

    def test_bad_timestamp_is_unknown(self):
        rows = [
            _row("not-a-time", "nemovl", "build", "built"),
            _row("", "nemovl", "build", "built"),
        ]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 0)
        self.assertEqual(by_id["nemovl"]["grade"], "U")
        self.assertEqual(by_id["nemovl"]["success_text"], "unknown (bad timestamp)")
        self.assertNotEqual(by_id["nemovl"]["success_text"], "0/0 built (0%)")

    def test_bad_clock_is_unknown(self):
        rows = [_row("2026-12-01 10:00:00", "nemovl", "build", "built")]
        out = build_grades(rows, LANES, {}, None)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["grade"], "U")
        self.assertEqual(by_id["nemovl"]["attempts"], 0)
        self.assertEqual(by_id["nemovl"]["success_text"], "unknown (bad clock)")

    def test_flint_disabled_note(self):
        lanes = [{
            "lane": "flint",
            "model": "openrouter/recursive/flint-v1.0:free",
            "provider": "openrouter",
            "enabled": False,
            "disabled_note": "FLINT_BLOCKED in clawjob on purpose (loops on denied execs); stays off",
        }]
        out = build_grades([], lanes, None, NOW)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["disabled"])
        self.assertFalse(out[0]["probation"])
        self.assertIn("FLINT_BLOCKED", out[0]["disabled_reason"])
        self.assertNotIn("secret", out[0]["disabled_reason"].lower())

    def test_full_probation_state_has_no_badge(self):
        prob = {"nemovl": {"state": "full", "probes_today": 0, "clean_streak": 5}}
        out = build_grades([], LANES, prob, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertFalse(by_id["nemovl"]["probation"])

    def test_secret_reason_is_withheld(self):
        rows = [_row(
            "2026-12-01 10:00:00", "nemovl", "build", "failed",
            "sk-antSDK03-skia908skia908leak secret here",
        )]
        out = build_grades(rows, LANES, {}, NOW)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["last_error"], "reason withheld")
        self.assertNotIn("sk-", by_id["nemovl"]["last_error"])

    def test_summer_pt_timestamp_is_pdt(self):
        # 2026-07-01 is PDT (UTC-7). 11:00 PT is one hour before noon PT.
        summer = datetime(2026, 7, 1, 12, 0, 0, tzinfo=PT).timestamp()
        rows = [_row("2026-07-01 11:00:00", "nemovl", "build", "built")]
        out = build_grades(rows, LANES, {}, summer)
        by_id = {r["id"]: r for r in out}
        self.assertEqual(by_id["nemovl"]["attempts"], 1)


if __name__ == "__main__":
    unittest.main()
