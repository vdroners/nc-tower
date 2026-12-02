import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from finish_triage import job_key, parse_line, parse_notify, parse_verdict, run, triage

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
        # Leave the directory in place (trap 33: do not delete /tmp trees).
        self.tmp = tempfile.mkdtemp(prefix="finish-triage-")

    def _run(self, log_text, notify_dir=None, reviews_dir=None, cursor="0"):
        done = os.path.join(self.tmp, "done.log")
        with open(done, "w") as f:
            f.write(log_text)
        cur = os.path.join(self.tmp, "cursor")
        with open(cur, "w") as f:
            f.write(cursor)
        out = os.path.join(self.tmp, "out")
        nd = notify_dir or os.path.join(self.tmp, "notify")
        rd = reviews_dir or os.path.join(self.tmp, "reviews")
        os.makedirs(nd, exist_ok=True)
        os.makedirs(rd, exist_ok=True)
        counts = run(done, nd, rd, cur, out)
        return counts, cur, out

    def test_writes_outputs_and_advances_cursor(self):
        done_log = os.path.join(FIX, "done.log")
        cursor = os.path.join(self.tmp, "cursor")
        out = os.path.join(self.tmp, "out")
        notify = os.path.join(self.tmp, "notify")
        reviews = os.path.join(self.tmp, "reviews")
        os.makedirs(notify)
        os.makedirs(reviews)
        with open(cursor, "w") as f:
            f.write("0")
        counts = run(done_log, notify, reviews, cursor, out)
        self.assertEqual(counts, {"OK": 4, "ACT": 6, "PROBLEM": 2})
        self.assertTrue(os.path.exists(os.path.join(out, "counts.json")))
        with open(os.path.join(out, "counts.json")) as f:
            self.assertEqual(json.load(f), counts)
        with open(os.path.join(out, "triage.log")) as f:
            log = f.read()
        self.assertEqual(log.count("\n"), 12)
        self.assertIn("ACT alf28-g2a ok", log)
        self.assertIn("PROBLEM nemovl-w3 failed", log)
        self.assertIn("launch gate", log)
        with open(cursor) as f:
            self.assertEqual(f.read().strip(), str(os.path.getsize(done_log)))

    def test_run_ok_without_later_gate_is_act(self):
        # The row must not count itself as the later gate.
        log = "2026-12-01 09:00:00 cc ft-solo-job /tmp/solo.log status=ok\n"
        counts, _cur, out = self._run(log)
        self.assertEqual(counts, {"OK": 0, "ACT": 1, "PROBLEM": 0})
        with open(os.path.join(out, "solo-job.md")) as f:
            md = f.read()
        self.assertLessEqual(len(md.splitlines()), 5)
        self.assertIn("level: ACT", md)
        self.assertIn("next: launch gate", md)

    def test_run_fix_needed_does_not_treat_self_as_later(self):
        # A FIX NEEDED review stays PROBLEM when no later line exists.
        log = "2026-12-01 09:00:00 cc ft-needs-fix /tmp/needs-fix.log status=ok\n"
        reviews = os.path.join(self.tmp, "reviews")
        os.makedirs(reviews)
        with open(os.path.join(reviews, "ft-needs-fix.1.md"), "w") as f:
            f.write("VERDICT: FIX NEEDED\n")
        counts, _cur, out = self._run(log, reviews_dir=reviews)
        self.assertEqual(counts["PROBLEM"], 1)
        with open(os.path.join(out, "triage.log")) as f:
            log_out = f.read()
        self.assertIn("PROBLEM needs-fix ok", log_out)
        self.assertIn("review fix needed", log_out)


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
