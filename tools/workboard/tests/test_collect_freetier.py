#!/usr/bin/env python3
"""Collector freetier hook cases.

The cases live on CollectorTest in test_collect.py. This module re-runs
them so `python3 -m unittest tools/workboard/tests/test_collect_freetier.py`
covers the hook without collecting the rest of the collector suite.
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_collect


class FreetierHookTests(unittest.TestCase):
    def setUp(self):
        self.case = test_collect.CollectorTest("run")
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_freetier_lanes_from_fixtures(self):
        self.case.test_freetier_lanes_from_fixtures()

    def test_freetier_digest_status_summary(self):
        self.case.test_freetier_digest_status_summary()

    def test_freetier_call_error_omits_key(self):
        self.case.test_freetier_call_error_omits_key()

    def test_freetier_secret_symlink_is_not_opened(self):
        self.case.test_freetier_secret_symlink_is_not_opened()


if __name__ == "__main__":
    unittest.main()
