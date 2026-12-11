import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
for entry in (str(HERE.parent), str(HERE.parent.parent.parent)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import accounts

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=accounts.PT).timestamp()
RATES = {"as_of": "2026-12-03", "models": {"claude-sonnet": {"in": 3.0, "out": 15.0}}}


def item(account, model="claude-sonnet-5-5", tin=1_000_000, tout=100_000, **extra):
    label = {"p1": "claude p1", "p2": "claude p2", "free": "free lane"}.get(account, account)
    row = {"id": "x", "account": label, "model": model, "stage": "merged", "problem": None,
           "started_at": "2026-12-03T08:00:00-08:00", "cost_usd": None, "tokens": {"in": tin, "out": tout}}
    row.update(extra)
    return row


def by_id(rows):
    return {row["id"]: row for row in rows}


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def build(self, **kw):
        kw.setdefault("rates", RATES)
        return by_id(accounts.build_accounts(NOW, approvals_dir=self.dir, **kw))

    def approve(self, account, until, name=None, **extra):
        data = {"account": account, "until": until, **extra}
        (self.dir / f"overage-{name or account}.json").write_text(json.dumps(data))

    def approve_runner(self, account, seconds):
        """The exact payload tools/workboard/runner.py writes (the only shape the guards accept)."""
        until = datetime.fromtimestamp(NOW + seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.approve(account, until, user="admin",
                     at=datetime.fromtimestamp(NOW, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     duration_s=seconds, reason="")
        os.chmod(self.dir / f"overage-{account}.json", 0o600)

    def test_six_accounts_in_order(self):
        rows = accounts.build_accounts(NOW, approvals_dir=self.dir, rates=RATES)
        self.assertEqual([r["id"] for r in rows], ["p1", "p2", "codex", "cursor", "supergrok", "free"])

    def test_no_sources_gives_null_stale_never_zero(self):
        rows = self.build()
        for aid in ("codex", "cursor", "supergrok"):
            for window in rows[aid]["windows"]:
                self.assertIsNone(window["pct"])
                self.assertTrue(window["stale"])
            self.assertIsNone(rows[aid]["usage"]["pct"])
        self.assertIsNone(rows["codex"]["cost"]["today_usd"])
        self.assertIsNone(rows["codex"]["tokens"]["in"])

    def test_cursor_pool_percent_and_stale_pool(self):
        pools = [{"id": "cursor-pool", "pct": 76.5, "resets": "Monday", "stale": False}]
        win = self.build(pools=pools)["cursor"]["windows"][0]
        self.assertEqual((win["pct"], win["stale"]), (76.5, False))
        stale = [{"id": "cursor-pool", "pct": None, "resets": "Monday", "stale": True}]
        win = self.build(pools=stale)["cursor"]["windows"][0]
        self.assertEqual((win["pct"], win["stale"]), (None, True))

    def test_claude_windows_percent_scale_and_stale(self):
        claude = {"profiles": {
            "p1": {"five_hour": 0.5, "seven_day": 0.01, "resets": {"five_hour": "2026-12-03T20:00:00+00:00"}, "stale": False},
            "p2": {"five_hour": 0.9, "seven_day": 0.9, "resets": {}, "stale": True}}}
        rows = self.build(claude=claude)
        self.assertEqual([w["pct"] for w in rows["p1"]["windows"]], [50.0, 1.0])
        self.assertEqual(rows["p1"]["usage"]["pct"], 50.0)
        self.assertTrue(all(w["pct"] is None and w["stale"] for w in rows["p2"]["windows"]))

    def test_missing_rate_gives_null_estimate_not_zero(self):
        rows = self.build(items=[item("codex", model="gpt-5-codex")])
        self.assertIsNone(rows["codex"]["cost"]["estimate_usd"])
        self.assertEqual(rows["codex"]["cost"]["basis"], "unknown")
        self.assertIsNone(accounts._estimate([item("p2", model="mystery")], RATES))

    def test_one_unpriced_item_voids_estimate(self):
        rows = self.build(items=[item("p2"), item("p2", model="mystery")])
        self.assertIsNone(rows["p2"]["cost"]["estimate_usd"])

    def test_estimate_and_real_are_separate_keys(self):
        rows = self.build(items=[item("p2", cost_usd=1.25)])
        cost = rows["p2"]["cost"]
        self.assertEqual(cost["today_usd"], 1.25)
        self.assertEqual(cost["estimate_usd"], 4.5)  # 1M in * 3 + 0.1M out * 15
        self.assertEqual(cost["estimate_label"], "estimate")
        self.assertIsNone(cost["overage_usd"])
        self.assertIsNone(rows["p2"]["usage"]["overage_usd"])

    def test_real_cost_not_filled_from_estimate(self):
        cost = self.build(items=[item("p2")])["p2"]["cost"]
        self.assertIsNone(cost["today_usd"])
        self.assertIsNotNone(cost["estimate_usd"])

    def test_basis_in_fixed_set(self):
        rows = self.build(items=[item("p2"), item("codex", model="x")])
        for row in rows.values():
            self.assertIn(row["cost"]["basis"], accounts.BASIS_VALUES)
        self.assertEqual(rows["free"]["cost"]["basis"], "free")
        self.assertIsNone(rows["free"]["cost"]["estimate_usd"])

    def test_missing_rate_table_gives_null(self):
        rows = by_id(accounts.build_accounts(NOW, items=[item("p2")], rates={}, approvals_dir=self.dir))
        self.assertIsNone(rows["p2"]["cost"]["estimate_usd"])
        self.assertEqual(accounts.load_rates(self.dir / "nope.json"), {})

    def test_checked_in_rate_table_loads(self):
        rates = accounts.load_rates()
        self.assertEqual(rates["unit"], "usd_per_million_tokens")
        self.assertIsNotNone(accounts._rate_for(rates, "claude-sonnet-5-5"))
        self.assertIsNone(accounts._rate_for(rates, "gpt-5"))

    def test_jobs_today_ok_failed(self):
        old = item("p2", started_at="2026-11-20T08:00:00-08:00")
        rows = self.build(items=[item("p2"), item("p2", stage="failed", problem="failed"), old])
        self.assertEqual(rows["p2"]["jobs"], {"today": 2, "ok": 1, "failed": 1})

    def test_concurrency_against_rules(self):
        rows = self.build(running={"p1": 1, "cursor": 3})
        self.assertEqual(rows["p1"]["concurrency"], {"used": 1, "max": 1})
        self.assertEqual(rows["p2"]["concurrency"], {"used": 0, "max": 1})
        self.assertEqual(rows["codex"]["concurrency"]["max"], 1)
        self.assertEqual(rows["cursor"]["concurrency"], {"used": 3, "max": 5})

    def test_p1_overage_never_even_with_approval_file(self):
        future = datetime.fromtimestamp(NOW + 3600, timezone.utc).isoformat()
        self.approve("p1", future)
        row = self.build()["p1"]["overage"]
        self.assertEqual(row, {"capable": False, "state": "never", "until": None, "remaining_s": None})

    def test_p2_overage_states(self):
        iso = lambda s: datetime.fromtimestamp(NOW + s, timezone.utc).isoformat()
        self.assertEqual(self.build()["p2"]["overage"]["state"], "off")
        self.approve_runner("p2", 7200)
        over = self.build()["p2"]["overage"]
        self.assertEqual((over["capable"], over["state"], over["remaining_s"]), (True, "on", 7200))
        self.assertEqual(over["until"], iso(7200))
        self.approve_runner("p2", 600)
        self.assertEqual(self.build()["p2"]["overage"]["state"], "expiring")
        # WP-S2 fix r1: a bare {account, until} file is refused by the guards, so the board says off.
        self.approve("p2", iso(7200))
        self.assertEqual(self.build()["p2"]["overage"]["state"], "off")

    def test_overage_fails_closed(self):
        iso = lambda s: datetime.fromtimestamp(NOW + s, timezone.utc).isoformat()
        for until in (iso(-5), iso(13 * 3600), "garbage", None):
            self.approve("p2", until)
            self.assertEqual(self.build()["p2"]["overage"]["state"], "off", until)
        (self.dir / "overage-p2.json").write_text("{not json")
        self.assertEqual(self.build()["p2"]["overage"]["state"], "off")
        self.approve("codex", iso(3600), name="p2")  # wrong account inside file
        self.assertEqual(self.build()["p2"]["overage"]["state"], "off")

    def test_non_capable_accounts_never(self):
        rows = self.build()
        for aid in ("p1", "supergrok", "free"):
            self.assertEqual(rows[aid]["overage"]["state"], "never")
            self.assertFalse(rows[aid]["overage"]["capable"])
        for aid in ("p2", "codex", "cursor"):
            self.assertTrue(rows[aid]["overage"]["capable"])

    def test_symlinked_approval_not_followed(self):
        target = self.dir / "elsewhere.json"
        target.write_text(json.dumps({"account": "p2", "until": datetime.fromtimestamp(
            NOW + 3600, timezone.utc).isoformat()}))
        (self.dir / "overage-p2.json").symlink_to(target)
        self.assertEqual(self.build()["p2"]["overage"]["state"], "off")

    def test_overage_state_values_fixed(self):
        for row in self.build().values():
            self.assertIn(row["overage"]["state"], accounts.OVERAGE_STATES)


if __name__ == "__main__":
    unittest.main()
