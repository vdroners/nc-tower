import json
import os
import sys
import tempfile
import unittest
from unittest import mock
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


POLICY = """
lanes:
  claude_p1: {slots: {build: 4, review: 4}}
  claude_p2: {slots: {build: 4, review: 3}}
  codex: {slots: {build: 1, review: 1, total: 1}}
  codex_p2: {slots: {build: 1, review: 1, total: 1}}
  cursor: {slots: {build: 0, review: 0}}
  supergrok: {slots: {build: 3, review: 3}}
  supergrok_p1: {slots: {build: 2, review: 2}}
"""


def by_id(rows):
    return {row["id"]: row for row in rows}


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.jobs = Path(self.tmp.name)
        self.dir = self.jobs / "approvals"
        self.dir.mkdir(mode=0o700)
        self.policy = self.jobs / "policy.yaml"
        self.policy.write_text(POLICY)
        patcher = mock.patch.object(accounts, "POLICY_PATH", self.policy, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def lock(self, name, label, pid=None):
        (self.jobs / name).write_text(f"{pid or os.getpid()}\n")
        (self.jobs / f"{name}.name").write_text(label + "\n")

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

    def test_accounts_in_order(self):
        rows = accounts.build_accounts(NOW, approvals_dir=self.dir, rates=RATES)
        self.assertEqual([r["id"] for r in rows], ["p1", "p2", "codex", "codex_p2", "cursor", "supergrok", "free"])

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

    def test_concurrency_from_lane_slot_settings(self):
        rows = self.build(running={"p1": 1, "cursor": 3})
        self.assertEqual(rows["p1"]["concurrency"], {"used": 1, "max": 8})
        self.assertEqual(rows["p2"]["concurrency"], {"used": 0, "max": 7})
        self.assertEqual(rows["codex"]["concurrency"]["max"], 1)
        self.assertEqual(rows["cursor"]["concurrency"], {"used": 3, "max": 0})
        self.assertEqual(rows["supergrok"]["concurrency"]["max"], 10)
        self.assertIsNone(rows["free"]["concurrency"]["max"])

    def test_unreadable_slot_settings_give_no_limit(self):
        for text in (None, "lanes: [", "lanes: {codex: {slots: {build: yes}}}"):
            self.policy.unlink(missing_ok=True)
            if text is not None:
                self.policy.write_text(text)
            rows = self.build()
            self.assertIsNone(rows["p2"]["concurrency"]["max"], text)
            self.assertIsNone(rows["codex"]["concurrency"]["max"], text)

    def test_codex_p2_row_needs_a_lane_or_a_live_lock(self):
        self.policy.unlink()
        self.assertNotIn("codex_p2", self.build())
        self.lock(".lock", "codex:p2:some-build")
        self.assertEqual(self.build()["codex_p2"]["concurrency"], {"used": 1, "max": None})

    def test_default_policy_sits_under_the_home_of_the_jobs_dir(self):
        approvals = self.jobs / "claude-jobs" / "approvals"
        approvals.mkdir(parents=True)
        config = self.jobs / ".config" / "dispatcher"
        config.mkdir(parents=True)
        (config / "policy.yaml").write_text(POLICY)
        with mock.patch.object(accounts, "POLICY_PATH", None):
            rows = by_id(accounts.build_accounts(NOW, approvals_dir=approvals, rates=RATES))
        self.assertEqual(rows["p2"]["concurrency"]["max"], 7)

    def test_codex_p2_running_comes_from_its_locks(self):
        self.lock(".lock", "codex:p2:some-build")
        self.lock(".lock.s2", "codex:other-build")
        self.lock(".lock.s3", "codex:p2:dead-build", pid=2**31 - 1)
        rows = self.build(running={"codex": 2})
        self.assertEqual(rows["codex_p2"]["concurrency"], {"used": 1, "max": 1})
        self.assertEqual(rows["codex"]["concurrency"], {"used": 1, "max": 1})

    def test_codex_p2_unattributable_figures_are_unknown_not_zero(self):
        rows = self.build(items=[item("codex", id="p2:some-build", stage="building"), item("codex")])
        p2 = rows["codex_p2"]
        self.assertEqual(p2["jobs"], {"today": None, "ok": None, "failed": None})
        self.assertIsNone(p2["usage"]["jobs"])
        self.assertIsNone(p2["overage"])
        self.assertTrue(all(w["pct"] is None for w in p2["windows"]))
        self.assertEqual(rows["codex"]["jobs"], {"today": 1, "ok": 1, "failed": 0})

    def test_ok_counts_every_successful_finish(self):
        rows = self.build(items=[
            item("p2", stage="verifying"), item("p2", stage="merged"), item("p2", stage="deployed"),
            item("p2", stage="verifying", claimed_unverified=2), item("p2", stage="gate"),
            item("p2", stage="building"), item("p2", stage="fix_needed", problem="fix_needed")])
        self.assertEqual(rows["p2"]["jobs"], {"today": 7, "ok": 3, "failed": 1})

    def test_job_finished_today_counts_though_started_yesterday(self):
        late = item("p2", started_at="2026-12-02T23:00:00-08:00", elapsed_s=2 * 3600, stage="verifying")
        early = item("p2", started_at="2026-12-02T08:00:00-08:00", elapsed_s=3600)
        self.assertEqual(self.build(items=[late, early])["p2"]["jobs"], {"today": 1, "ok": 1, "failed": 0})

    def test_landed_or_passed_jobs_are_ok_whatever_the_checklist_says(self):
        rows = self.build(items=[
            item("p1", stage="merged", claimed_unverified=2, verdict="PASS"),
            item("p1", stage="merged", claimed_unverified=2, verdict="pending"),
            item("p1", stage="deployed", claimed_unverified=1),
            item("p1", stage="verifying", claimed_unverified=2, verdict="PASS"),
            item("p1", stage="verifying", claimed_unverified=2, verdict="pending")])
        self.assertEqual(rows["p1"]["jobs"], {"today": 5, "ok": 4, "failed": 0})

    def test_failure_that_ended_today_counts_though_started_yesterday(self):
        late = {"started_at": "2026-12-02T23:00:00-08:00", "elapsed_s": 2 * 3600}
        rows = self.build(items=[item("p2", stage=stage, problem=stage, **late)
                                 for stage in ("failed", "fix_needed")])
        self.assertEqual(rows["p2"]["jobs"], {"today": 2, "ok": 0, "failed": 2})
        # A stalled job has not ended: its elapsed time just runs up to now.
        stalled = item("p2", stage="stalled", problem="stalled", started_at="2026-12-02T23:00:00-08:00",
                       elapsed_s=11 * 3600)
        self.assertEqual(self.build(items=[stalled])["p2"]["jobs"], {"today": 0, "ok": 0, "failed": 0})

    def test_sunday_night_job_that_ended_monday_counts_today_not_in_the_week_cost(self):
        monday = datetime(2026, 11, 30, 10, 0, tzinfo=accounts.PT).timestamp()
        late = {"started_at": "2026-11-29T23:00:00-08:00", "elapsed_s": 2 * 3600, "cost_usd": 3.0}
        rows = by_id(accounts.build_accounts(monday, approvals_dir=self.dir, rates=RATES, items=[
            item("p2", **late), item("p2", stage="failed", problem="failed", **late)]))
        self.assertEqual(rows["p2"]["jobs"], {"today": 2, "ok": 1, "failed": 1})
        self.assertIsNone(rows["p2"]["cost"]["week_usd"])

    def test_antigravity_profiles_get_cards_from_lanes_and_locks(self):
        self.assertNotIn("google_agy", self.build())
        self.assertNotIn("agy_p2", self.build())
        self.policy.write_text(POLICY + "  google_agy: {slots: {total: 1}}\n  agy_p2: {slots: {total: 1}}\n")
        self.lock(".lock", "agy:p2:some-build")
        rows = self.build()
        self.assertEqual(rows["google_agy"]["concurrency"], {"used": 0, "max": 1})
        self.assertEqual(rows["agy_p2"]["concurrency"], {"used": 1, "max": 1})
        for aid in ("google_agy", "agy_p2"):
            self.assertEqual(rows[aid]["jobs"], {"today": None, "ok": None, "failed": None})
            self.assertIsNone(rows[aid]["overage"])
            self.assertTrue(all(w["pct"] is None for w in rows[aid]["windows"]))
        self.lock(".lock.s2", "agy:other-build")
        self.policy.unlink()
        self.assertEqual(self.build()["google_agy"]["concurrency"], {"used": 1, "max": None})

    def test_real_cursor_reset_with_trailing_note_is_read_as_passed(self):
        pools = [{"id": "cursor-pool", "pct": 76.5, "stale": False,
                  "resets": "Sat Nov 28 09:31 PT (check CheckSubscriptionUsage for the live date)"}]
        window = self.build(pools=pools)["cursor"]["windows"][0]
        self.assertEqual(window["resets_at"], "2026-11-28T17:31:00+00:00")
        self.assertIsNone(window["pct"])
        self.assertTrue(window["stale"])

    def test_passed_reset_drops_the_percentage(self):
        pools = [{"id": "cursor-pool", "pct": 76.5, "resets": "Sat Nov 28 09:31 PT", "stale": False}]
        row = self.build(pools=pools)["cursor"]
        self.assertEqual(row["windows"][0]["resets_at"], "2026-11-28T17:31:00+00:00")
        self.assertIsNone(row["windows"][0]["pct"])
        self.assertTrue(row["windows"][0]["stale"])
        self.assertIsNone(row["usage"]["pct"])
        pools[0]["resets"] = "Sat Dec 5 09:31 PT"
        self.assertEqual(self.build(pools=pools)["cursor"]["windows"][0]["pct"], 76.5)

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
        for aid, row in self.build().items():
            if aid != "codex_p2":
                self.assertIn(row["overage"]["state"], accounts.OVERAGE_STATES)


if __name__ == "__main__":
    unittest.main()
