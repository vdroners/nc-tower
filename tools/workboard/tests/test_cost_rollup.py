#!/usr/bin/env python3
"""
Unit tests for tools/workboard/cost_rollup.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_cost_rollup.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cost_rollup import item_id, rollup, per_builder


class TestItemId(unittest.TestCase):
    def test_revc_grok_prefix(self):
        self.assertEqual(item_id("revc2-grok-wb-b-fix5"), "wb-b-fix5")

    def test_zai_suffix(self):
        self.assertEqual(item_id("wb-b-fix6-zai"), "wb-b-fix6")

    def test_ft_lane_suffix(self):
        self.assertEqual(item_id("ft-wb-a2-ledger-kimi-a2"), "wb-a2-ledger")

    def test_cursor_prefix(self):
        self.assertEqual(item_id("cursor-wb-a1-scrub"), "wb-a1-scrub")

    def test_cur_prefix(self):
        self.assertEqual(item_id("cur-wb-a0-run"), "wb-a0-run")

    def test_revc_composer_prefix(self):
        self.assertEqual(item_id("revc3-composer-wb-c1-model"), "wb-c1-model")

    def test_revc_numbered_prefix(self):
        self.assertEqual(item_id("revc1-wb-a0-run-records"), "wb-a0-run-records")

    def test_chain_prefix(self):
        self.assertEqual(item_id("chain-wb-b-read-endpoints"), "wb-b-read-endpoints")

    def test_nvidia_suffix(self):
        self.assertEqual(item_id("wb-a2-rollup-nvidia"), "wb-a2-rollup")

    def test_gemini_suffix(self):
        self.assertEqual(item_id("wb-a1-scrub-gemini"), "wb-a1-scrub")

    def test_r_suffix(self):
        self.assertEqual(item_id("wb-b-fix5-r3"), "wb-b-fix5")

    def test_try_suffix(self):
        self.assertEqual(item_id("wb-a0-run.try2-1430"), "wb-a0-run")

    def test_prev_suffix(self):
        self.assertEqual(item_id("wb-b-fix5-prev-1200"), "wb-b-fix5")

    def test_ftq_lane_a_suffix(self):
        self.assertEqual(item_id("wb-a2-rollup-kimi-a2"), "wb-a2-rollup")

    def test_ftq_lane_g_suffix(self):
        self.assertEqual(item_id("wb-a2-rollup-nemotron-g1"), "wb-a2-rollup")

    def test_generic_ftq_lanes(self):
        self.assertEqual(item_id("wb-a2-rollup-haiku-a2"), "wb-a2-rollup")
        self.assertEqual(item_id("wb-a2-rollup-qwen-g3"), "wb-a2-rollup")

    def test_combined_prefix(self):
        self.assertEqual(item_id("ft-revc3-wb-x"), "wb-x")

    def test_non_string_input(self):
        self.assertEqual(item_id(123), "123")
        self.assertEqual(item_id(None), "None")


class TestRollup(unittest.TestCase):
    def make_row(self, item, kind, builder="openclaw", cost_usd=0.0, cost_kind="free", **extra):
        row = {
            "run_id": "run-1",
            "item": item,
            "kind": kind,
            "builder": builder,
            "status": "ok",
            "outcome": "success",
            "cost_usd": cost_usd,
            "cost_kind": cost_kind,
            "started": "2026-11-30 09:00:00",
        }
        row.update(extra)
        return row

    def test_basic_rollup_builds_gates_merge_tests(self):
        rows = [
            self.make_row("wb-a0-run", "build", cost_usd=0.10, cost_kind="api_equiv"),
            self.make_row("wb-a0-run", "build", cost_usd=0.05, cost_kind="api_equiv"),  # rerun
            self.make_row("wb-a0-run", "gate", cost_usd=0.02, cost_kind="api_equiv"),
            self.make_row("wb-a0-run", "merge_test", cost_usd=0.03, cost_kind="api_equiv"),
        ]
        result = rollup(rows)

        self.assertIn("wb-a0-run", result)
        r = result["wb-a0-run"]
        self.assertEqual(r["builds"], 2)
        self.assertEqual(r["gates"], 1)
        self.assertEqual(r["reruns"], 1)  # builds - 1
        self.assertEqual(r["merge_tests"], 1)
        self.assertAlmostEqual(r["cost_usd"], 0.20)
        self.assertEqual(r["cost_kind"], "api_equiv")
        self.assertFalse(r["merged"])
        self.assertIsNone(r["to_merge_usd"])

    def test_merged_item_to_merge_usd(self):
        rows = [
            self.make_row("wb-a1-scrub", "build", cost_usd=0.50, cost_kind="estimate"),
            self.make_row("wb-a1-scrub", "gate", cost_usd=0.10, cost_kind="estimate"),
        ]
        result = rollup(rows, merged_items={"wb-a1-scrub"})

        self.assertIn("wb-a1-scrub", result)
        r = result["wb-a1-scrub"]
        self.assertTrue(r["merged"])
        self.assertAlmostEqual(r["to_merge_usd"], 0.60)

    def test_not_merged_item_to_merge_usd_none(self):
        rows = [
            self.make_row("wb-a1-scrub", "build", cost_usd=0.50, cost_kind="estimate"),
        ]
        result = rollup(rows, merged_items=set())

        r = result["wb-a1-scrub"]
        self.assertFalse(r["merged"])
        self.assertIsNone(r["to_merge_usd"])

    def test_cost_kind_free_all_free(self):
        rows = [
            self.make_row("wb-free", "build", cost_usd=0.0, cost_kind="free"),
            self.make_row("wb-free", "gate", cost_usd=0.0, cost_kind="free"),
        ]
        result = rollup(rows)
        self.assertEqual(result["wb-free"]["cost_kind"], "free")

    def test_cost_kind_estimate_any_estimate(self):
        rows = [
            self.make_row("wb-mixed", "build", cost_usd=0.10, cost_kind="api_equiv"),
            self.make_row("wb-mixed", "gate", cost_usd=0.05, cost_kind="estimate"),
        ]
        result = rollup(rows)
        self.assertEqual(result["wb-mixed"]["cost_kind"], "estimate")

    def test_cost_kind_api_equiv_no_estimate(self):
        rows = [
            self.make_row("wb-api", "build", cost_usd=0.10, cost_kind="api_equiv"),
            self.make_row("wb-api", "gate", cost_usd=0.05, cost_kind="free"),
        ]
        result = rollup(rows)
        self.assertEqual(result["wb-api"]["cost_kind"], "api_equiv")

    def test_attempts_roll_up_together(self):
        rows = [
            self.make_row("revc1-grok-wb-b-fix5", "build", builder="grok", cost_usd=0.10),
            self.make_row("revc2-grok-wb-b-fix5", "build", builder="grok", cost_usd=0.15),
            self.make_row("wb-b-fix5-zai", "gate", builder="zai", cost_usd=0.05),
        ]
        result = rollup(rows)

        self.assertIn("wb-b-fix5", result)
        r = result["wb-b-fix5"]
        self.assertEqual(r["builds"], 2)
        self.assertEqual(r["gates"], 1)
        self.assertAlmostEqual(r["cost_usd"], 0.30)

    def test_malformed_rows_ignored(self):
        rows = [
            self.make_row("wb-ok", "build", cost_usd=0.10),
            "not a dict",
            {"item": "wb-ok", "kind": "gate"},  # missing cost_usd, cost_kind
            None,
            {"kind": "build"},  # missing item
            {"item": "wb-ok", "kind": "build", "cost_usd": "not a number"},
        ]
        result = rollup(rows)

        self.assertIn("wb-ok", result)
        r = result["wb-ok"]
        # Two valid build rows (first and last), one valid gate row
        self.assertEqual(r["builds"], 2)
        self.assertEqual(r["gates"], 1)
        # Only first row has numeric cost_usd
        self.assertAlmostEqual(r["cost_usd"], 0.10)

    def test_empty_rows(self):
        result = rollup([])
        self.assertEqual(result, {})

    def test_checklists_not_used_in_rollup(self):
        # checklists is accepted but not used in rollup output
        rows = [self.make_row("wb-test", "build", cost_usd=0.10)]
        checklists = {"wb-test": {"total": 5, "verified": 3}}
        result = rollup(rows, checklists=checklists)
        self.assertIn("wb-test", result)


class TestPerBuilder(unittest.TestCase):
    def make_row(self, item, builder, cost_usd=0.0, cost_kind="free", kind="build", **extra):
        row = {
            "run_id": "run-1",
            "item": item,
            "kind": kind,
            "builder": builder,
            "status": "ok",
            "outcome": "success",
            "cost_usd": cost_usd,
            "cost_kind": cost_kind,
            "started": "2026-11-30 09:00:00",
        }
        row.update(extra)
        return row

    def test_basic_per_builder(self):
        rows = [
            self.make_row("wb-a0-run", "openclaw", cost_usd=0.10, cost_kind="api_equiv"),
            self.make_row("wb-a0-run", "openclaw", cost_usd=0.05, cost_kind="api_equiv"),
            self.make_row("wb-a1-scrub", "grok", cost_usd=0.50, cost_kind="estimate"),
        ]
        checklists = {
            "wb-a0-run": {"total": 3, "verified": 2},
            "wb-a1-scrub": {"total": 5, "verified": 4},
        }
        result = per_builder(rows, checklists)

        self.assertIn("openclaw", result)
        self.assertIn("grok", result)

        oc = result["openclaw"]
        self.assertAlmostEqual(oc["cost_usd"], 0.15)
        self.assertEqual(oc["verified_items"], 2)
        self.assertAlmostEqual(oc["usd_per_verified_item"], 0.075)

        gk = result["grok"]
        self.assertAlmostEqual(gk["cost_usd"], 0.50)
        self.assertEqual(gk["verified_items"], 4)
        self.assertAlmostEqual(gk["usd_per_verified_item"], 0.125)

    def test_non_build_rows_do_not_count_toward_verified_items(self):
        rows = [
            # Reviewer builder X submits a gate row for wb-x
            self.make_row("wb-x", "reviewer_x", cost_usd=0.20, kind="gate"),
        ]
        checklists = {
            "wb-x": {"total": 3, "verified": 2}
        }
        result = per_builder(rows, checklists)

        self.assertIn("reviewer_x", result)
        self.assertEqual(result["reviewer_x"]["verified_items"], 0)
        self.assertIsNone(result["reviewer_x"]["usd_per_verified_item"])
        self.assertAlmostEqual(result["reviewer_x"]["cost_usd"], 0.20)

    def test_zero_verified_items_returns_none(self):
        rows = [
            self.make_row("wb-a0-run", "openclaw", cost_usd=0.10),
        ]
        checklists = {
            "wb-a0-run": {"total": 3, "verified": 0},
        }
        result = per_builder(rows, checklists)

        oc = result["openclaw"]
        self.assertEqual(oc["verified_items"], 0)
        self.assertIsNone(oc["usd_per_verified_item"])

    def test_malformed_rows_ignored(self):
        rows = [
            self.make_row("wb-ok", "openclaw", cost_usd=0.10),
            "not a dict",
            {"builder": "grok"},  # missing item
            {"item": "wb-ok"},  # missing builder
            None,
        ]
        checklists = {"wb-ok": {"total": 1, "verified": 1}}
        result = per_builder(rows, checklists)

        self.assertIn("openclaw", result)
        self.assertNotIn("grok", result)
        self.assertAlmostEqual(result["openclaw"]["cost_usd"], 0.10)

    def test_multiple_builders_same_item(self):
        rows = [
            self.make_row("wb-test", "openclaw", cost_usd=0.10),
            self.make_row("revc1-grok-wb-test", "grok", cost_usd=0.20),  # rolls up to wb-test
            self.make_row("wb-test-zai", "zai", cost_usd=0.05),  # rolls up to wb-test
        ]
        checklists = {"wb-test": {"total": 4, "verified": 2}}
        result = per_builder(rows, checklists)

        # Each builder gets the full verified count for the item they built
        self.assertEqual(result["openclaw"]["verified_items"], 2)
        self.assertEqual(result["grok"]["verified_items"], 2)
        self.assertEqual(result["zai"]["verified_items"], 2)

    def test_empty_rows(self):
        result = per_builder([], {})
        self.assertEqual(result, {})

    def test_empty_checklists(self):
        rows = [self.make_row("wb-test", "openclaw", cost_usd=0.10)]
        result = per_builder(rows, {})
        self.assertEqual(result["openclaw"]["verified_items"], 0)
        self.assertIsNone(result["openclaw"]["usd_per_verified_item"])


if __name__ == "__main__":
    unittest.main()
