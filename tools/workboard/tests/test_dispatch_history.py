#!/usr/bin/env python3
"""Tests for tools/workboard/dispatch_history.py (TFS-14). Fixture copies live in a temp jobs dir."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import collect
import dispatch_history as dh

PROMPT = "SECRET-PROMPT-TEXT"


def row(name, **kw):
    base = {"name": name, "kind": "build", "status": "queued", "repo": "/media/4TB/nc-gcs",
            "branch": "feat/" + name, "queued_at": "2026-12-12 10:00:00", "prompt": PROMPT}
    base.update(kw)
    return base


def make(jobs, tick=None, held=None, write_queue=True):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / "queue").mkdir()
    (root / "dispatcher" / "state").mkdir(parents=True)
    if write_queue:
        (root / "queue" / "queue.json").write_text(json.dumps({"jobs": jobs}))
    if tick is not None:
        (root / "dispatcher" / "state" / "tick-state.json").write_text(json.dumps(tick))
    if held is not None:
        (root / "dispatcher" / "state" / "held.json").write_text(json.dumps(held))
    return tmp, root


def snapshot(root):
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class DispatchHistoryTest(unittest.TestCase):
    def lists(self, jobs, **kw):
        tmp, root = make(jobs, **kw)
        self.addCleanup(tmp.cleanup)
        return dh.build_history(root)

    def test_awaiting_sarge_grant_appears_in_needs_sarge(self):
        jobs = [row("g1", status="finished", finished_at="2026-12-12 11:00:00"), row("q1")]
        got = self.lists(jobs, tick={"obs": {}, "land_seen": {"g1": "awaiting_sarge_grant", "q1": "land_queued"}},
                         held={"held": []})
        needs = got["needs_sarge"]
        self.assertTrue(needs["read"])
        self.assertEqual([(i["kind"], i["slice"]) for i in needs["items"]], [("grant", "g1")])
        self.assertEqual(needs["items"][0]["since"], "2026-12-12 11:00:00")
        self.assertEqual(needs["items"][0]["repo"], "nc-gcs")

    def test_parked_ladder_and_sarge_hold_are_needs_you(self):
        jobs = [row("p1", parked_reason="needs a call on scope"),
                row("l1", status="finished"),
                row("h1", status="held", held_reason="hold until Sarge reviews the map"),
                row("h2", status="held", held_reason="usage gate")]
        got = self.lists(jobs, tick={"obs": {"p1": {"state": "parked"}, "l1": {"state": "ladder_failed"}}},
                         held={"held": []})
        kinds = {(i["kind"], i["slice"]) for i in got["needs_sarge"]["items"]}
        self.assertEqual(kinds, {("parked", "p1"), ("ladder_stop", "l1"), ("hold", "h1")})

    def test_missing_history_file_sets_read_false_and_no_zeros(self):
        got = self.lists([], write_queue=False, tick={"obs": {}}, held={"held": []})
        for key in ("needs_sarge", "landed", "alerts"):
            self.assertEqual(got[key], {"read": False, "items": None}, key)
            self.assertNotIn("count", got[key])

    def test_missing_tick_state_is_no_reading_for_needs_and_alerts_only(self):
        got = self.lists([row("a", status="merged", landed_at="2026-12-12 12:00:00")], held={"held": []})
        self.assertEqual(got["needs_sarge"], {"read": False, "items": None})
        self.assertEqual(got["alerts"], {"read": False, "items": None})
        self.assertTrue(got["landed"]["read"])
        self.assertEqual(len(got["landed"]["items"]), 1)

    def test_missing_held_file_is_no_reading_for_needs(self):
        got = self.lists([row("a")], tick={"obs": {}})
        self.assertEqual(got["needs_sarge"], {"read": False, "items": None})
        self.assertTrue(got["alerts"]["read"])

    def test_none_is_read_true_with_empty_list(self):
        got = self.lists([row("a")], tick={"obs": {}, "land_seen": {}}, held={"held": []})
        for key in ("needs_sarge", "landed", "alerts"):
            self.assertTrue(got[key]["read"], key)
            self.assertEqual(got[key]["items"], [], key)
            self.assertEqual(got[key]["count"], 0, key)

    def test_landed_copies_row_fields_newest_first_capped_at_50(self):
        jobs = [row("s%02d" % i, status="finished", landed=True, landed_at="2026-12-%02d 10:00:00" % (i % 28 + 1),
                    landed_commit="ABCDEF1234567890", landed_note="ok " * 100) for i in range(60)]
        jobs.append(row("ext", status="merged_external", finished_at="2026-12-30 09:00:00"))
        landed = self.lists(jobs, tick={"obs": {}}, held={"held": []})["landed"]
        self.assertTrue(landed["read"])
        self.assertEqual(len(landed["items"]), dh.LANDED_CAP)
        self.assertEqual(landed["count"], 61)
        self.assertTrue(landed["truncated"])
        first = landed["items"][0]
        self.assertEqual((first["slice"], first["outcome"], first["ts"]), ("ext", "merged_external", "2026-12-30 09:00:00"))
        item = landed["items"][1]
        self.assertEqual(item["commit"], "abcdef123456")
        self.assertLessEqual(len(item["note"]), dh.NOTE_CAP)
        stamps = [i["ts"] for i in landed["items"]]
        self.assertEqual(stamps, sorted(stamps, reverse=True))

    def test_lists_are_separate(self):
        jobs = [row("g"), row("x", status="merged"), row("f", status="failed", fail_reason="tests red")]
        got = self.lists(jobs, tick={"obs": {}, "land_seen": {"g": "awaiting_sarge_grant"}}, held={"held": []})
        self.assertEqual([i["slice"] for i in got["needs_sarge"]["items"]], ["g"])
        self.assertEqual([i["slice"] for i in got["landed"]["items"]], ["x"])
        self.assertEqual([i["slice"] for i in got["alerts"]["items"]], ["f"])

    def test_alert_text_is_capped_and_has_no_prompt(self):
        jobs = [row("f1", status="failed", fail_reason="build broke " * 200),
                row("f2", status="failed"),
                row("l1", status="finished")]
        got = self.lists(jobs, tick={"obs": {"l1": {"state": "ladder_failed"}}}, held={"held": []})
        alerts = got["alerts"]["items"]
        self.assertEqual({a["kind"] for a in alerts}, {"failed", "ladder_stop"})
        for alert in alerts:
            self.assertLessEqual(len(alert["text"]), dh.ALERT_TEXT_CAP)
        self.assertNotIn(PROMPT, json.dumps(got))
        self.assertNotIn("prompt", json.dumps(got))

    def test_read_only_no_writes(self):
        tmp, root = make([row("a", status="failed")], tick={"obs": {}}, held={"held": []})
        self.addCleanup(tmp.cleanup)
        before = snapshot(root)
        dh.build_history(root)
        self.assertEqual(snapshot(root), before)


class CollectAttachTest(unittest.TestCase):
    def test_attach_dispatch_adds_three_lists(self):
        tmp, root = make([row("g")], tick={"obs": {}, "land_seen": {"g": "awaiting_sarge_grant"}}, held={"held": []})
        self.addCleanup(tmp.cleanup)
        board = {}
        collect._attach_dispatch(board, SimpleNamespace(jobs_dir=root))
        block = board["dispatch"]
        self.assertIn("slices", block)
        self.assertEqual(block["needs_sarge"]["items"][0]["kind"], "grant")
        self.assertEqual(block["landed"], {"read": True, "items": [], "count": 0, "truncated": False})

    def test_attach_dispatch_absent_without_queue(self):
        tmp, root = make([], write_queue=False)
        self.addCleanup(tmp.cleanup)
        board = {"dispatch": {"stale": True}}
        collect._attach_dispatch(board, SimpleNamespace(jobs_dir=root))
        self.assertNotIn("dispatch", board)


if __name__ == "__main__":
    unittest.main()
