#!/usr/bin/env python3
"""Tests for provider health aggregation."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from provider_health import provider_health, strip


NOW = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)


def run(hours_ago=1, provider="zai", model="zai/glm", status="ok", reason=None):
    ended = (NOW - timedelta(hours=hours_ago)).isoformat()
    return {
        "run_id": "test-run", "builder": "openclaw", "provider": provider,
        "model": model, "started_at": ended, "ended_at": ended,
        "status": status, "reason": reason or {},
    }


class TestProviderHealth(unittest.TestCase):
    def test_window_cutoff_and_provider_key_from_model(self):
        health = provider_health([
            run(hours_ago=25, model="nvidia-trial/kimi"),
            run(model="nvidia-trial/kimi"),
            run(provider="other", model="other/model"),
        ], now=NOW)
        self.assertEqual(list(health), ["nvidia-trial", "other"])
        self.assertEqual(health["nvidia-trial"]["runs"], 1)

    def test_newest_rate_limit_sets_backoff_and_amber(self):
        health = provider_health([
            run(hours_ago=2), run(hours_ago=1),
            run(hours_ago=0, status="error",
                reason={"category": "provider", "detail": "rate_limit"}),
        ], now=NOW)
        self.assertEqual(health["zai"]["rate_limits"], 1)
        self.assertTrue(health["zai"]["backoff_now"])
        self.assertEqual(health["zai"]["state"], "amber")
        self.assertEqual(health["zai"]["last_success"],
                         (NOW - timedelta(hours=1)).isoformat())

    def test_red_when_one_of_five_ok(self):
        records = [run(hours_ago=5)]
        records += [run(hours_ago=hours, status="error") for hours in range(4)]
        health = provider_health(records, now=NOW)
        self.assertEqual(health["zai"]["ok"], 1)
        self.assertEqual(health["zai"]["state"], "red")

    def test_provider_reason_invalidates_ok_and_last_success_is_newest(self):
        records = [
            run(hours_ago=3),
            run(hours_ago=1, reason={"category": "provider", "detail": "timeout"}),
            run(hours_ago=2),
        ]
        health = provider_health(records, now=NOW)
        self.assertEqual(health["zai"]["ok"], 2)
        self.assertEqual(health["zai"]["last_success"],
                         (NOW - timedelta(hours=2)).isoformat())

    def test_malformed_rows_and_non_openclaw_records_are_skipped(self):
        records = [None, {}, run(), {"builder": "openclaw", "ended_at": "bad"}]
        ignored = run(provider="ignored")
        ignored["builder"] = "other"
        records.append(ignored)
        health = provider_health(records, outcomes=[None, {}, {"occurred_at": "bad"}], now=NOW)
        self.assertEqual(list(health), ["zai"])
        self.assertEqual(health["zai"]["runs"], 1)

    def test_outcomes_are_counted_only_inside_window(self):
        epoch_ms = int((NOW - timedelta(hours=1)).timestamp() * 1000)
        old_ms = int((NOW - timedelta(hours=25)).timestamp() * 1000)
        outcomes = [
            {"provider": "zai", "model": "zai/glm", "outcome": "success",
             "run_status": "done", "occurred_at": epoch_ms},
            {"provider": "zai", "model": "zai/glm", "outcome": "error",
             "run_status": "done", "occurred_at": epoch_ms},
            {"provider": "old", "model": "old/model", "outcome": "success",
             "run_status": "done", "occurred_at": old_ms},
        ]
        health = provider_health([], outcomes, now=NOW)
        self.assertEqual(health["zai"]["runs"], 2)
        self.assertEqual(health["zai"]["ok"], 1)
        self.assertNotIn("old", health)

    def test_strip_is_sorted_and_has_label_text(self):
        health = provider_health([
            run(provider="zai", model="glm", hours_ago=1),
            run(provider="zai", model="glm", hours_ago=0, status="error",
                reason={"category": "provider", "detail": "rate_limit"}),
            run(provider="alpha", model="alpha/model"),
        ], now=NOW)
        self.assertEqual(strip(health), [
            {"provider": "alpha", "state": "green", "label": "alpha 1/1 ok"},
            {"provider": "zai", "state": "amber", "label": "zai 1/2 ok, 1 rate limit"},
        ])


if __name__ == "__main__":
    unittest.main()
