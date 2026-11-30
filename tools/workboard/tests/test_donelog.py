#!/usr/bin/env python3
"""
Unit tests for tools/workboard/donelog.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_donelog.py
"""

import sys
import os
import tempfile
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from donelog import parse_line, read_tail, latest_by_job, is_failure, BUILDER_LABELS


class TestParseLine(unittest.TestCase):
    def test_openclaw_ok(self):
        line = "2026-11-29 21:24:08 openclaw wb-b-read-endpoints-gemini /home/vdroners/claw-jobs/wb-b-read-endpoints-gemini.log status=ok"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["ts"], "2026-11-29 21:24:08")
        self.assertEqual(result["tool"], "openclaw")
        self.assertEqual(result["builder_label"], "OpenClaw")
        self.assertEqual(result["job"], "wb-b-read-endpoints-gemini")
        self.assertEqual(result["log"], "/home/vdroners/claw-jobs/wb-b-read-endpoints-gemini.log")
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["reason"])
        self.assertIsNone(result["attempts"])
        self.assertEqual(result["extra"], {})

    def test_grok_ok(self):
        line = "2026-11-29 19:51:29 grok ncsim-multi-a-infra-fix4 /home/vdroners/claude-jobs/20261129-1939-grok-ncsim-multi-a-infra-fix4.log status=ok"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["tool"], "grok")
        self.assertEqual(result["builder_label"], "SuperGrok")
        self.assertEqual(result["status"], "ok")

    def test_cursor_no_status(self):
        line = "2026-11-29 21:17:31 cursor revc1-composer-wb-a0-run-records /home/vdroners/claude-jobs/20261129-2114-cursor-revc1-composer-wb-a0-run-records.log"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["tool"], "cursor")
        self.assertEqual(result["builder_label"], "Cursor")
        self.assertIsNone(result["status"])
        self.assertIsNone(result["reason"])
        self.assertIsNone(result["attempts"])

    def test_cc_no_status(self):
        line = "2026-11-29 18:14:31 cc revc1-ncsim-multi-a-infra /home/vdroners/claude-jobs/20261129-1808-revc1-ncsim-multi-a-infra.log"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["tool"], "cc")
        self.assertEqual(result["builder_label"], "Claude")
        self.assertIsNone(result["status"])

    def test_requeued_with_reason_and_attempts(self):
        line = "2026-11-29 13:20:38 openclaw w5-fu-3-deck /home/vdroners/claw-jobs/w5-fu-3-deck.log status=requeued reason=rate_limited attempts=3"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["status"], "requeued")
        self.assertEqual(result["reason"], "rate_limited")
        self.assertEqual(result["attempts"], 3)

    def test_throttled_with_reason(self):
        line = "2026-11-30 01:30:00 openclaw wb-a1-scrub-zai /home/vdroners/claw-jobs/wb-a1-scrub-zai.log status=throttled reason=rate_limited"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["status"], "throttled")
        self.assertEqual(result["reason"], "rate_limited")
        self.assertIsNone(result["attempts"])

    def test_unknown_tool_fallback_label(self):
        line = "2026-11-29 21:24:08 unknowntool some-job /path/to.log status=ok"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["tool"], "unknowntool")
        self.assertEqual(result["builder_label"], "unknowntool")

    def test_extra_keys_preserved(self):
        line = "2026-11-29 21:24:08 openclaw job /path.log status=ok foo=bar baz=qux"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["extra"], {"foo": "bar", "baz": "qux"})

    def test_attempts_non_int_becomes_none(self):
        line = "2026-11-29 21:24:08 openclaw job /path.log status=requeued attempts=abc"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertIsNone(result["attempts"])

    def test_tokens_without_equals_ignored(self):
        line = "2026-11-29 21:24:08 openclaw job /path.log status=ok stray_token"
        result = parse_line(line)
        self.assertIsNotNone(result)
        self.assertEqual(result["extra"], {})

    def test_blank_line_returns_none(self):
        self.assertIsNone(parse_line(""))
        self.assertIsNone(parse_line("   "))
        self.assertIsNone(parse_line("\t\n"))

    def test_comment_line_returns_none(self):
        self.assertIsNone(parse_line("# this is a comment"))
        self.assertIsNone(parse_line("  # comment"))

    def test_too_few_fields_returns_none(self):
        self.assertIsNone(parse_line("2026-11-29 21:24:08 openclaw job"))
        self.assertIsNone(parse_line("2026-11-29 21:24:08 openclaw"))

    def test_bad_date_returns_none(self):
        line = "2026-13-40 99:99:99 openclaw job /path.log status=ok"
        self.assertIsNone(parse_line(line))

    def test_bad_time_returns_none(self):
        line = "2026-11-29 25:70:80 openclaw job /path.log status=ok"
        self.assertIsNone(parse_line(line))


