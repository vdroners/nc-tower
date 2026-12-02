"""
Tests for tools/workboard/routes.py

Run from repo root: python3 -m unittest tools/workboard/tests/test_routes.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from routes import build_routes, strip_text

# 2026-12-01 13:00:00 PST = 2026-12-01 21:00:00 UTC
NOW = 1796158800.0  # epoch for 2026-12-01 21:00 UTC (1 PM PT)


def base_input():
    return {
        "slots": {
            "grok": {"used": 3, "cap": 20},
            "cursor": {"used": 1, "cap": 5},
            "claude": {"used": 0, "cap": 10},
        },
        "cursor_pool": {"pct": 42.0, "as_of_epoch": NOW - 3600, "cap_pct": 80.0},
        "or_quota": {"at": NOW - 300, "remaining": 800, "limit": 1000},
        "cooldowns": {"nvidia": 120},
        "lane_day": {"zai-a": 2, "zai-b": 0, "nvidia-a": 1},
        "lanes": [
            {"lane": "zai-a", "provider": "zai", "enabled": True, "max_jobs_per_day": 6},
            {"lane": "zai-b", "provider": "zai", "enabled": False, "max_jobs_per_day": 4},
            {"lane": "nvidia-a", "provider": "nvidia", "enabled": True, "max_jobs_per_day": 4},
            {"lane": "openrouter-a", "provider": "openrouter", "enabled": True},
        ],
        "providers": {
            "openrouter": {"max_concurrent": 2, "max_jobs_per_day": 50, "daily_floor": 100},
            "nvidia": {"max_concurrent": 1, "max_jobs_per_day": 4, "daily_floor": 0},
        },
        "claude_paused_until": None,
        "snapshot": {"supergrok_pct": 15.0, "cursor_pct": 42.0, "as_of_epoch": NOW - 600},
        "cli_cost": {
            "supergrok": {"today": 12.5, "week": 80.0, "runs_today": 3},
            "cursor": {"today": 4.0, "week": 20.0, "runs_today": 1},
            "claude": {"today": 0.0, "week": 10.0, "runs_today": 0},
        },
    }


class TestOrder(unittest.TestCase):
    def test_order_and_ids(self):
        routes = build_routes(base_input(), NOW)
        self.assertEqual(
            [r["id"] for r in routes],
            ["supergrok", "cursor", "claude", "openrouter", "nvidia", "zai",
             "gemini", "groq", "sambanova", "cloudflare"],
        )
        self.assertEqual(routes[0]["kind"], "paid")
        self.assertEqual(routes[3]["kind"], "free")
        self.assertEqual(routes[3]["label"], "OR")


class TestPaidRoutes(unittest.TestCase):
    def test_supergrok_ok(self):
        r = build_routes(base_input(), NOW)[0]
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "3")
        self.assertEqual(r["limit_text"], "20")
        self.assertFalse(r["stale"])
        self.assertIn("CLI-reported", r["cost_text"])
        self.assertEqual(r["runs_today"], 3)
        self.assertIn("as of", r["as_of_text"])
        self.assertIn("PT", r["as_of_text"])

    def test_cursor_ok(self):
        r = build_routes(base_input(), NOW)[1]
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "1")
        self.assertEqual(r["limit_text"], "5")
        self.assertFalse(r["stale"])

    def test_claude_paused_pt_text(self):
        inp = base_input()
        # 2026-12-02 09:30 PT = 2026-12-02 17:30 UTC
        inp["claude_paused_until"] = NOW + 3600 * 20.5  # Wed 2 Dec 9:30 PT
        r = build_routes(inp, NOW)[2]
        self.assertEqual(r["state"], "paused")
        self.assertIn("paused until", r["reason"])
        self.assertIn("PT", r["reason"])
        self.assertIn("Wed", r["reason"])
        self.assertIn("9:30 AM", r["reason"])

    def test_claude_past_pause_is_ok(self):
        inp = base_input()
        inp["claude_paused_until"] = NOW - 10
        r = build_routes(inp, NOW)[2]
        self.assertEqual(r["state"], "ok")


class TestStale(unittest.TestCase):
    def test_cursor_pool_edge_fresh(self):
        inp = base_input()
        inp["cursor_pool"]["as_of_epoch"] = NOW - 24 * 3600  # exactly 24h old
        r = build_routes(inp, NOW)[1]
        self.assertFalse(r["stale"])
        self.assertEqual(r["state"], "ok")

    def test_cursor_pool_just_stale(self):
        inp = base_input()
        inp["cursor_pool"]["as_of_epoch"] = NOW - 24 * 3600 - 1
        r = build_routes(inp, NOW)[1]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "warn")
        self.assertIn("stale", r["as_of_text"])

    def test_snapshot_edge_fresh(self):
        inp = base_input()
        inp["snapshot"]["as_of_epoch"] = NOW - 6 * 3600  # exactly 6h old
        r = build_routes(inp, NOW)[0]
        self.assertFalse(r["stale"])
        self.assertEqual(r["state"], "ok")

    def test_snapshot_just_stale(self):
        inp = base_input()
        inp["snapshot"]["as_of_epoch"] = NOW - 6 * 3600 - 1
        r = build_routes(inp, NOW)[0]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "warn")
        self.assertIn("stale", r["as_of_text"])
        # The as-of label is the old stamp, not `now` (1 PM PT).
        self.assertNotIn("1 PM", r["as_of_text"])
        self.assertIn("6 AM", r["as_of_text"])

    def test_or_quota_edge_fresh(self):
        inp = base_input()
        inp["or_quota"]["at"] = NOW - 2 * 3600
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertFalse(r["stale"])

    def test_or_quota_just_stale(self):
        inp = base_input()
        inp["or_quota"]["at"] = NOW - 2 * 3600 - 1
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "warn")


class TestQuotaFloor(unittest.TestCase):
    def test_remaining_at_floor_warn(self):
        inp = base_input()
        inp["or_quota"]["remaining"] = 100  # == daily_floor
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertEqual(r["state"], "warn")
        self.assertEqual(r["used_text"], "100/1000 left")

    def test_remaining_zero_crit(self):
        inp = base_input()
        inp["or_quota"]["remaining"] = 0
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertEqual(r["state"], "crit")


class TestFreeProviders(unittest.TestCase):
    def test_zai_day_counts(self):
        r = [x for x in build_routes(base_input(), NOW) if x["id"] == "zai"][0]
        self.assertEqual(r["used_text"], "2/10")
        self.assertEqual(r["limit_text"], "10")
        self.assertEqual(r["state"], "ok")
        self.assertIn("1/2 lanes enabled", r["reason"])

    def test_nvidia_cooldown_warn(self):
        r = [x for x in build_routes(base_input(), NOW) if x["id"] == "nvidia"][0]
        self.assertEqual(r["state"], "warn")
        self.assertIn("120s left", r["reason"])
        self.assertEqual(r["used_text"], "1/4")

    def test_provider_without_lanes_unknown(self):
        r = [x for x in build_routes(base_input(), NOW) if x["id"] == "gemini"][0]
        self.assertEqual(r["state"], "unknown")
        self.assertEqual(r["used_text"], "unknown")
        self.assertIn("no lanes", r["reason"])


class TestMissingInputs(unittest.TestCase):
    def test_empty_input_never_zero(self):
        routes = build_routes({}, NOW)
        self.assertEqual(len(routes), 10)
        for r in routes:
            self.assertEqual(r["state"], "unknown")
            self.assertNotEqual(r["used_text"], "0")
            self.assertNotEqual(r["limit_text"], "0")
        self.assertEqual(routes[2]["state"], "unknown")  # claude, no pause info

    def test_none_inp(self):
        routes = build_routes(None, NOW)
        self.assertEqual(len(routes), 10)


class TestNoCountsRead(unittest.TestCase):
    """Lanes exist but no builds-today counts were read: never show 0 (T-a)."""

    def test_lanes_but_no_lane_day_is_unknown(self):
        inp = base_input()
        del inp["lane_day"]
        r = [x for x in build_routes(inp, NOW) if x["id"] == "zai"][0]
        self.assertEqual(r["state"], "unknown")
        self.assertEqual(r["used_text"], "unknown")
        self.assertNotIn("0/10", r["used_text"])
        self.assertIn("no builds-today counts read", r["reason"])

    def test_partial_lane_day_flags_missing_lanes(self):
        inp = base_input()
        inp["lane_day"] = {"zai-a": 2}  # zai-b count unread
        r = [x for x in build_routes(inp, NOW) if x["id"] == "zai"][0]
        self.assertEqual(r["state"], "warn")
        self.assertEqual(r["used_text"], "2/10")
        self.assertIn("counts for 1/2 lanes", r["reason"])

    def test_real_zero_builds_stay_zero(self):
        inp = base_input()
        inp["lane_day"] = {"zai-a": 0, "zai-b": 0}
        r = [x for x in build_routes(inp, NOW) if x["id"] == "zai"][0]
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "0/10")


class TestMissingTimestamps(unittest.TestCase):
    """A reading with no timestamp is stale, never stamped with `now` (E14)."""

    def test_cursor_pool_without_as_of_is_stale_not_now(self):
        inp = base_input()
        del inp["cursor_pool"]["as_of_epoch"]
        r = build_routes(inp, NOW)[1]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "warn")
        self.assertIn("unknown age", r["as_of_text"])
        self.assertNotIn("13:00", r["as_of_text"])

    def test_or_quota_without_at_is_stale_not_now(self):
        inp = base_input()
        del inp["or_quota"]["at"]
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertTrue(r["stale"])
        self.assertIn("unknown age", r["as_of_text"])


class TestOpenRouterUnknownStates(unittest.TestCase):
    """Unread quota is unknown, never ok (T-a)."""

    def test_no_quota_reading_is_unknown(self):
        inp = base_input()
        del inp["or_quota"]
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertEqual(r["state"], "unknown")
        self.assertEqual(r["used_text"], "unknown")
        self.assertIn("no quota reading", r["reason"])

    def test_incomplete_quota_reading_is_unknown(self):
        inp = base_input()
        inp["or_quota"] = {"at": NOW - 300, "remaining": 800}  # no limit
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertEqual(r["state"], "unknown")
        self.assertIn("quota reading incomplete", r["reason"])


class TestCostReporting(unittest.TestCase):
    """Costs are CLI-reported; unknown run counts are never 0 (T-a)."""

    def test_runs_today_none_when_not_read(self):
        inp = base_input()
        del inp["cli_cost"]
        for r in build_routes(inp, NOW):
            self.assertIsNone(r["runs_today"])
            if r["cost_text"]:
                self.assertIn("CLI-reported", r["cost_text"])

    def test_partial_entry_says_unknown_runs(self):
        inp = base_input()
        inp["cli_cost"] = {"claude": {"today": 1.0}}  # no week, no runs_today
        r = build_routes(inp, NOW)[2]
        self.assertIn("unknown runs", r["cost_text"])
        self.assertIn("$1.00 today", r["cost_text"])
        self.assertIsNone(r["runs_today"])


class TestCursorSnapshot(unittest.TestCase):
    """snapshot cursor_pct is the fallback when slots and the pool have no percent."""

    def _cursor_only_snapshot(self):
        inp = base_input()
        del inp["slots"]["cursor"]
        del inp["cursor_pool"]
        return inp

    def test_fresh_snapshot_pct(self):
        inp = self._cursor_only_snapshot()
        inp["snapshot"]["cursor_pct"] = 37
        inp["snapshot"]["as_of_epoch"] = NOW - 600
        r = build_routes(inp, NOW)[1]
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "37%")
        self.assertFalse(r["stale"])
        self.assertIn("PT", r["as_of_text"])

    def test_snapshot_edge_fresh(self):
        inp = self._cursor_only_snapshot()
        inp["snapshot"]["as_of_epoch"] = NOW - 6 * 3600
        r = build_routes(inp, NOW)[1]
        self.assertFalse(r["stale"])
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "42%")

    def test_snapshot_just_stale(self):
        inp = self._cursor_only_snapshot()
        inp["snapshot"]["as_of_epoch"] = NOW - 6 * 3600 - 1
        r = build_routes(inp, NOW)[1]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "warn")
        self.assertEqual(r["used_text"], "42%")
        self.assertIn("stale", r["as_of_text"])
        seg = _segment_for(build_routes(inp, NOW), "Cursor")
        self.assertIn("42%", seg)
        self.assertIn("stale", seg)

    def test_pool_pct_wins_over_snapshot(self):
        inp = base_input()
        del inp["slots"]["cursor"]
        inp["cursor_pool"]["pct"] = 10
        inp["snapshot"]["cursor_pct"] = 99
        r = build_routes(inp, NOW)[1]
        self.assertEqual(r["used_text"], "10%")
        self.assertFalse(r["stale"])

    def test_empty_pool_does_not_invent_staleness(self):
        inp = base_input()
        inp["cursor_pool"] = {}
        del inp["snapshot"]
        r = build_routes(inp, NOW)[1]
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "1")
        self.assertFalse(r["stale"])

    def test_pool_without_pct_uses_snapshot(self):
        inp = base_input()
        del inp["slots"]["cursor"]
        inp["cursor_pool"] = {"as_of_epoch": NOW - 60}
        inp["snapshot"]["cursor_pct"] = 37
        inp["snapshot"]["as_of_epoch"] = NOW - 600
        r = build_routes(inp, NOW)[1]
        self.assertEqual(r["used_text"], "37%")
        self.assertEqual(r["state"], "ok")
        self.assertIn("unreadable", r["reason"])


class TestPauseTimestamps(unittest.TestCase):
    def test_naive_pt_string_is_pacific(self):
        inp = base_input()
        inp["claude_paused_until"] = "2026-12-02 09:30"
        r = build_routes(inp, NOW)[2]
        self.assertEqual(r["state"], "paused")
        self.assertEqual(r["reason"], "paused until Wed 2 Dec 9:30 AM PT")

    def test_iso_z_pause(self):
        inp = base_input()
        inp["claude_paused_until"] = "2026-12-02T17:30:00Z"
        r = build_routes(inp, NOW)[2]
        self.assertEqual(r["state"], "paused")
        self.assertIn("Wed 2 Dec 9:30 AM PT", r["reason"])

    def test_unreadable_pause_is_unknown(self):
        inp = base_input()
        inp["claude_paused_until"] = "not-a-time"
        r = build_routes(inp, NOW)[2]
        self.assertEqual(r["state"], "unknown")
        self.assertIn("unreadable", r["reason"])
        # Slot counts were read, but the strip must not present them as a
        # current Claude line while the pause time is unreadable.
        line = strip_text(build_routes(inp, NOW))
        self.assertIn("Claude unknown", line)
        self.assertNotIn("Claude 0/10", line)

    def test_numeric_string_epoch(self):
        inp = base_input()
        inp["cursor_pool"]["as_of_epoch"] = str(int(NOW - 3600))
        r = build_routes(inp, NOW)[1]
        self.assertFalse(r["stale"])
        self.assertEqual(r["state"], "ok")


class TestQuotaTimestamps(unittest.TestCase):
    def test_iso_z_quota_is_fresh(self):
        inp = base_input()
        inp["or_quota"]["at"] = "2026-12-01T20:55:00Z"  # NOW - 300
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertFalse(r["stale"])
        self.assertEqual(r["state"], "ok")
        self.assertEqual(r["used_text"], "800/1000 left")

    def test_below_floor_warns(self):
        inp = base_input()
        inp["or_quota"]["remaining"] = 99
        r = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        self.assertEqual(r["state"], "warn")

    def test_stale_crit_strip_keeps_stale_mark(self):
        inp = base_input()
        inp["or_quota"]["remaining"] = 0
        inp["or_quota"]["at"] = NOW - 2 * 3600 - 1
        routes = build_routes(inp, NOW)
        r = [x for x in routes if x["id"] == "openrouter"][0]
        self.assertTrue(r["stale"])
        self.assertEqual(r["state"], "crit")
        self.assertEqual(r["used_text"], "0/1000 left")
        seg = _segment_for(routes, "OR")
        self.assertIn("0/1000 left", seg)
        self.assertIn("crit", seg)
        self.assertIn("stale", seg)
        self.assertIn("stale", r["as_of_text"])

    def test_now_moves_the_freshness_edge(self):
        inp = base_input()
        inp["or_quota"]["at"] = NOW - 2 * 3600
        fresh = [x for x in build_routes(inp, NOW) if x["id"] == "openrouter"][0]
        later = [x for x in build_routes(inp, NOW + 1) if x["id"] == "openrouter"][0]
        self.assertFalse(fresh["stale"])
        self.assertTrue(later["stale"])
        self.assertEqual(later["state"], "warn")


class TestOtherFreeStates(unittest.TestCase):
    def test_day_cap_reached_is_crit(self):
        inp = base_input()
        inp["lane_day"] = {"zai-a": 6, "zai-b": 4}
        r = [x for x in build_routes(inp, NOW) if x["id"] == "zai"][0]
        self.assertEqual(r["state"], "crit")
        self.assertEqual(r["used_text"], "10/10")
        self.assertIn("day cap reached", r["reason"])
        seg = _segment_for(build_routes(inp, NOW), "Zai")
        self.assertIn("crit", seg)

    def test_missing_enabled_is_not_assumed(self):
        inp = base_input()
        inp["lanes"] = [
            {"lane": "groq-a", "provider": "groq", "max_jobs_per_day": 3},
        ]
        inp["lane_day"] = {"groq-a": 1}
        r = [x for x in build_routes(inp, NOW) if x["id"] == "groq"][0]
        self.assertNotIn("1/1 lanes enabled", r["reason"])
        self.assertIn("enabled unknown for 1/1 lanes", r["reason"])
        self.assertEqual(r["used_text"], "1/3")

    def test_providers_without_lanes_are_unknown(self):
        routes = {r["id"]: r for r in build_routes(base_input(), NOW)}
        for provider in ("gemini", "groq", "sambanova", "cloudflare"):
            self.assertEqual(routes[provider]["state"], "unknown")
            self.assertEqual(routes[provider]["used_text"], "unknown")
            self.assertNotEqual(routes[provider]["used_text"], "0")


def _segment_for(routes, label):
    line = strip_text(routes)
    for part in line.split(" \u00b7 "):
        if part.startswith(label + " ") or part == label:
            return part
    raise AssertionError("no segment %r in %r" % (label, line))


class TestStripText(unittest.TestCase):
    def test_strip_compact(self):
        line = strip_text(build_routes(base_input(), NOW))
        self.assertIn("SuperGrok 3/20", line)
        self.assertIn("Cursor 1/5", line)
        self.assertIn("Claude 0/10", line)
        self.assertIn("Claude 0", line)
        self.assertIn("OR 800/1000 left", line)
        self.assertIn("Nvidia 1/4", line)
        self.assertIn("\u00b7", line)
        self.assertLess(len(line), 200)

    def test_strip_keeps_warn_and_stale_visible(self):
        # nvidia is in cooldown -> warn must stay on the phone line (E17).
        line = strip_text(build_routes(base_input(), NOW))
        self.assertIn("Nvidia 1/4 [warn]", line)
        inp = base_input()
        inp["or_quota"]["remaining"] = 0  # crit, and quota still fresh
        line = strip_text(build_routes(inp, NOW))
        self.assertIn("OR 0/1000 left [crit]", line)

    def test_strip_paused(self):
        inp = base_input()
        inp["claude_paused_until"] = NOW + 3600
        line = strip_text(build_routes(inp, NOW))
        self.assertIn("Claude paused", line)

    def test_strip_non_list(self):
        self.assertEqual(strip_text(None), "")

    def test_strip_never_shows_zero_for_unknown(self):
        line = strip_text(build_routes({}, NOW))
        self.assertNotIn(" 0 ", line)
        self.assertIn("unknown", line)


if __name__ == "__main__":
    unittest.main()
