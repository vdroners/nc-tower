#!/usr/bin/env python3
"""TFS-4 tests: builder_order, bench and catalog inside board.free_health. Fake lane names only.

Run from repo root: python3 -m unittest tools/workboard/tests/test_free_reports.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sidecar"))
import collect
import free_reports
from sidecar.workboard import sanitize_workboard

HEALTH = {"generated": "Sun Dec 13 9:55 AM PT", "generated_epoch": 1796100000, "retire_candidates": [],
          "lanes": []}
LANES = {
    "builder_order": ["fake-b", "fake-off", "fake-a", "fake-missing", "fake-b"],
    "lanes": [{"lane": "fake-a", "enabled": True}, {"lane": "fake-b", "enabled": True},
              {"lane": "fake-off", "enabled": False}, {"lane": "fake-cat", "enabled": False}],
}
BENCH = {
    "stamp": "20261213-0300",
    "results": [{"lane": "fake-a", "task": "slug", "pass": True, "tail": "SECRET TAIL"}],
    "scores": {"fake-a": {"lane": "fake-a", "passes": 3, "runs": 3, "wall_s": 307, "tokens": 0, "pass_rate": 1.0},
               "fake-b": {"lane": "fake-b", "passes": 0, "runs": 3, "wall_s": 90, "tokens": 0, "pass_rate": 0.0}},
    "brief_caps": {"fake-a": 12000},
    "retire_candidates": ["fake-b"],
}


def catalog(n):
    return {"generated_at": "2026-12-13 06:15:19", "providers": [
        {"provider": "fakeprov", "name": "Fake Prov", "candidates": [
            {"id": "fakeprov/model-%d" % i, "name": "x", "coding_hint": True} for i in range(n)]},
        {"provider": "otherprov", "candidates": [{"id": "fake-cat", "context": "8K"}]},
    ]}


class FreeReportsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / "home"
        self.ft = self.home / "claw" / "freetier"
        self.reports = self.ft / "reports"
        self.reports.mkdir(parents=True)
        self.config = collect.Config(
            home=self.home, ops_root=root / "ops", jobs_dir=self.home / "cj",
            claw_jobs_dir=self.home / "cl", output=root / "o.json", cache=root / "c.json",
            done_log=self.home / "cj" / "done.log")
        self.write(self.reports / "quota-health.json", HEALTH)
        self.write(self.ft / "lanes.json", LANES)

    def write(self, path, data):
        path.write_text(data if isinstance(data, str) else json.dumps(data))

    def snapshot(self):
        return {p: p.stat().st_mtime_ns for p in self.home.rglob("*") if p.is_file()}

    def attach(self):
        board = {}
        collect._attach_free_health(board, self.config, _NoCache())
        return board.get("free_health")

    def test_no_bench_file_is_null_not_zeros(self):
        fh = self.attach()
        self.assertIn("bench", fh)
        self.assertIsNone(fh["bench"])
        self.assertIsNone(fh["catalog"])
        out = sanitize_workboard({"schema": 1, "free_health": fh})["free_health"]
        self.assertIsNone(out["bench"])
        self.assertIsNone(out["catalog"])
        # A bench file that does not parse is also no reading.
        self.write(self.reports / "bench-20261213.json", "not json")
        self.assertIsNone(self.attach()["bench"])

    def test_newest_bench_summary(self):
        self.write(self.reports / "bench-20261206.json", dict(BENCH, stamp="old"))
        self.write(self.reports / "bench-20261213.json", BENCH)
        self.write(self.reports / "bench-latest.json", dict(BENCH, stamp="wrong"))
        bench = self.attach()["bench"]
        self.assertEqual(bench["date"], "2026-12-13")
        self.assertEqual(bench["stamp"], "20261213-0300")
        rows = {r["lane"]: r for r in bench["lanes"]}
        self.assertEqual(rows["fake-a"], {"lane": "fake-a", "passes": 3, "runs": 3, "wall_s": 307, "cap": 12000})
        self.assertIsNone(rows["fake-b"]["cap"])
        self.assertNotIn("SECRET TAIL", json.dumps(bench))

    def test_retire_candidates_copied_not_acted_on(self):
        self.write(self.reports / "bench-20261213.json", BENCH)
        before = self.snapshot()
        fh = self.attach()
        self.assertEqual(fh["bench"]["retire_candidates"], ["fake-b"])
        self.assertIn("fake-b", fh["builder_order"])
        self.assertEqual(self.snapshot(), before)

    def test_builder_order_enabled_only(self):
        self.assertEqual(self.attach()["builder_order"], ["fake-b", "fake-a"])
        self.assertIsNone(free_reports.build_builder_order({"lanes": []}))
        self.assertIsNone(free_reports.build_builder_order(None))

    def test_catalog_caps_at_30_and_cannot_enable_lane(self):
        self.write(self.reports / "new-free-model-candidates-20261212.json", catalog(2))
        self.write(self.reports / "new-free-model-candidates-20261213.json", catalog(40))
        before = self.snapshot()
        fh = self.attach()
        cat = fh["catalog"]
        self.assertEqual(len(cat["candidates"]), 30)
        self.assertEqual(cat["count"], 41)
        self.assertTrue(cat["truncated"])
        self.assertEqual(cat["candidates"][0], {"provider": "fakeprov", "model": "fakeprov/model-0"})
        self.assertEqual(cat["generated_at"], "2026-12-13 06:15:19")
        self.assertNotIn("fake-cat", fh["builder_order"])
        self.assertEqual(self.snapshot(), before)
        out = sanitize_workboard({"schema": 1, "free_health": dict(fh, catalog=dict(cat, candidates=[
            {"provider": "p", "model": "m"}] * 50))})["free_health"]
        self.assertEqual(len(out["catalog"]["candidates"]), 30)

    def test_sanitizer_drops_extra_keys(self):
        self.write(self.reports / "bench-20261213.json", BENCH)
        self.write(self.reports / "new-free-model-candidates-20261213.json", catalog(3))
        fh = self.attach()
        fh["catalog"]["candidates"][0]["sneaky"] = "x"
        fh["catalog"]["sneaky"] = 1
        fh["bench"]["lanes"][0]["tail"] = "SECRET"
        fh["bench"]["results"] = BENCH["results"]
        fh["builder_order"].append({"lane": "obj"})
        out = sanitize_workboard({"schema": 1, "free_health": fh})["free_health"]
        self.assertEqual(out["catalog"]["candidates"][0], {"provider": "fakeprov", "model": "fakeprov/model-0"})
        self.assertNotIn("sneaky", out["catalog"])
        self.assertNotIn("tail", out["bench"]["lanes"][0])
        self.assertNotIn("results", out["bench"])
        self.assertEqual(out["builder_order"], ["fake-b", "fake-a"])
        self.assertEqual(out["bench"]["retire_candidates"], ["fake-b"])

    def test_missing_health_leaves_block_off(self):
        (self.reports / "quota-health.json").unlink()
        self.write(self.reports / "bench-20261213.json", BENCH)
        self.assertIsNone(self.attach())


class _NoCache:
    def get(self, path, loader):
        return loader(path)


if __name__ == "__main__":
    unittest.main()
