#!/usr/bin/env python3
"""
Unit tests for tools/workboard/ledger.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_ledger.py
"""

import sys
import os
import tempfile
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ledger import ledger_row, ledger_key, append_rows, totals


def _rec(**over):
    rec = {
        "run_id": "20261130-085103-openclaw-wb-b-fix6-zai-df78",
        "item": "wb-b-fix6-zai",
        "attempt": 1,
        "kind": "build",
        "builder": "openclaw",
        "model": "zai/glm-4.7-flash",
        "provider": "zai",
        "branch": "claw/wb-b-fix6-zai",
        "base": "0064875d0a6a02811a726f668b3dd362ae752317",
        "log": "/home/vdroners/claw-jobs/wb-b-fix6-zai.log",
        "started_at": "2026-11-30T08:51:03-08:00",
        "ended_at": "2026-11-30T09:20:00-08:00",
        "status": "ok",
        "reason": {"category": "code", "detail": "no_commits"},
        "turns": 12,
        "cost_usd": None,
        "tokens": {"zai": {"in": 1200, "out": 800, "cache_read": 50000, "cache_write": 0, "reasoning": 0, "calls": 12}},
        "commits_on_branch": 2,
    }
    rec.update(over)
    return rec


class TestLedgerRow(unittest.TestCase):
    def test_token_summing_over_two_providers(self):
        rec = _rec(tokens={
            "zai": {"in": 1200, "out": 800, "cache_read": 50000, "reasoning": 0},
            "openrouter": {"in": 300, "out": 200, "cache_read": 100, "reasoning": 50},
        })
        row = ledger_row(rec)
        self.assertEqual(row["tokens"], {"in": 1500, "out": 1000, "cache_read": 50100, "reasoning": 50})
        self.assertFalse(row["partial"])

    def test_missing_tokens_is_partial(self):
        row = ledger_row(_rec(tokens=None))
        self.assertEqual(row["tokens"], {"in": 0, "out": 0, "cache_read": 0, "reasoning": 0})
        self.assertTrue(row["partial"])
        row2 = ledger_row(_rec(tokens={"zai": {"in": 5, "partial": True}}))
        self.assertEqual(row2["tokens"]["in"], 5)
        self.assertTrue(row2["partial"])

    def test_cost_kinds(self):
        self.assertEqual(ledger_row(_rec())["cost_kind"], "free")
        self.assertEqual(ledger_row(_rec(builder="grok", cost_usd=1.25))["cost_kind"], "api_equiv")
        self.assertEqual(ledger_row(_rec(builder="cursor"))["cost_kind"], "estimate")

    def test_no_commits_outcome(self):
        self.assertEqual(ledger_row(_rec(commits_on_branch=0))["outcome"], "no_commits")
        self.assertEqual(ledger_row(_rec(commits_on_branch=2))["outcome"], "ok")
        self.assertEqual(ledger_row(_rec(status="failed"))["outcome"], "failed")
        self.assertEqual(ledger_row(_rec(status=None, ended_at="x"))["outcome"], "unknown")

    def test_unkeyable_and_unfinished_are_none(self):
        self.assertIsNone(ledger_row({"item": "x", "status": "ok"}))  # no run_id, no log
        self.assertIsNone(ledger_row(_rec(ended_at=None, status=None)))  # not ended
        self.assertIsNone(ledger_row("not a dict"))
        # log-keyed record still works
        self.assertEqual(ledger_row(_rec(run_id=None))["run_id"], None)
        self.assertEqual(ledger_key(_rec(run_id=None)), "log:/home/vdroners/claw-jobs/wb-b-fix6-zai.log")


class TestAppendRowsAndTotals(unittest.TestCase):
    def test_append_rows_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            recs = [_rec(), _rec(run_id=None)]
            self.assertEqual(append_rows(path, recs), 2)
            self.assertEqual(append_rows(path, recs), 0)
            self.assertEqual(append_rows(path, [_rec(run_id="20261130-090000-openclaw-wb-b-fix6-zai-beef", status="failed")]), 1)
            with open(path, "r", encoding="utf-8") as f:
                lines = [ln for ln in f.read().splitlines() if ln]
            self.assertEqual(len(lines), 3)

    def test_totals_by_builder(self):
        rows = [
            ledger_row(_rec()),
            ledger_row(_rec(builder="grok", model="grok-4", provider="xai", cost_usd=2.0, tokens={"xai": {"in": 10, "out": 5}})),
            ledger_row(_rec(builder="grok", model="grok-4", provider="xai", cost_usd=0.5, status="failed", tokens=None)),
        ]
        t = totals(rows, by="builder")
        self.assertEqual(t["openclaw"]["jobs"], 1)
        self.assertEqual(t["openclaw"]["ok"], 1)
        self.assertEqual(t["openclaw"]["tokens"]["cache_read"], 50000)
        self.assertEqual(t["grok"]["jobs"], 2)
        self.assertEqual(t["grok"]["ok"], 1)
        self.assertEqual(t["grok"]["tokens"]["in"], 10)
        self.assertAlmostEqual(t["grok"]["cost_usd"], 2.5)
        self.assertFalse(t["openclaw"]["partial"])
        self.assertTrue(t["grok"]["partial"])
        by_model = totals(rows, by="model")
        self.assertEqual(by_model["grok-4"]["jobs"], 2)


if __name__ == "__main__":
    unittest.main()
