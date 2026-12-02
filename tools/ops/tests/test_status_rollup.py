"""Fixture tests for the read-only status rollup."""
import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tools.ops.status_rollup import build_status, main, render_md

FIXTURES = Path(__file__).parent / "fixtures" / "status"
NOW = datetime(2026, 12, 1, 21, 0, tzinfo=timezone.utc)  # 13:00 PT


def load():
    inputs = json.loads((FIXTURES / "inputs.json").read_text(encoding="utf-8"))
    inputs["done_log"] = []
    from tools.workboard.donelog import parse_line
    for line in (FIXTURES / "done.log").read_text(encoding="utf-8").splitlines():
        row = parse_line(line)
        if row:
            inputs["done_log"].append(row)
    inputs["todo"] = (FIXTURES / "todo.md").read_text(encoding="utf-8")
    return inputs


class StatusRollupTest(unittest.TestCase):
    def test_all_sections_dedupe_and_pt_midnight(self):
        status = build_status(load(), NOW)
        markdown = render_md(status)
        for section in ("Updated", "Live versions", "Done today", "Cooking now",
                        "Waiting", "Problems", "Left to do", "Data ages"):
            self.assertIn("## " + section, markdown)
        self.assertIn("13:00:00 PT", markdown)
        done = status["done_today"]
        self.assertEqual(done["total"], 4)
        self.assertEqual(sum("dedup" in line for line in done["items"]), 1)
        self.assertTrue(any("dedup: shipped" in line for line in done["items"]))
        self.assertNotIn("yesterday", done["items"])
        self.assertTrue(any("00:00 PT" in line and "boundary" in line for line in done["items"]))
        self.assertEqual(status["waiting"]["hold_ready"]["groups"], {"a08in": 2})
        self.assertEqual(len(status["waiting"]["needs_sarge"]["items"]), 1)
        self.assertIn("a08in-broken", status["problems"]["items"][0])
        self.assertEqual(status["cooking"]["free_busy"], 1)

    def test_missing_inputs_are_unknown_not_zero(self):
        status = build_status({}, NOW)
        self.assertEqual(status["waiting"]["hold_ready"]["count"], None)
        self.assertIsNone(status["cooking"]["free_busy"])
        self.assertEqual(status["versions"]["state"], "unknown")
        markdown = render_md(status)
        self.assertIn("hold_ready: unknown (queue jobs missing)", markdown)
        self.assertIn("Free lanes: unknown (queue unavailable) busy", markdown)
        self.assertIn("board: unknown (not supplied)", markdown)

    def test_stale_ages_and_explicit_file_errors(self):
        status = build_status(load(), NOW)
        self.assertTrue(status["data_ages"]["versions"]["stale"])
        self.assertFalse(status["data_ages"]["board"]["stale"])
        status = build_status({"done_log": {"error": "FileNotFoundError: missing"}}, NOW)
        self.assertEqual(status["data_ages"]["done_log"]["state"], "unknown")
        self.assertIn("missing", status["data_ages"]["done_log"]["reason"])

    def test_done_limit_and_scrubbing(self):
        inputs = load()
        inputs["done_log"] = []
        for number in range(17):
            inputs["done_log"].append({"ts": "2026-12-01 12:%02d:00" % number,
                                       "job": "job-%02d" % number, "status": "merged"})
        status = build_status(inputs, NOW)
        self.assertEqual(len(status["done_today"]["items"]), 15)
        self.assertEqual(status["done_today"]["more"], 2)
        self.assertIn("and 2 more", render_md(status))
        self.assertNotIn("sk-Abcd1234efgh", json.dumps(status) + render_md(status))
        self.assertIn("[MASKED]", render_md(status))

    def test_atomic_cli_writes_and_dry_run(self):
        with tempfile.TemporaryDirectory(dir=FIXTURES.parent) as directory:
            out = Path(directory) / "out"
            out.mkdir()
            (out / "STATUS.md").write_text("old", encoding="utf-8")
            args = ["--board", str(FIXTURES / "board.json"), "--done-log", str(FIXTURES / "done.log"),
                    "--queue", str(FIXTURES / "queue.json"), "--todo", str(FIXTURES / "todo.md"),
                    "--versions", str(FIXTURES / "versions.json"), "--out-dir", str(out)]
            self.assertEqual(main(args), 0)
            self.assertIn("# Status", (out / "STATUS.md").read_text(encoding="utf-8"))
            self.assertIn("updated", json.loads((out / "status.json").read_text(encoding="utf-8")))
            self.assertEqual(list(out.glob("*.tmp")), [])
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(args + ["--dry-run"]), 0)
            self.assertIn("## Data ages", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
