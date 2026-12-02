#!/usr/bin/env python3
"""Tests for tools/workboard/cost_cli.py.

Run from the repo root:

    python3 -m unittest tools/workboard/tests/test_cost_cli.py
"""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    PT = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - tzdata is present on this host
    PT = timezone(timedelta(hours=-8))

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cost_cli import DAY_S, LABEL, WEEK_S, parse_notify, rollup, route_of


def _pt_epoch(text):
    """Parse a PT-local 'YYYY-MM-DD HH:MM:SS' string, with or without ' PT'."""
    if not isinstance(text, str):
        return None
    raw = text.replace(" PT", "").strip()
    try:
        local = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return local.replace(tzinfo=PT).timestamp()


# Tuesday 2026-12-01 00:00 PT. Monday 2026-11-30 00:00 PT is the week start.
# 2026-12-01 00:30 PT is still 2026-12-01 08:30 UTC, and 2026-11-30 23:30 PT
# is 2026-12-01 07:30 UTC. A UTC date window would call both "today".
DAY_START = _pt_epoch("2026-12-01 00:00:00")
WEEK_START = _pt_epoch("2026-11-30 00:00:00")


def _notice(name, builder, when, status, turns=None, cost=None, extra=""):
    """One finish notice in the jobqueue / clawjob shape."""
    turns_text = "-" if turns is None else str(turns)
    lines = [
        "# %s finished (%s)" % (name, builder),
        "",
        "- When: %s" % when,
        "- Status: %s" % status,
        "- Worktree: /tmp/wt",
        "- Head: abc123 sample subject",
        "- Commits not on main: 1",
        "- Uncommitted files: 0",
        "- Turns: %s" % turns_text,
        "- 5-hour usage: -",
        "- Weekly usage: -",
        "- Overage seen: no",
    ]
    if cost is not None:
        lines.append("- CLI cost: $%s" % cost)
    if extra:
        lines.append(extra)
    lines.append("- Log: /tmp/sample.log")
    return "\n".join(lines) + "\n"


class ParseNotifyTest(unittest.TestCase):
    def test_cc_notice(self):
        text = _notice(
            "revc1-sample", "cc", "2026-12-01 08:15:00 PT", "success",
            turns=86, cost="5.28",
        )
        text = text.replace("- 5-hour usage: -", "- 5-hour usage: 0% -> 20%")
        text = text.replace("- Weekly usage: -", "- Weekly usage: 90% -> 92%")
        rec = parse_notify("revc1-sample", text)
        self.assertEqual(rec["name"], "revc1-sample")
        self.assertEqual(rec["builder"], "cc")
        self.assertEqual(rec["when_text"], "2026-12-01 08:15:00 PT")
        self.assertIn("PT", rec["when_text"])
        self.assertEqual(rec["status"], "success")
        self.assertEqual(rec["cost"], 5.28)
        self.assertEqual(rec["turns"], 86)

    def test_cursor_notice_turns_dash_and_no_cost(self):
        text = _notice(
            "ft-sample-composer-g1", "cursor",
            "2026-12-01 18:08:49 PT", "ended",
        )
        rec = parse_notify("ft-sample-composer-g1", text)
        self.assertEqual(rec["builder"], "cursor")
        self.assertEqual(rec["status"], "ended")
        self.assertIsNone(rec["turns"])
        self.assertIsNone(rec["cost"])

    def test_grok_notice(self):
        text = _notice(
            "ft-sample-grok", "grok", "2026-12-01 11:27:48 PT", "ok",
            turns=62, cost="4.55",
        )
        rec = parse_notify("ft-sample-grok", text)
        self.assertEqual(rec["builder"], "grok")
        self.assertEqual(rec["status"], "ok")
        self.assertEqual(rec["cost"], 4.55)
        self.assertEqual(rec["turns"], 62)
        self.assertTrue(rec["when_text"].endswith("PT"))

    def test_clawjob_notice_has_no_cost_or_turns(self):
        text = _notice(
            "ft-sample-laguna-a1", "clawjob",
            "2026-12-01 13:35:01 PT", "aborted_denied_execs",
            extra="- Builder: OpenClaw coder (clawjob)",
        )
        # Clawjob notices omit the Turns bullet entirely.
        text = text.replace("- Turns: -\n", "")
        rec = parse_notify("ft-sample-laguna-a1", text)
        self.assertEqual(rec["builder"], "clawjob")
        self.assertEqual(rec["status"], "aborted_denied_execs")
        self.assertIsNone(rec["cost"])
        self.assertIsNone(rec["turns"])

    def test_missing_cost_line_is_none_not_zero(self):
        text = _notice(
            "ft-sample-grok", "grok", "2026-12-01 11:00:00 PT", "ok",
            turns=10,
        )
        rec = parse_notify("ft-sample-grok", text)
        self.assertIsNone(rec["cost"])
        self.assertNotEqual(rec["cost"], 0)

    def test_reported_zero_is_a_cost(self):
        text = _notice(
            "ft-zero-grok", "grok", "2026-12-01 11:00:00 PT", "ok",
            turns=1, cost="0.00",
        )
        rec = parse_notify("ft-zero-grok", text)
        self.assertEqual(rec["cost"], 0.0)

    def test_turns_dash_is_none(self):
        text = _notice(
            "ft-sample-composer-g1", "cursor",
            "2026-12-01 18:08:49 PT", "ended", turns=None,
        )
        self.assertIn("- Turns: -", text)
        rec = parse_notify("ft-sample-composer-g1", text)
        self.assertIsNone(rec["turns"])

    def test_hold_ready_is_not_a_finish_notice(self):
        text = (
            "# ft-sample hold_ready\n\n"
            "- When: 2026-12-01 09:08:55 PT\n"
            "- Status: hold_ready\n"
        )
        self.assertIsNone(parse_notify("ft-sample", text))

    def test_chain_summary_is_not_a_finish_notice(self):
        text = (
            "# chain-sample (merge_test_done)\n\n"
            "- When: 2026-12-01 09:00:00 PT\n"
            "- Status: merged\n"
            "- CLI cost: $1.00\n"
        )
        self.assertIsNone(parse_notify("chain-sample", text))

    def test_name_mismatch_returns_none(self):
        text = _notice(
            "ft-sample-grok", "grok", "2026-12-01 11:00:00 PT", "ok",
            turns=3, cost="1.00",
        )
        self.assertIsNone(parse_notify("other-name", text))

    def test_unknown_builder_returns_none(self):
        text = "# sample finished (alfred)\n\n- When: 2026-12-01 11:00:00 PT\n"
        self.assertIsNone(parse_notify("sample", text))

    def test_empty_and_non_text(self):
        self.assertIsNone(parse_notify("sample", ""))
        self.assertIsNone(parse_notify("sample", None))
        self.assertIsNone(parse_notify("", "#  finished (cc)\n"))