class TestReadTail(unittest.TestCase):
    def test_read_tail_returns_last_max_lines(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "done.log")
            # Write 1500 lines
            with open(path, "w") as f:
                for i in range(1500):
                    f.write(f"2026-11-29 21:24:08 openclaw job-{i} /path.log status=ok\n")
            records = read_tail(path, max_lines=1000, max_bytes=262144)
            self.assertEqual(len(records), 1000)
            # Should be the last 1000 lines (500-1499)
            self.assertEqual(records[0]["job"], "job-500")
            self.assertEqual(records[-1]["job"], "job-1499")

    def test_max_bytes_cuts_first_partial_line(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "done.log")
            # Write lines that exceed max_bytes
            long_line = "2026-11-29 21:24:08 openclaw job /very/long/path/that/makes/the/line/much/longer/than/usual.log status=ok\n"
            with open(path, "w") as f:
                for i in range(100):
                    f.write(long_line)
            # Use small max_bytes to force partial line at start
            records = read_tail(path, max_lines=1000, max_bytes=200)
            # Should not have a partial first record
            for rec in records:
                self.assertEqual(rec["tool"], "openclaw")
                self.assertEqual(rec["job"], "job")
            # Record count should be less than total lines (first partial dropped)
            self.assertLess(len(records), 100)

    def test_max_bytes_no_newline_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "done.log")
            # 100 'Z' bytes + a complete line without newline
            suffix = "2026-11-29 21:24:08 openclaw ghost /path.log status=ok"
            prefix = "Z" * 100
            content = prefix + suffix
            with open(path, "w") as f:
                f.write(content)
            # max_bytes = len of suffix -> window contains no newline
            records = read_tail(path, max_lines=1000, max_bytes=len(suffix))
            self.assertEqual(records, [])

    def test_missing_file_returns_empty_list(self):
        records = read_tail("/nonexistent/path/done.log")
        self.assertEqual(records, [])

    def test_unreadable_file_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "done.log")
            with open(path, "w") as f:
                f.write("2026-11-29 21:24:08 openclaw job /path.log status=ok\n")
            os.chmod(path, 0o000)
            try:
                records = read_tail(path)
                self.assertEqual(records, [])
            finally:
                os.chmod(path, 0o644)

    def test_skips_invalid_lines(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "done.log")
            with open(path, "w") as f:
                f.write("# comment\n")
                f.write("\n")
                f.write("2026-11-29 21:24:08 openclaw job1 /path.log status=ok\n")
                f.write("bad line\n")
                f.write("2026-11-29 21:24:09 openclaw job2 /path.log status=failed\n")
            records = read_tail(path)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0]["job"], "job1")
            self.assertEqual(records[1]["job"], "job2")


class TestLatestByJob(unittest.TestCase):
    def test_keeps_last_record_per_job(self):
        records = [
            {"job": "job1", "ts": "2026-11-29 21:24:08", "status": "ok"},
            {"job": "job2", "ts": "2026-11-29 21:24:09", "status": "ok"},
            {"job": "job1", "ts": "2026-11-29 21:24:10", "status": "failed"},
        ]
        result = latest_by_job(records)
        self.assertEqual(len(result), 2)
        self.assertEqual(result["job1"]["status"], "failed")
        self.assertEqual(result["job2"]["status"], "ok")

    def test_empty_list_returns_empty_dict(self):
        self.assertEqual(latest_by_job([]), {})

    def test_job_none_not_included(self):
        records = [
            {"job": "job1", "ts": "2026-11-29 21:24:08"},
            {"job": None, "ts": "2026-11-29 21:24:09"},
        ]
        result = latest_by_job(records)
        self.assertEqual(len(result), 1)
        self.assertIn("job1", result)


class TestIsFailure(unittest.TestCase):
    def test_failure_statuses(self):
        failure_statuses = [
            "failed", "error", "maxturns",
            "aborted_denied_execs", "import_failed", "blocked-secret-scan", "throttled"
        ]
        for status in failure_statuses:
            rec = {"status": status}
            self.assertTrue(is_failure(rec), f"Expected {status} to be failure")

    def test_incomplete_statuses_are_failure(self):
        incomplete_statuses = ["incomplete", "incomplete_unverified", "incomplete_something"]
        for status in incomplete_statuses:
            rec = {"status": status}
            self.assertTrue(is_failure(rec), f"Expected {status} to be failure")

    def test_non_failure_statuses(self):
        non_failure = ["ok", "requeued", None, "unknown_status"]
        for status in non_failure:
            rec = {"status": status}
            self.assertFalse(is_failure(rec), f"Expected {status} to not be failure")

    def test_non_string_status_returns_false(self):
        # non-string status should not raise, should return False
        rec = {"status": 1}
        self.assertFalse(is_failure(rec))
        # Also test other non-string types
        rec = {"status": 3.14}
        self.assertFalse(is_failure(rec))
        rec = {"status": ["failed"]}
        self.assertFalse(is_failure(rec))


if __name__ == "__main__":
    unittest.main()