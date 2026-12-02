import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from finish_triage import job_key, parse_line, parse_notify, parse_verdict, triage

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


class JobKeyTests(unittest.TestCase):
    def test_strips_prefix_and_suffixes(self):
        self.assertEqual(job_key("ft-alf28-g2a"), "alf28-g2a")
        self.assertEqual(job_key("ft-nemovl-w3"), "nemovl-w3")
        self.assertEqual(job_key("ft-revc1-composer-w5"), "revc1-composer-w5")
        self.assertEqual(job_key("ft-x-grok"), "x")
        self.assertEqual(job_key("ft-y-hold-ready"), "y")
        self.assertEqual(job_key("ft-z-merged"), "z")
        self.assertEqual(job_key("ft-a-escalated-paid"), "a")
        self.assertEqual(job_key("ft-foo-composer-g2-hold-ready"), "foo")


class ParseTests(unittest.TestCase):
    def test_full_line(self):
        p = parse_line("2026-12-01 09:00:00 cc ft-alf28-g2a nemovl ok status=ok note=commits:3")
        self.assertEqual(p["source"], "cc")
        self.assertEqual(p["name"], "ft-alf28-g2a")
        self.assertEqual(p["path"], "nemovl")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["note"], "commits:3")

    def test_cursor_line_no_status(self):
        p = parse_line("2026-12-01 09:10:00 cursor grok-job abc status=ok")
        self.assertEqual(p["status"], "ok")
        self.assertIsNone(p["note"])

    def test_garbage_line(self):
        self.assertIsNone(parse_line("this is a garbage line with no format"))
        self.assertIsNone(parse_line("just some words"))


class NotifyTests(unittest.TestCase):
    def test_overage_and_uncommitted(self):
        n = parse_notify("- Status: ok\n- Uncommitted files: 3\n- Overage seen: yes\n")
        self.assertTrue(n["overage"])
        self.assertEqual(n["uncommitted"], 3)

    def test_none_is_safe(self):
        self.assertEqual(parse_notify(None), {"overage": False, "uncommitted": 0})


class VerdictTests(unittest.TestCase):
    def test_first_line_verdict(self):
        self.assertEqual(parse_verdict("PASS WITH NOTES: details\n"), "PASS WITH NOTES")
        self.assertEqual(parse_verdict("PASS\n"), "PASS")
        self.assertEqual(parse_verdict("FIX NEEDED: review it\n"), "FIX NEEDED")

    def test_verdict_prefix(self):
        self.assertEqual(parse_verdict("some text\nVERDICT: PASS\n"), "PASS")

    def test_none(self):
        self.assertIsNone(parse_verdict(None))
        self.assertIsNone(parse_verdict("random markdown without verdict"))


class TriageTests(unittest.TestCase):
    def L(self, line, notify=None, review=None, later=None):
        return triage(line, notify, review, later or [])

    def test_problem_failed_status(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=failed")
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "failed")

    def test_problem_maxturns_auto_continued_is_ok(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=maxturns note=auto-continued")
        self.assertEqual(r["level"], "OK")

    def test_problem_overage(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok",
                   notify="- Overage seen: yes\n")
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "overage")

    def test_problem_uncommitted_on_ended(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok",
                   notify="- Uncommitted files: 2\n")
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "uncommitted files")

    def test_problem_fix_needed_no_later_fix(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok",
                   review="FIX NEEDED: fix it")
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "review fix needed")

    def test_ok_hold_ready_log_only(self):
        r = self.L("2026-12-01 09:00:00 grok ft-x hold-ready status=hold_ready")
        self.assertEqual(r["level"], "OK")
        self.assertEqual(r["next"], "log-only")

    def test_ok_cursor_review_pass(self):
        r = self.L("2026-12-01 09:00:00 cursor grok-job abc status=ok",
                   review="PASS\n")
        self.assertEqual(r["level"], "OK")

    def test_ok_ok_with_later_gate(self):
        later = ["2026-12-01 09:05:00 cc ft-x nemovl ok status=ok"]
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok", later=later)
        self.assertEqual(r["level"], "OK")
        self.assertEqual(r["why"], "ok with later gate")

    def test_act_ok_no_gate(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok")
        self.assertEqual(r["level"], "ACT")
        self.assertEqual(r["next"], "launch gate")

    def test_act_incomplete_unverified_no_later(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=incomplete_unverified")
        self.assertEqual(r["level"], "ACT")
        self.assertEqual(r["next"], "check done rows")

    def test_ok_incomplete_unverified_false_alarm(self):
        later = ["2026-12-01 09:05:00 cc ft-x nemovl ok status=hold_ready"]
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=incomplete_unverified",
                   later=later)
        self.assertEqual(r["level"], "OK")
        self.assertEqual(r["why"], "false alarm: gate passed")

    def test_ok_incomplete_unverified_gate_pass(self):
        later = ["2026-12-01 09:05:00 cc ft-x nemovl ok status=ok"]
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=incomplete_unverified",
                   later=later)
        self.assertEqual(r["level"], "OK")

    def test_unknown_format_is_problem(self):
        r = self.L("this is a garbage line")
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "unparsed line")

    def test_incomplete_unverified_hold_ready_same_job(self):
        later = ["2026-12-01 09:05:00 cc ft-x-nemovl-a9 nemovl ok status=hold_ready"]
        r = self.L("2026-12-01 09:00:00 cc ft-x-nemovl-a9 nemovl ok status=incomplete_unverified",
                   later=later)
        self.assertEqual(r["level"], "OK")


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.join(FIX, "run_tmp")
        os.makedirs(self.tmp, exist_ok=True)

    def test_writes_outputs_and_advances_cursor(self):
        done_log = os.path.join(FIX, "done.log")
        cursor = os.path.join(self.tmp, "cursor")
        out = os.path.join(self.tmp, "out")
        with open(cursor, "w") as f:
            f.write("0")
        counts = __import__("finish_triage").run(
            done_log, FIX, FIX, cursor, out)
        self.assertIn("OK", counts)
        self.assertIn("ACT", counts)
        self.assertIn("PROBLEM", counts)
        self.assertTrue(os.path.exists(os.path.join(out, "counts.json")))
        self.assertTrue(os.path.exists(os.path.join(out, "triage.log")))
        with open(cursor) as f:
            self.assertNotEqual(f.read().strip(), "0")


class ScrubTests(unittest.TestCase):
    def test_secret_never_appears(self):
        secret = "sk-" + "aB1" * 14  # key-like text
        line = f"2026-12-01 09:00:00 cc ft-x nemovl ok status=ok note={secret}"
        r = triage(line, None, None, [])
        out = r["why"] + r["next"] + r["status"]
        self.assertNotIn(secret, out)
        self.assertNotIn("sk-", out)


if __name__ == "__main__":
    unittest.main()
