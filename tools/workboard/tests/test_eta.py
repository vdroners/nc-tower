#!/usr/bin/env python3
"""
Unit tests for tools/workboard/eta.py (plan 4.3)
Run from repo root: python3 -m unittest tools/workboard/tests/test_eta.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from eta import build_eta, stage_median, eta_text

MINUTE = 60
INF = float("inf")
NAN = float("nan")


class TestBuildEtaTooFewRows(unittest.TestCase):
    def test_empty_list(self):
        self.assertIsNone(build_eta([], 5))

    def test_single_row(self):
        self.assertIsNone(build_eta([1700000000], 5))

    def test_two_rows_but_no_remaining(self):
        self.assertEqual(build_eta([1700000000, 1700006000], 0), (0, 0))

    def test_negative_remaining(self):
        self.assertEqual(build_eta([1700000000, 1700006000], -3), (0, 0))


class TestBuildEtaMedian(unittest.TestCase):
    def test_odd_count_gaps(self):
        # Gaps: 10, 10, 30 min -> median 10 min.
        times = [
            1700000000,
            1700000000 + 10 * MINUTE,
            1700000000 + 20 * MINUTE,
            1700000000 + 50 * MINUTE,
        ]
        # 3 remaining rows * 10 * 0.8 .. 3 * 10 * 1.3 -> 24 .. 39
        self.assertEqual(build_eta(times, 3), (24, 39))

    def test_even_count_gaps(self):
        # Gaps: 10, 30 min -> median 20 min.
        times = [1700000000, 1700000000 + 10 * MINUTE, 1700000000 + 40 * MINUTE]
        # 2 remaining rows * 20 -> 32 .. 52
        self.assertEqual(build_eta(times, 2), (32, 52))

    def test_unordered_times(self):
        # Sorted gaps 10, 30 min -> median 20; 3 rows -> 48 .. 78
        times = [
            1700000000 + 40 * MINUTE,
            1700000000,
            1700000000 + 10 * MINUTE,
        ]
        self.assertEqual(build_eta(times, 3), (48, 78))

    def test_duplicate_times_zero_median(self):
        # All gaps 0 -> low/high clamp to 1 min.
        times = [1700000000, 1700000000]
        self.assertEqual(build_eta(times, 4), (1, 1))

    def test_low_high_can_be_equal(self):
        # median 3 min, 1 remaining row: 2.4 -> 2, 3.9 -> 4 (not equal);
        # median 1 min: 0.8 -> 1, 1.3 -> 1.
        times = [1700000000, 1700000000 + MINUTE]
        self.assertEqual(build_eta(times, 1), (1, 1))

    def test_floor_of_one_minute(self):
        # median 1 min, 1 row: 0.8 -> 1, 1.3 -> 1
        self.assertEqual(build_eta([1000, 1000 + MINUTE], 1), (1, 1))

    def test_nonfinite_times_ignored(self):
        # inf/nan times are dropped by the epoch validator; a single usable
        # time left over is not evidence.
        self.assertIsNone(build_eta([1000, INF], 3))
        self.assertIsNone(build_eta([1000, NAN], 3))
        self.assertIsNone(build_eta([INF, NAN], 3))

    def test_nonfinite_attempt_start_ignored(self):
        times = [1700000000, 1700000000 + MINUTE]
        self.assertEqual(build_eta(times, 1, INF), build_eta(times, 1))
        self.assertEqual(build_eta(times, 1, None), build_eta(times, 1))

    def test_remaining_rows_not_a_number(self):
        times = [1000, 1000 + MINUTE]
        self.assertIsNone(build_eta(times, "lots"))


class TestBuildEtaAttemptStart(unittest.TestCase):
    def test_gap_from_attempt_start(self):
        started = 1700000000
        times = [started + 30 * MINUTE, started + 40 * MINUTE]
        # gaps: 30 (from attempt start), 10 -> median 20
        # 1 remaining row * 20 -> 16 .. 26
        self.assertEqual(build_eta(times, 1, started), (16, 26))

    def test_attempt_start_later_than_first_commit_is_ignored(self):
        times = [1700000000, 1700000000 + 60 * MINUTE]
        # attempt start after first commit -> only gap is 60 min
        self.assertEqual(build_eta(times, 1, 1700000000 + 90 * MINUTE), (48, 78))

    def test_no_attempt_start_uses_only_gaps(self):
        times = [1700000000, 1700000000 + 60 * MINUTE]
        self.assertEqual(build_eta(times, 1), (48, 78))


class TestStageMedian(unittest.TestCase):
    def now_rows(self, builder="openclaw", stage="gate"):
        # 5, 15 minute gates ending 1 day ago.
        return [
            {
                "builder": builder,
                "stage": stage,
                "started_at": 1700000000,
                "ended_at": 1700000000 + 5 * MINUTE,
            },
            {
                "builder": builder,
                "stage": stage,
                "started_at": 1700000000,
                "ended_at": 1700000000 + 15 * MINUTE,
            },
        ]

    def test_median_minutes(self):
        now = 1700000000 + 86400
        # median of (5, 15) -> 10
        self.assertEqual(stage_median(self.now_rows(), "openclaw", "gate", now), 10)

    def test_merge_test_stage(self):
        now = 1700000000 + 86400
        self.assertEqual(
            stage_median(self.now_rows(stage="merge_test"), "openclaw", "merge_test", now), 10
        )

    def test_31_day_old_row_ignored(self):
        old = {
            "builder": "openclaw",
            "stage": "gate",
            "started_at": 1700000000,
            "ended_at": 1700000000 + 30 * MINUTE,
        }
        now = old["ended_at"] + 31 * 86400
        self.assertIsNone(stage_median([old], "openclaw", "gate", now))

    def test_row_within_window_kept(self):
        old = {
            "builder": "openclaw",
            "stage": "gate",
            "started_at": 1700000000,
            "ended_at": 1700000000 + 30 * MINUTE,
        }
        now = old["ended_at"] + 30 * 86400
        self.assertEqual(stage_median([old], "openclaw", "gate", now), 30)

    def test_other_builder_ignored(self):
        self.assertIsNone(stage_median(self.now_rows(builder="grok"), "openclaw", "gate", 1701000000))

    def test_bad_rows_ignored(self):
        rows = [
            {"builder": "openclaw", "stage": "gate"},  # no times
            {"builder": "openclaw", "stage": "gate", "started_at": 100, "ended_at": 90},  # reversed
            {"builder": "openclaw", "stage": "gate", "started_at": "x", "ended_at": 200},
            {"builder": "openclaw", "stage": "gate", "started_at": 100, "ended_at": INF},
            {"builder": "openclaw", "stage": "gate", "started_at": NAN, "ended_at": 200},
            {"builder": "openclaw", "stage": "gate", "started_at": 1700000000, "ended_at": 1700000600},
            False,
            None,
            "nope",
        ]
        self.assertEqual(stage_median(rows, "openclaw", "gate", 1701000000), 10)

    def test_nonfinite_now_ignored(self):
        rows = self.now_rows()
        self.assertIsNone(stage_median(rows, "openclaw", "gate", INF))
        self.assertIsNone(stage_median(rows, "openclaw", "gate", None))

    def test_bad_days_ignored(self):
        self.assertIsNone(
            stage_median(self.now_rows(), "openclaw", "gate", 1701000000, days=None)
        )

    def test_row_ending_in_the_future_ignored(self):
        row = {
            "builder": "openclaw",
            "stage": "gate",
            "started_at": 1700000000,
            "ended_at": 1700000900,
        }
        now = row["ended_at"] - 300  # row is still running / clock skew
        self.assertIsNone(stage_median([row], "openclaw", "gate", now))

    def test_empty_history(self):
        self.assertIsNone(stage_median([], "openclaw", "gate", 1701000000))

    def test_custom_days_window(self):
        row = {
            "builder": "openclaw",
            "stage": "merge_test",
            "started_at": 1700000000,
            "ended_at": 1700000000 + 20 * MINUTE,
        }
        self.assertIsNone(stage_median([row], "openclaw", "merge_test", row["ended_at"] + 10 * 86400, days=7))

    def test_median_rounds_to_whole_minutes(self):
        rows = [
            {"builder": "openclaw", "stage": "gate", "started_at": 0, "ended_at": 61},
            {"builder": "openclaw", "stage": "gate", "started_at": 0, "ended_at": 172},
        ]
        # minutes: 61/60 = 1.0166.., 172/60 = 2.8666.. -> median 1.94 -> 2
        self.assertEqual(stage_median(rows, "openclaw", "gate", 200), 2)


class TestEtaTextQueued(unittest.TestCase):
    def card(self, **extra):
        base = {
            "state": "queued",
            "builder": "openclaw",
            "backoff": False,
            "stalled": False,
            "jobs_ahead": 0,
            "verified_times": [],
            "remaining_rows": 0,
            "attempt_started_at": None,
        }
        base.update(extra)
        return base

    def test_next_when_no_jobs_ahead(self):
        self.assertEqual(eta_text(self.card(jobs_ahead=0), [], 1701000000), "next")

    def test_singular_job_ahead(self):
        self.assertEqual(eta_text(self.card(jobs_ahead=1), [], 1701000000), "after 1 job ahead")

    def test_plural_jobs_ahead(self):
        self.assertEqual(eta_text(self.card(jobs_ahead=3), [], 1701000000), "after 3 jobs ahead")

    def test_missing_jobs_ahead_treated_as_next(self):
        self.assertEqual(eta_text(self.card(jobs_ahead=None), [], 1701000000), "next")

    def test_backoff_does_not_hide_queue_position(self):
        self.assertEqual(
            eta_text(self.card(jobs_ahead=2, backoff=True), [], 1701000000), "after 2 jobs ahead"
        )

    def test_stalled_does_not_hide_queue_position(self):
        self.assertEqual(
            eta_text(self.card(jobs_ahead=1, stalled=True), [], 1701000000), "after 1 job ahead"
        )


class TestEtaTextHidden(unittest.TestCase):
    def card(self, **extra):
        base = {
            "state": "building",
            "builder": "openclaw",
            "backoff": False,
            "stalled": False,
            "jobs_ahead": 0,
            "verified_times": [],
            "remaining_rows": 0,
            "attempt_started_at": None,
        }
        base.update(extra)
        return base

    def test_backoff_hides_estimate(self):
        times = [1700000000, 1700006000, 1700012000]
        self.assertIsNone(eta_text(self.card(backoff=True, verified_times=times, remaining_rows=3), [], 1701000000))

    def test_stalled_hides_estimate(self):
        times = [1700000000, 1700006000, 1700012000]
        self.assertIsNone(eta_text(self.card(stalled=True, verified_times=times, remaining_rows=3), [], 1701000000))

    def test_building_without_evidence_hidden(self):
        # No verified commit times at all -> no evidence.
        self.assertIsNone(eta_text(self.card(remaining_rows=5), [], 1701000000))

    def test_building_with_one_verified_row_hidden(self):
        times = [1700000000]
        self.assertIsNone(
            eta_text(self.card(verified_times=times, remaining_rows=4), [], 1701000000)
        )

    def test_non_building_non_queued_state_hidden(self):
        self.assertIsNone(eta_text(self.card(state="gate"), [], 1701000000))


class TestEtaTextBuilding(unittest.TestCase):
    def card(self, **extra):
        base = {
            "state": "building",
            "builder": "openclaw",
            "backoff": False,
            "stalled": False,
            "jobs_ahead": 0,
            "verified_times": [],
            "remaining_rows": 0,
            "attempt_started_at": None,
        }
        base.update(extra)
        return base

    def test_range_text(self):
        # gaps 10,10,30 -> median 10; 3 rows -> 24..39
        times = [
            1700000000,
            1700000000 + 10 * MINUTE,
            1700000000 + 20 * MINUTE,
            1700000000 + 50 * MINUTE,
        ]
        text = eta_text(self.card(verified_times=times, remaining_rows=3), [], 1701000000)
        self.assertEqual(text, "est. 24\u201339 min to built")

    def test_single_value_text(self):
        # median 1 min, 1 row -> (1, 1)
        text = eta_text(
            self.card(verified_times=[1700000000, 1700000000 + MINUTE], remaining_rows=1),
            [],
            1701000000,
        )
        self.assertEqual(text, "est. 1 min to built")

    def test_then_gate_history(self):
        times = [1700000000, 1700006000, 1700012000]
        history = [
            {"builder": "openclaw", "stage": "gate", "started_at": 1700000000, "ended_at": 1700000000 + 600},
        ]
        # gaps 100, 100 min -> median 100; 3 rows -> 240 .. 390
        text = eta_text(self.card(verified_times=times, remaining_rows=3), history, 1701000000)
        self.assertEqual(text, "est. 240\u2013390 min to built, then ~10 min gate")

    def test_merge_test_history_not_shown(self):
        times = [1700000000, 1700006000, 1700012000]
        history = [
            {"builder": "openclaw", "stage": "merge_test", "started_at": 1700000000, "ended_at": 1700000000 + 900},
        ]
        text = eta_text(self.card(verified_times=times, remaining_rows=3), history, 1701000000)
        self.assertEqual(text, "est. 240\u2013390 min to built")

    def test_gate_history_from_other_builder_not_shown(self):
        times = [1700000000, 1700006000, 1700012000]
        history = [
            {"builder": "grok", "stage": "gate", "started_at": 1700000000, "ended_at": 1700000000 + 600},
        ]
        text = eta_text(self.card(verified_times=times, remaining_rows=3), history, 1701000000)
        self.assertEqual(text, "est. 240\u2013390 min to built")

    def test_nothing_remaining_returns_zero_range(self):
        times = [1700000000, 1700000000 + 10 * MINUTE]
        text = eta_text(self.card(verified_times=times, remaining_rows=0), [], 1701000000)
        self.assertEqual(text, "est. 0 min to built")


if __name__ == "__main__":
    unittest.main()