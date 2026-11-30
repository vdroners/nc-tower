#!/usr/bin/env python3
"""
Unit tests for tools/workboard/queuestate.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_queuestate.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from queuestate import parse_lock_pid, queue_state, resume_summary, waiting_rows


class TestQueueState(unittest.TestCase):
    def test_state_combinations(self):
        alive = lambda pid: pid == 42
        self.assertEqual(
            queue_state(None, alive, False),
            {"state": "no runner", "pause_pending": False, "pid": None},
        )
        self.assertEqual(
            queue_state(42, alive, False),
            {"state": "running", "pause_pending": False, "pid": 42},
        )
        self.assertEqual(
            queue_state(42, alive, True),
            {"state": "running", "pause_pending": True, "pid": 42},
        )
        self.assertEqual(
            queue_state(7, alive, True),
            {"state": "paused", "pause_pending": False, "pid": None},
        )
        self.assertEqual(
            queue_state(7, alive, False),
            {"state": "no runner", "pause_pending": False, "pid": None},
        )

    def test_pid_alive_raising_is_not_alive(self):
        def boom(pid):
            raise RuntimeError("cannot check")

        self.assertEqual(queue_state(42, boom, False)["state"], "no runner")
        self.assertEqual(queue_state(42, boom, True)["state"], "paused")

    def test_non_positive_pid_is_not_alive(self):
        calls = []

        def spy(pid):
            calls.append(pid)
            return True

        for pid in (0, -1):
            state = queue_state(pid, spy, False)
            self.assertEqual(state["state"], "no runner")
            self.assertIsNone(state["pid"])
        self.assertEqual(calls, [])


class TestParseLockPid(unittest.TestCase):
    def test_parse_cases(self):
        self.assertEqual(parse_lock_pid("123\n"), 123)
        self.assertEqual(parse_lock_pid("12 x"), 12)
        self.assertIsNone(parse_lock_pid("abc"))
        self.assertIsNone(parse_lock_pid(""))
        self.assertIsNone(parse_lock_pid(None))
        self.assertIsNone(parse_lock_pid("0"))
        self.assertIsNone(parse_lock_pid("-5"))


class TestWaitingRows(unittest.TestCase):
    def test_order_and_started_ids(self):
        manifest = [
            {"id": "a", "label": "Alpha"},
            {"label": "No id"},
            {"id": "b", "label": "Beta"},
            {"id": "c", "label": "Gamma"},
        ]
        rows = waiting_rows(manifest, {"b"})
        self.assertEqual([row["id"] for row in rows], ["a", "c"])
        self.assertEqual(rows[0]["label"], "Alpha")

    def test_rows_missing_id_are_skipped(self):
        self.assertEqual(waiting_rows([{"label": "x"}], set()), [])
        self.assertEqual(waiting_rows([{"id": None, "label": "x"}], set()), [])


class TestResumeSummary(unittest.TestCase):
    RUNNING = {"state": "running", "pause_pending": False, "pid": 42}
    IDLE = {"state": "no runner", "pause_pending": False, "pid": None}

    def test_running(self):
        self.assertEqual(
            resume_summary(self.RUNNING, [{"id": "a", "label": "Alpha"}]),
            "Runner running",
        )

    def test_plural_rows_use_first_label(self):
        rows = [{"id": "a", "label": "Alpha"}, {"id": "b", "label": "Beta"}]
        self.assertEqual(
            resume_summary(self.IDLE, rows),
            "Starts a new runner for 2 waiting rows (Alpha first)",
        )

    def test_singular_row_and_id_fallback(self):
        self.assertEqual(
            resume_summary(self.IDLE, [{"id": "a", "label": "Alpha"}]),
            "Starts a new runner for 1 waiting row (Alpha first)",
        )
        self.assertEqual(
            resume_summary(self.IDLE, [{"id": "row-7"}]),
            "Starts a new runner for 1 waiting row (row-7 first)",
        )

    def test_zero_rows(self):
        self.assertEqual(resume_summary(self.IDLE, []), "Nothing waiting")


if __name__ == "__main__":
    unittest.main()
