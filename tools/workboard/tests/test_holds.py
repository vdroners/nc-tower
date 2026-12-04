#!/usr/bin/env python3
"""
Unit tests for tools/workboard/holds.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_holds.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from holds import group_holds, group_prefix

NOW = "2026-12-01T16:00:00-08:00"


def _job(jid, state="hold_ready", verdict="pass", repo="vdroners/nc-tower"):
    return {
        "id": jid,
        "state": state,
        "title": "t " + jid,
        "branch": "claw/" + jid,
        "repo": repo,
        "gate_verdict": verdict,
        "gate_by": "sarge",
        "area": "workboard",
        "updated": NOW,
    }


class TestGroupPrefix(unittest.TestCase):
    def test_known_prefixes(self):
        self.assertEqual(group_prefix("a08in-xyz"), "a08in")
        self.assertEqual(group_prefix("sg-foo"), "sg")
        self.assertEqual(group_prefix("wb-b-fix7"), "wb")
        self.assertEqual(group_prefix("ncsim-1"), "ncsim")
        self.assertEqual(group_prefix("alf28-tuholds"), "alf28")

    def test_chain_and_bare(self):
        self.assertEqual(group_prefix("chain-x-y"), "chain-x")
        self.assertIsNone(group_prefix("solo"))
        self.assertIsNone(group_prefix(""))
        self.assertIsNone(group_prefix(None))


class TestGroupHolds(unittest.TestCase):
    def test_a08in_grouping_from_queue(self):
        jobs = [_job("a08in-a"), _job("a08in-b", verdict="fix_needed"),
                _job("wb-1"), _job("running-1", state="running")]
        res = group_holds(jobs, None, NOW)
        self.assertEqual([b["id"] for b in res["batches"]], ["a08in", "wb"])
        a08 = res["batches"][0]
        self.assertEqual(a08["total_n"], 2)
        self.assertEqual(a08["ready_n"], 1)
        self.assertEqual(a08["progress_text"], "1 ready")
        self.assertFalse(a08["ready"])
        self.assertEqual(a08["repos"], ["vdroners/nc-tower"])
        self.assertEqual(res["ungrouped"], [])
        self.assertEqual(res["as_of"], NOW)

    def test_manifest_merge_with_queue(self):
        manifest = {
            "updated": NOW,
            "batches": [
                {"id": "a08in", "ready": True, "jobs": [
                    {"id": "a08in-m1", "branch": "b", "repo": "r1",
                     "wt": "w", "gate_verdict": "pass", "gate_by": "p4",
                     "tags": [], "tests": "green"},
                ]},
            ],
        }
        jobs = [_job("a08in-q1"), _job("wb-q2", verdict="pass")]
        res = group_holds(jobs, manifest, NOW)
        by_id = {b["id"]: b for b in res["batches"]}
        self.assertEqual(sorted(by_id), ["a08in", "wb"])
        self.assertEqual([j["id"] for j in by_id["a08in"]["jobs"]],
                         ["a08in-m1", "a08in-q1"])
        self.assertTrue(by_id["a08in"]["ready"])
        self.assertEqual(by_id["a08in"]["repos"], ["r1", "vdroners/nc-tower"])
        self.assertTrue(by_id["wb"]["ready"])

    def test_empty(self):
        res = group_holds([], None, NOW)
        self.assertEqual(res["batches"], [])
        self.assertEqual(res["ungrouped"], [])
        res2 = group_holds([], {"batches": []}, NOW)
        self.assertEqual(res2["batches"], [])

    def test_totals_present_and_absent(self):
        jobs = [_job("a08in-a"), _job("a08in-b")]
        with_tot = group_holds(jobs, None, NOW, totals={"a08in": 104})
        self.assertEqual(with_tot["batches"][0]["progress_text"], "2 of 104 ready")
        without = group_holds(jobs, None, NOW)
        self.assertEqual(without["batches"][0]["progress_text"], "2 ready")

    def test_ungrouped_and_state_filter(self):
        jobs = [_job("solo"), _job("done-1", state="done")]
        res = group_holds(jobs, None, NOW)
        self.assertEqual(res["batches"], [])
        self.assertEqual([j["id"] for j in res["ungrouped"]], ["solo"])


if __name__ == "__main__":
    unittest.main()