class RouteOfTest(unittest.TestCase):
    def _rec(self, name, builder):
        return {"name": name, "builder": builder}

    def test_clawjob_is_free_even_when_the_name_looks_like_grok(self):
        self.assertEqual(route_of(self._rec("ft-sample-grok", "clawjob")), "free")
        self.assertEqual(route_of(self._rec("ft-sample-laguna-a1", "clawjob")), "free")

    def test_grok_rescue_ft_job_and_a08in(self):
        self.assertEqual(route_of(self._rec("ft-alf28-tucost-grok", "grok")), "rescue")
        self.assertEqual(route_of(self._rec("ft-a08in-03-grok", "grok")), "rescue")
        self.assertEqual(route_of(self._rec("ft-a08in-12-rebase-grok", "grok")), "rescue")

    def test_a08in_without_ft_job_grok_is_not_rescue(self):
        self.assertEqual(route_of(self._rec("a08in-notes", "grok")), "other")

    def test_grok_merge_beats_rescue_pattern(self):
        self.assertEqual(
            route_of(self._rec("ft-gcs-gca-fu-merge-grok", "grok")), "merge"
        )
        self.assertEqual(route_of(self._rec("notes-merge", "grok")), "merge")

    def test_grok_review_prefix(self):
        self.assertEqual(route_of(self._rec("revc2-grok-sample", "grok")), "review")

    def test_cursor_gate(self):
        self.assertEqual(
            route_of(self._rec("ft-sample-composer-g1", "cursor")), "gate"
        )
        self.assertEqual(route_of(self._rec("revc1-sample", "cursor")), "gate")
        self.assertEqual(route_of(self._rec("ft-sample-cursor", "cursor")), "other")

    def test_cc_is_claude_even_for_rev_or_merge_names(self):
        self.assertEqual(route_of(self._rec("revc1-sample", "cc")), "claude")
        self.assertEqual(route_of(self._rec("ft-sample-merge", "cc")), "claude")

    def test_other(self):
        self.assertEqual(route_of(self._rec("plain-job", "grok")), "other")
        self.assertEqual(route_of(None), "other")
        self.assertEqual(route_of({"name": "ft-sample-grok"}), "other")


