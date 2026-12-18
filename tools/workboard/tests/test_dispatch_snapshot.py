#!/usr/bin/env python3
"""Tests for tools/workboard/dispatch_snapshot.py (TFS-13). Fixture copies live in a temp jobs dir."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import dispatch_snapshot as ds

PROMPT = "SECRET-PROMPT-TEXT"


def row(name, **kw):
    base = {"name": name, "kind": "build", "status": "queued", "repo": "/media/4TB/nc-tower",
            "branch": "feat/" + name, "queued_at": "2026-12-12 10:00:00", "prompt": PROMPT}
    base.update(kw)
    return base


def make(jobs, chains=None, tick=None, held=None, write_queue=True):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / "queue").mkdir()
    (root / "dispatcher" / "state").mkdir(parents=True)
    if write_queue:
        (root / "queue" / "queue.json").write_text(json.dumps({"jobs": jobs}))
    if chains is not None:
        (root / "queue" / "chains.json").write_text(json.dumps({"jobs": chains}))
    if tick is not None:
        (root / "dispatcher" / "state" / "tick-state.json").write_text(json.dumps(tick))
    if held is not None:
        (root / "dispatcher" / "state" / "held.json").write_text(json.dumps(held))
    return tmp, root


def by_id(block):
    return {s["id"]: s for s in block["slices"]}


class DispatchSnapshotTest(unittest.TestCase):
    def snap(self, jobs, **kw):
        tmp, root = make(jobs, **kw)
        self.addCleanup(tmp.cleanup)
        return ds.build_dispatch(root, clock=lambda: 1_800_000_000)

    def test_column_rule_first_match_wins_over_seven_columns(self):
        """Column rule (first match wins): landed, held, merging, fix, review, building, queued."""
        jobs = [
            row("a-landed", status="merged"),
            row("b-held", status="held", hold_reason="manual stop"),
            row("c-merge"),
            row("d-main"), row("d-main-fix-r1", kind="fix", queued_at="2026-12-12 11:00:00"),
            row("e-review"), row("rev-e-review", kind="review", queued_at="2026-12-12 11:00:00"),
            row("f-build", status="launched"),
            row("g-queued"),
        ]
        tick = {"obs": {"c-merge": {"state": "review_pass"}}, "land_seen": {}}
        got = by_id(self.snap(jobs, tick=tick))
        self.assertEqual({k: v["column"] for k, v in got.items()},
                         {"a-landed": "landed", "b-held": "held", "c-merge": "merging", "d-main": "fix",
                          "e-review": "review", "f-build": "building", "g-queued": "queued"})
        self.assertEqual(set(ds.COLUMNS), {"queued", "building", "review", "fix", "merging", "landed", "held"})

    def test_landed_beats_held_and_merging(self):
        jobs = [row("x", status="held")]
        tick = {"obs": {"x": {"state": "landed"}}, "land_seen": {"x": "land_queued"}}
        self.assertEqual(by_id(self.snap(jobs, tick=tick))["x"]["column"], "landed")

    def test_chain_of_three_slices_waits_on_dependency(self):
        jobs = [
            row("c1", status="launched"),
            row("c2", depends_on=["feat/c1"], chain="chain-x"),
            row("c3", depends_on=["feat/c2"], chain="chain-x"),
        ]
        got = by_id(self.snap(jobs, chains={"c2": {"name": "c2"}}))
        self.assertEqual([got[i]["column"] for i in ("c1", "c2", "c3")], ["building", "queued", "queued"])
        self.assertEqual(got["c2"]["waiting"]["kind"], "dep")
        self.assertEqual(got["c3"]["chain"], "chain-x")

    def test_review_on_round_two(self):
        jobs = [row("r"), row("rev-r", kind="review", status="finished", queued_at="2026-12-12 10:10:00"),
                row("r-fix-r1", kind="fix", status="finished", queued_at="2026-12-12 10:20:00"),
                row("rev-r-fix-r1", kind="review", status="launched", queued_at="2026-12-12 10:30:00")]
        s = by_id(self.snap(jobs))["r"]
        self.assertEqual(s["column"], "review")
        self.assertEqual(s["step"], {"name": "review", "round": 2, "label": "Review r2"})

    def test_manual_hold(self):
        jobs = [row("h", status="held", hold_reason="Sarge: hold for now")]
        s = by_id(self.snap(jobs, held={"held": []}))["h"]
        self.assertEqual(s["column"], "held")
        self.assertEqual(s["waiting"]["kind"], "hold_text")
        self.assertIn("hold for now", s["waiting"]["text"])

    def test_land_state_copied_not_decided(self):
        by = 'Sarge 2026-12-11 10:18 AM PT ("go")'
        jobs = [row("l", allow_sensitive_land=True, allow_sensitive_land_by=by, land_requires="needs grant")]
        tick = {"obs": {"l": {"state": "review_pass"}}, "land_seen": {"l": "awaiting_sarge_grant"}}
        s = by_id(self.snap(jobs, tick=tick))["l"]
        self.assertEqual(s["column"], "merging")
        self.assertEqual(s["land"]["state"], "awaiting_sarge_grant")
        self.assertIs(s["land"]["allow_sensitive_land"], True)
        self.assertTrue(s["land"]["allow_sensitive_land_by"].lower().startswith("sarge"))
        # no collector verdict keys
        self.assertFalse({"granted", "allowed", "can_land", "grant"} & set(s["land"]))

    def test_absent_land_flag_is_not_invented(self):
        s = by_id(self.snap([row("n")]))["n"]
        self.assertNotIn("land", s)

    def test_missing_queue_file_leaves_block_off(self):
        tmp, root = make([], write_queue=False)
        self.addCleanup(tmp.cleanup)
        self.assertIsNone(ds.build_dispatch(root))

    def test_extra_keys_and_prompt_not_in_output(self):
        jobs = [row("p", mystery_key="LEAK-ME", notes="LEAK-NOTES", log="/tmp/x.log")]
        block = self.snap(jobs)
        text = json.dumps(block)
        for bad in (PROMPT, "LEAK-ME", "LEAK-NOTES", "mystery_key", "prompt", "/tmp/x.log"):
            self.assertNotIn(bad, text)

    def test_free_rescue_and_self_review_copied(self):
        fr = {"ftq_id": "nc-tower-tfs-1", "at": "2026-12-12 11:29:32", "why": "free tries used", "free_branch": "x"}
        s = by_id(self.snap([row("f", free_rescue=fr, self_review=True, queue_pos={"lane": "a", "pos": 3, "of": 9, "x": 1})]))["f"]
        self.assertEqual(s["free_rescue"], {"id": "nc-tower-tfs-1", "at": "2026-12-12 11:29:32", "why": "free tries used"})
        self.assertIs(s["self_review"], True)
        self.assertEqual(s["queue_pos"], {"lane": "a", "pos": 3, "of": 9})

    def test_no_eta_and_read_at_from_the_read(self):
        block = self.snap([row("e")], tick={"last_tick_ts": "2020-01-01 00:00:00"})
        self.assertEqual(block["read_at"], 1_800_000_000)
        self.assertNotIn("eta", json.dumps(block).lower())
        self.assertEqual(block["inputs"], {"chains": False, "tick_state": True, "held": False})

    def test_finished_rows_awaiting_land_stay_in_merging(self):
        jobs = [row("m", status="finished"), row("rev-m", kind="review", status="finished")]
        tick = {"obs": {"m": {"state": "review_pass"}}, "land_seen": {"m": "awaiting_sarge_grant"}}
        s = by_id(self.snap(jobs, tick=tick))["m"]
        self.assertEqual(s["column"], "merging")
        self.assertEqual(s["land"]["state"], "awaiting_sarge_grant")

    def test_finished_handback_ready_without_land_stays_in_merging(self):
        jobs = [row("hb", status="finished")]
        s = by_id(self.snap(jobs, tick={"obs": {"hb": {"state": "handback_ready"}}}))["hb"]
        self.assertEqual(s["column"], "merging")

    def test_held_json_job_key(self):
        held = {"held": [{"job": "h", "stage": "build", "kind": "hold_tag", "reason": "hold_tag manual"}]}
        s = by_id(self.snap([row("h")], held=held))["h"]
        self.assertEqual(s["column"], "held")
        self.assertIn("hold_tag manual", s["waiting"]["text"])

    def test_terminal_only_slice_hidden_and_failed_tail_is_held(self):
        jobs = [row("done", status="finished"), row("bad", status="failed", fail_reason="boom")]
        got = by_id(self.snap(jobs))
        self.assertNotIn("done", got)
        self.assertEqual(got["bad"]["column"], "held")
        self.assertEqual(got["bad"]["waiting"]["kind"], "failed")

    def test_read_only_files_unchanged(self):
        tmp, root = make([row("z")], chains={}, tick={}, held={"held": []})
        self.addCleanup(tmp.cleanup)
        files = [p for p in root.rglob("*.json")]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
        ds.build_dispatch(root)
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files})
        self.assertEqual(sorted(files), sorted(root.rglob("*.json")))

    def test_per_column_cap_keeps_all_non_empty_columns_with_full_counts(self):
        """With 255 merging / 94 landed / 21 held (plus queued/review/fix), every column appears."""
        jobs = []
        tick_obs = {}
        for i in range(20):
            jobs.append(row(f"q-{i:03d}", queued_at=f"2026-12-17 01:{i:02d}:00"))
        for i in range(62):
            jobs.append(row(f"r-{i:03d}", queued_at=f"2026-12-17 02:00:{i:02d}"))
            jobs.append(row(f"rev-r-{i:03d}", kind="review", status="launched",
                            queued_at=f"2026-12-17 02:01:{i:02d}"))
        for i in range(4):
            jobs.append(row(f"f-{i:03d}", queued_at=f"2026-12-17 03:{i:02d}:00"))
            jobs.append(row(f"f-{i:03d}-fix-r1", kind="fix", status="launched",
                            queued_at=f"2026-12-17 03:{i + 10:02d}:00"))
        for i in range(255):
            name = f"m-{i:03d}"
            jobs.append(row(name, status="finished",
                            queued_at=f"2026-12-17 {4 + i // 60:02d}:{i % 60:02d}:00"))
            tick_obs[name] = {"state": "review_pass"}
        for i in range(94):
            jobs.append(row(f"l-{i:03d}", status="merged",
                            queued_at=f"2026-12-17 {10 + i // 60:02d}:{i % 60:02d}:00"))
        for i in range(21):
            jobs.append(row(f"h-{i:03d}", status="held", hold_reason="manual",
                            queued_at=f"2026-12-17 12:{i:02d}:00"))

        block = self.snap(jobs, tick={"obs": tick_obs, "land_seen": {}})
        self.assertEqual(block["count"], 20 + 62 + 4 + 255 + 94 + 21)
        self.assertIs(block["truncated"], True)
        self.assertEqual(block["column_counts"], {
            "queued": 20, "building": 0, "review": 62, "fix": 4,
            "merging": 255, "landed": 94, "held": 21,
        })
        shown_by_col = {}
        for s in block["slices"]:
            shown_by_col.setdefault(s["column"], []).append(s["id"])
        self.assertEqual(set(shown_by_col), {"queued", "review", "fix", "merging", "landed", "held"})
        self.assertEqual(len(shown_by_col["queued"]), 20)
        self.assertEqual(len(shown_by_col["review"]), ds.MAX_PER_COLUMN)
        self.assertEqual(len(shown_by_col["fix"]), 4)
        self.assertEqual(len(shown_by_col["merging"]), ds.MAX_PER_COLUMN)
        self.assertEqual(len(shown_by_col["landed"]), ds.MAX_PER_COLUMN)
        self.assertEqual(len(shown_by_col["held"]), 21)
        self.assertEqual(block["truncated_columns"], {
            "review": {"shown": ds.MAX_PER_COLUMN, "total": 62},
            "merging": {"shown": ds.MAX_PER_COLUMN, "total": 255},
            "landed": {"shown": ds.MAX_PER_COLUMN, "total": 94},
        })
        # Newest slices within a truncated column are kept first
        self.assertEqual(shown_by_col["merging"][0], "m-254")
        self.assertIn("m-195", shown_by_col["merging"])
        self.assertNotIn("m-000", shown_by_col["merging"])
        self.assertEqual(shown_by_col["landed"][0], "l-093")
        self.assertNotIn("l-000", shown_by_col["landed"])

    def test_overall_cap_safety_bound_preserves_every_column(self):
        """When all 7 columns exceed MAX_PER_COLUMN, total stays <= MAX_SLICES and no column is dropped."""
        jobs = []
        tick_obs = {}
        for i in range(70):
            ts = f"2026-12-17 {i // 60:02d}:{i % 60:02d}:00"
            jobs.append(row(f"q-{i:02d}", queued_at=ts))
            jobs.append(row(f"b-{i:02d}", status="launched", queued_at=ts))
            jobs.append(row(f"r-{i:02d}", queued_at=ts))
            jobs.append(row(f"rev-r-{i:02d}", kind="review", status="launched", queued_at=ts))
            jobs.append(row(f"f-{i:02d}", queued_at=ts))
            jobs.append(row(f"f-{i:02d}-fix-r1", kind="fix", status="launched", queued_at=ts))
            jobs.append(row(f"m-{i:02d}", status="finished", queued_at=ts))
            tick_obs[f"m-{i:02d}"] = {"state": "review_pass"}
            jobs.append(row(f"l-{i:02d}", status="merged", queued_at=ts))
            jobs.append(row(f"h-{i:02d}", status="held", hold_reason="manual", queued_at=ts))

        block = self.snap(jobs, tick={"obs": tick_obs, "land_seen": {}})
        self.assertEqual(block["count"], 490)
        self.assertLessEqual(len(block["slices"]), ds.MAX_SLICES)
        self.assertEqual(len(block["slices"]), ds.MAX_SLICES)
        self.assertIs(block["truncated"], True)
        shown_cols = {s["column"] for s in block["slices"]}
        self.assertEqual(shown_cols, set(ds.COLUMNS))
        self.assertEqual(set(block["truncated_columns"]), set(ds.COLUMNS))
        for col in ds.COLUMNS:
            self.assertEqual(block["column_counts"][col], 70)
            self.assertEqual(block["truncated_columns"][col]["total"], 70)
            self.assertGreater(block["truncated_columns"][col]["shown"], 0)

    def test_uncapped_board_has_empty_truncated_columns(self):
        block = self.snap([row("a"), row("b", status="merged")])
        self.assertEqual(block["count"], 2)
        self.assertIs(block["truncated"], False)
        self.assertEqual(block["truncated_columns"], {})
        self.assertEqual(block["column_counts"]["queued"], 1)
        self.assertEqual(block["column_counts"]["landed"], 1)
        self.assertEqual(block["column_counts"]["merging"], 0)


if __name__ == "__main__":
    unittest.main()