class RollupTest(unittest.TestCase):
    def _rec(self, name, builder, when, cost, status="ok"):
        text = _notice(name, builder, when, status, turns=4, cost=None if cost is None else cost)
        if cost is None:
            # _notice omits the cost line when cost is None. Confirm that.
            self.assertNotIn("CLI cost", text)
        return parse_notify(name, text)

    def test_day_and_week_windows_are_pacific(self):
        records = [
            # 00:30 PT Tuesday: today and week. UTC date is also the 1st.
            self._rec("ft-today-grok", "grok", "2026-12-01 00:30:00 PT", "2.50"),
            # 23:30 PT Monday: week only. UTC date is already 2026-12-01.
            self._rec("ft-monday-laguna-a1", "clawjob", "2026-11-30 23:30:00 PT", None),
            # Before the week. Not counted.
            self._rec("ft-old-grok", "grok", "2026-11-29 12:00:00 PT", "9.00"),
            # Next PT midnight is not today, and it is still this week.
            self._rec(
                "ft-nextday-composer-g1", "cursor", "2026-12-02 00:00:00 PT", "3.00"
            ),
            # Exactly the end of the week window (Monday 00:00 PT + 7 days).
            self._rec("ft-nextweek-grok", "grok", "2026-12-07 00:00:00 PT", "8.00"),
            # Reported zero is costed, not uncosted.
            self._rec("ft-zero-grok", "grok", "2026-12-01 09:00:00 PT", "0.00"),
            # cc inside today.
            self._rec("revc1-sample", "cc", "2026-12-01 08:15:00 PT", "1.25"),
        ]
        grades = [
            {"step": "build", "lane": "kimi", "wall_s": "100", "ts": "2026-12-01 09:30:00"},
            # Free-tier gate wall stays on free, not on the Composer gate route.
            {"step": "gate", "lane": "kimi", "wall_s": 40, "ts": "2026-12-01 09:40:00"},
            {"step": "paid", "lane": "grok", "wall_s": 200, "ts": "2026-11-30 12:00:00"},
            {"step": "paid_gate", "lane": "composer", "wall_s": 50, "ts": "2026-12-01 10:00:00"},
            # Cursor paid fallback and merge rows are not free/rescue/gate wall.
            {"step": "paid", "lane": "cursor", "wall_s": 999, "ts": "2026-12-01 10:00:00"},
            {"step": "merge", "lane": "", "wall_s": 999, "ts": "2026-12-01 10:00:00"},
            # Blank wall is unknown, not zero added on top of a real figure.
            {"step": "build", "lane": "laguna", "wall_s": "", "ts": "2026-12-01 10:05:00"},
            # Outside the week.
            {"step": "build", "lane": "kimi", "wall_s": 500, "ts": "2026-11-29 12:00:00"},
        ]
        out = rollup(records, grades, DAY_START, WEEK_START, _pt_epoch)
        self.assertEqual(out["label"], LABEL)
        routes = out["routes"]

        free = routes["free"]
        self.assertEqual(free["today"]["runs"], 0)
        self.assertEqual(free["today"]["wall_s"], 140)
        self.assertEqual(free["week"]["runs"], 1)
        self.assertEqual(free["week"]["costed_runs"], 0)
        self.assertEqual(free["week"]["cost"], 0.0)
        self.assertEqual(free["week"]["wall_s"], 140)

        rescue = routes["rescue"]
        self.assertEqual(rescue["today"]["runs"], 2)
        self.assertEqual(rescue["today"]["costed_runs"], 2)
        self.assertAlmostEqual(rescue["today"]["cost"], 2.50)
        self.assertEqual(rescue["today"]["wall_s"], 0)
        self.assertEqual(rescue["week"]["runs"], 2)
        self.assertAlmostEqual(rescue["week"]["cost"], 2.50)
        self.assertEqual(rescue["week"]["wall_s"], 200)

        gate = routes["gate"]
        self.assertEqual(gate["today"]["runs"], 0)
        self.assertEqual(gate["today"]["wall_s"], 50)
        self.assertEqual(gate["week"]["runs"], 1)
        self.assertEqual(gate["week"]["costed_runs"], 1)
        self.assertAlmostEqual(gate["week"]["cost"], 3.00)
        self.assertEqual(gate["week"]["wall_s"], 50)

        claude = routes["claude"]
        self.assertEqual(claude["today"]["runs"], 1)
        self.assertEqual(claude["today"]["costed_runs"], 1)
        self.assertAlmostEqual(claude["today"]["cost"], 1.25)
        self.assertEqual(claude["today"]["wall_s"], 0)
        self.assertEqual(claude["week"]["runs"], 1)
        self.assertAlmostEqual(claude["week"]["cost"], 1.25)

        self.assertNotIn("merge", routes)
        self.assertNotIn("review", routes)
        self.assertNotIn("other", routes)

        # Monday clawjob only. The old $9 and next-week $8 are outside.
        # The $0.00 rescue run is costed, so it is not uncosted.
        self.assertEqual(out["uncosted_runs"], 1)

    def test_uncosted_run_in_both_windows_counts_once_and_not_as_zero_dollars(self):
        records = [
            self._rec("ft-sample-laguna-a1", "clawjob", "2026-12-01 13:35:01 PT", None),
            self._rec("ft-sample-grok", "grok", "2026-12-01 11:00:00 PT", "1.00"),
        ]
        out = rollup(records, [], DAY_START, WEEK_START, _pt_epoch)
        free = out["routes"]["free"]
        self.assertEqual(free["today"]["runs"], 1)
        self.assertEqual(free["today"]["costed_runs"], 0)
        self.assertEqual(free["today"]["cost"], 0.0)
        self.assertEqual(free["week"]["runs"], 1)
        self.assertEqual(free["week"]["costed_runs"], 0)
        self.assertEqual(out["uncosted_runs"], 1)
        rescue = out["routes"]["rescue"]
        self.assertEqual(rescue["today"]["costed_runs"], 1)
        self.assertAlmostEqual(rescue["today"]["cost"], 1.0)

    def test_undated_notice_is_not_placed_in_a_window(self):
        rec = parse_notify(
            "ft-sample-grok",
            "# ft-sample-grok finished (grok)\n\n- Status: ok\n- CLI cost: $1.00\n",
        )
        self.assertEqual(rec["when_text"], "")
        self.assertEqual(rec["cost"], 1.0)
        out = rollup([rec], [], DAY_START, WEEK_START, _pt_epoch)
        self.assertEqual(out["routes"], {})
        self.assertEqual(out["uncosted_runs"], 0)
        self.assertEqual(out["label"], LABEL)

    def test_exact_day_start_is_inside_and_next_midnight_is_not(self):
        inside = self._rec("ft-edge-grok", "grok", "2026-12-01 00:00:00 PT", "1.00")
        outside = self._rec("ft-next-grok", "grok", "2026-12-02 00:00:00 PT", "4.00")
        out = rollup([inside, outside], [], DAY_START, WEEK_START, _pt_epoch)
        rescue = out["routes"]["rescue"]
        self.assertEqual(rescue["today"]["runs"], 1)
        self.assertAlmostEqual(rescue["today"]["cost"], 1.0)
        self.assertEqual(rescue["week"]["runs"], 2)
        self.assertAlmostEqual(rescue["week"]["cost"], 5.0)
        self.assertEqual(DAY_START + DAY_S, _pt_epoch("2026-12-02 00:00:00"))
        self.assertEqual(WEEK_START + WEEK_S, _pt_epoch("2026-12-07 00:00:00"))

    def test_empty_input_has_no_invented_routes(self):
        out = rollup([], [], DAY_START, WEEK_START, _pt_epoch)
        self.assertEqual(out["routes"], {})
        self.assertEqual(out["uncosted_runs"], 0)
        self.assertEqual(out["label"], LABEL)

    def test_missing_window_start_is_not_epoch_zero(self):
        rec = self._rec("ft-sample-grok", "grok", "2026-12-01 01:00:00 PT", "1.00")
        # No day start: the run is not called "today". The week start is
        # still a real window, so the week figure is kept.
        week_only = rollup([rec], [], None, WEEK_START, _pt_epoch)
        rescue = week_only["routes"]["rescue"]
        self.assertEqual(rescue["today"]["runs"], 0)
        self.assertEqual(rescue["week"]["runs"], 1)
        self.assertAlmostEqual(rescue["week"]["cost"], 1.0)
        # No converter and no starts: nothing is bucketed as $0.
        self.assertEqual(rollup([rec], [], DAY_START, WEEK_START, None)["routes"], {})
        self.assertEqual(rollup([rec], [], None, None, _pt_epoch)["routes"], {})
        self.assertEqual(rollup([rec], [], None, None, _pt_epoch)["label"], LABEL)

    def test_merge_notice_has_cost_and_no_grade_wall(self):
        rec = self._rec(
            "ft-gcs-gca-fu-merge-grok", "grok", "2026-12-01 11:27:48 PT", "4.55"
        )
        grades = [
            {"step": "merge", "lane": "", "wall_s": 80, "ts": "2026-12-01 11:30:00"},
        ]
        out = rollup([rec], grades, DAY_START, WEEK_START, _pt_epoch)
        merge = out["routes"]["merge"]
        self.assertEqual(merge["today"]["runs"], 1)
        self.assertAlmostEqual(merge["today"]["cost"], 4.55)
        self.assertEqual(merge["today"]["wall_s"], 0)
        self.assertEqual(merge["week"]["wall_s"], 0)
        self.assertEqual(out["uncosted_runs"], 0)


if __name__ == "__main__":
    unittest.main()
