import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from finish_triage import (
    TriageInputError,
    job_key,
    main,
    parse_line,
    parse_notify,
    parse_verdict,
    run,
    triage,
)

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
        self.assertEqual(job_key("ft-foo-composer-g7"), "foo")
        self.assertEqual(job_key("ft-bar-nemovl-a3"), "bar")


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

    def test_real_log_path_parses(self):
        p = parse_line(
            "2026-12-01 09:00:00 cc ft-alf28-g2a-grok "
            "/home/vdroners/claude-jobs/ft-alf28-g2a-grok.log status=ok"
        )
        self.assertEqual(p["name"], "ft-alf28-g2a-grok")
        self.assertEqual(p["path"], "/home/vdroners/claude-jobs/ft-alf28-g2a-grok.log")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(job_key(p["name"]), "alf28-g2a")

    def test_unsafe_name_is_unparsed(self):
        line = "2026-12-01 10:00:00 cc ../../evil /tmp/x.log status=ok"
        self.assertIsNone(parse_line(line))
        r = triage(line, None, None, [])
        self.assertEqual(r["level"], "PROBLEM")
        self.assertEqual(r["why"], "unparsed line")
        self.assertEqual(r["job"], "")
        self.assertNotIn("evil", r["why"])

    def test_invalid_clock_is_unparsed(self):
        self.assertIsNone(parse_line(
            "2026-13-40 99:99:99 cc ft-x /tmp/x.log status=ok"))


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

    def test_act_cc_ok_with_stale_pass_review_no_later_lines(self):
        r = self.L("2026-12-01 09:00:00 cc ft-x nemovl ok status=ok",
                   review="PASS\n")
        self.assertEqual(r["level"], "ACT")
        self.assertEqual(r["next"], "launch gate")

    def test_act_grok_ok_with_stale_pass_with_notes_review(self):
        r = self.L("2026-12-01 09:00:00 grok ft-x abc status=ok",
                   review="PASS WITH NOTES\n")
        self.assertEqual(r["level"], "ACT")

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

    def test_every_problem_status(self):
        statuses = (
            "failed", "error", "error_during_execution", "maxturns",
            "timeout", "blocked_input", "needs_alfred", "gitleaks_blocked",
            "merge_test_failed", "merge_conflict", "builder_failed",
        )
        for status in statuses:
            line = f"2026-12-01 09:00:00 cc ft-p /tmp/p.log status={status}"
            result = self.L(line)
            self.assertEqual(result["level"], "PROBLEM", status)
            self.assertEqual(result["why"], status, status)
            self.assertEqual(result["next"], "review", status)

    def test_terminal_statuses_are_ok_not_act(self):
        for status in ("merged", "digest", "escalated_paid", "hold_ready"):
            line = (
                "2026-12-01 09:00:00 grok ft-term /tmp/t.log "
                f"status={status}"
            )
            result = self.L(line)
            self.assertEqual(result["level"], "OK", status)
            self.assertNotEqual(result["next"], "launch gate", status)

    def test_cursor_line_without_status_is_ok(self):
        line = (
            "2026-12-01 09:00:00 cursor ft-cursor-only "
            "/home/vdroners/claude-jobs/ft-cursor-only.log"
        )
        parsed = parse_line(line)
        self.assertIsNone(parsed["status"])
        result = self.L(line)
        self.assertEqual(result["level"], "OK")
        self.assertNotEqual(result["next"], "launch gate")

    def test_uncommitted_on_cursor_without_status_is_not_an_ended_builder(self):
        line = (
            "2026-12-01 09:00:00 cursor ft-cursor-only "
            "/home/vdroners/claude-jobs/ft-cursor-only.log"
        )
        result = self.L(line, notify="- Uncommitted files: 4\n")
        self.assertNotEqual(result["why"], "uncommitted files")
        self.assertNotEqual(result["level"], "PROBLEM")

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


def _planted_key() -> str:
    """sk- plus 40 random letters. Seeded so the plant is stable, not a real key."""
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rng = random.Random(28)
    body = "".join(rng.choice(alphabet) for _ in range(40))
    return "sk-" + body


class ScrubTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="finish-triage-scrub-")

    def _dirs(self):
        done = os.path.join(self.tmp, "done.log")
        cur = os.path.join(self.tmp, "cursor")
        out = os.path.join(self.tmp, "out")
        notify = os.path.join(self.tmp, "notify")
        reviews = os.path.join(self.tmp, "reviews")
        os.makedirs(notify)
        os.makedirs(reviews)
        with open(cur, "w") as handle:
            handle.write("0")
        return done, cur, out, notify, reviews

    def _out_text(self, out):
        parts = []
        for dirpath, dirnames, filenames in os.walk(out):
            for name in dirnames + filenames:
                self.assertNotIn("sk-", name)
            for name in filenames:
                with open(os.path.join(dirpath, name), encoding="utf-8") as handle:
                    parts.append(handle.read())
        return "\n".join(parts)

    def test_secret_status_never_in_run_files(self):
        secret = _planted_key()
        done, cur, out, notify, reviews = self._dirs()
        with open(done, "w") as handle:
            handle.write(
                "2026-12-01 11:00:00 cc ft-scrub-job /tmp/scrub.log "
                f"status={secret} note={secret}\n"
            )
        run(done, notify, reviews, cur, out)
        text = self._out_text(out)
        self.assertNotIn(secret, text)
        self.assertNotIn("sk-", text)
        self.assertIn("[MASKED]", text)
        with open(os.path.join(out, "scrub-job.md"), encoding="utf-8") as handle:
            md = handle.read()
        self.assertLessEqual(len(md.splitlines()), 5)
        self.assertNotIn(secret, md)

    def test_secret_job_name_is_not_a_filename(self):
        secret = _planted_key()
        done, cur, out, notify, reviews = self._dirs()
        with open(done, "w") as handle:
            handle.write(
                f"2026-12-01 11:05:00 cc {secret} /tmp/scrub.log status=ok "
                f"note={secret}\n"
            )
        run(done, notify, reviews, cur, out)
        self.assertFalse(os.path.exists(os.path.join(out, secret + ".md")))
        text = self._out_text(out)
        self.assertNotIn(secret, text)
        self.assertNotIn("sk-", text)
        self.assertTrue(os.path.exists(os.path.join(out, "redacted.md")))

    def test_dry_run_scrubs_and_writes_nothing(self):
        secret = _planted_key()
        done, cur, out, notify, reviews = self._dirs()
        with open(done, "w") as handle:
            handle.write(
                "2026-12-01 11:10:00 cc ft-dry /tmp/dry.log "
                f"status={secret} note={secret}\n"
            )
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run(done, notify, reviews, cur, out, dry_run=True)
        printed = buf.getvalue()
        self.assertNotIn(secret, printed)
        self.assertNotIn("sk-", printed)
        self.assertFalse(os.path.exists(os.path.join(out, "triage.log")))
        self.assertFalse(os.path.exists(os.path.join(out, "counts.json")))
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "0")

    def test_unsafe_name_does_not_escape_out_dir(self):
        done, cur, out, notify, reviews = self._dirs()
        with open(done, "w") as handle:
            handle.write("2026-12-01 10:00:00 cc ../../evil /tmp/x.log status=ok\n")
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts, {"OK": 0, "ACT": 0, "PROBLEM": 1})
        escaped = os.path.normpath(os.path.join(out, "..", "..", "evil.md"))
        sibling = os.path.normpath(os.path.join(out, "..", "evil.md"))
        self.assertFalse(os.path.exists(escaped))
        self.assertFalse(os.path.exists(sibling))
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("../", text)
        self.assertNotIn("evil", text)
        self.assertIn("PROBLEM unparsed", text)
        self.assertIn("unknown PT", text)

    def test_fix_needed_review_wins_over_pass(self):
        done, cur, out, notify, reviews = self._dirs()
        with open(done, "w") as handle:
            handle.write("2026-12-01 09:00:00 cc ft-multi /tmp/m.log status=ok\n")
        with open(os.path.join(reviews, "ft-multi.a.md"), "w") as handle:
            handle.write("PASS\n")
        with open(os.path.join(reviews, "ft-multi.b.md"), "w") as handle:
            handle.write("VERDICT: FIX NEEDED\n")
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["PROBLEM"], 1)
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            self.assertIn("review fix needed", handle.read())


class InputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="finish-triage-input-")

    def _paths(self):
        done = os.path.join(self.tmp, "done.log")
        cur = os.path.join(self.tmp, "cursor")
        out = os.path.join(self.tmp, "out")
        notify = os.path.join(self.tmp, "notify")
        reviews = os.path.join(self.tmp, "reviews")
        os.makedirs(notify)
        os.makedirs(reviews)
        with open(cur, "w", encoding="utf-8") as handle:
            handle.write("0")
        return done, cur, out, notify, reviews

    def test_truncated_last_line_and_later_completion(self):
        done, cur, out, notify, reviews = self._paths()
        first = (
            "2026-12-01 09:00:00 cc ft-trunc /tmp/t.log status=ok note=café\n"
        ).encode("utf-8")
        partial = (
            "2026-12-01 09:05:00 cc ft-trunc-b /tmp/b.log status=fai"
        ).encode("utf-8")
        with open(done, "wb") as handle:
            handle.write(first + partial)
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["ACT"], 1)
        self.assertEqual(counts["PROBLEM"], 0)
        self.assertEqual(counts["pending"], "truncated line")
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(int(handle.read().strip()), len(first))
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            first_log = handle.read()
        self.assertEqual(first_log.count("\n"), 1)
        self.assertIn("ACT trunc ok", first_log)
        self.assertNotIn("trunc-b", first_log)
        with open(done, "ab") as handle:
            handle.write(b"led\n")
        counts2 = run(done, notify, reviews, cur, out)
        self.assertNotIn("pending", counts2)
        self.assertEqual(counts2["PROBLEM"], 1)
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            full_log = handle.read()
        self.assertEqual(full_log.count("ACT trunc ok"), 1)
        self.assertIn("PROBLEM trunc-b failed", full_log)
        self.assertEqual(full_log.count("\n"), 2)
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(int(handle.read().strip()), os.path.getsize(done))

    def test_only_truncated_line_is_not_a_clean_zero(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write("2026-12-01 09:00:00 cc ft-only /tmp/o.log status=ok")
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["OK"], 0)
        self.assertEqual(counts["ACT"], 0)
        self.assertEqual(counts["PROBLEM"], 0)
        self.assertEqual(counts["pending"], "truncated line")
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "0")
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "")
        self.assertFalse(os.path.exists(os.path.join(out, "only.md")))
        with open(os.path.join(out, "counts.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pending"], "truncated line")

    def test_cursor_restart_does_not_duplicate(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-once /tmp/once.log status=merged\n"
            )
        first = run(done, notify, reviews, cur, out)
        self.assertEqual(first, {"OK": 1, "ACT": 0, "PROBLEM": 0})
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            log_text = handle.read()
        with open(cur, encoding="utf-8") as handle:
            cursor_text = handle.read()
        second = run(done, notify, reviews, cur, out)
        self.assertEqual(second, {"OK": 0, "ACT": 0, "PROBLEM": 0})
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), log_text)
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), cursor_text)
        self.assertEqual(log_text.count("\n"), 1)

    def test_missing_notify_is_not_claimed_clear(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-nonotify /tmp/n.log status=ok\n"
            )
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["ACT"], 1)
        with open(os.path.join(out, "nonotify.md"), encoding="utf-8") as handle:
            md = handle.read()
        self.assertIn("level: ACT", md)
        self.assertNotIn("level: OK", md)
        blob = md
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            blob += handle.read()
        self.assertNotIn("Uncommitted files: 0", blob)
        self.assertNotIn("Overage seen: no", blob)

    def test_long_note_is_not_copied(self):
        done, cur, out, notify, reviews = self._paths()
        tail = "UNIQUE_TAIL_XYZ"
        note = ("n" * 200) + tail
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-note /tmp/n.log "
                f"status=ok note={note}\n"
            )
        run(done, notify, reviews, cur, out)
        blob = ""
        for dirpath, _dirs, files in os.walk(out):
            for name in files:
                with open(os.path.join(dirpath, name), encoding="utf-8") as handle:
                    blob += handle.read()
        self.assertNotIn(tail, blob)
        self.assertNotIn("n" * 161, blob)

    def test_unreadable_notify_is_problem(self):
        done, cur, out, notify, reviews = self._paths()
        os.makedirs(os.path.join(notify, "ft-nounread.md"))
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-nounread /tmp/n.log status=ok\n"
            )
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["PROBLEM"], 1)
        self.assertEqual(counts["ACT"], 0)
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            self.assertIn("notify unreadable", handle.read())

    def test_unreadable_review_is_problem(self):
        done, cur, out, notify, reviews = self._paths()
        os.makedirs(os.path.join(reviews, "ft-revbad.1.md"))
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-revbad /tmp/r.log status=ok\n"
            )
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts["PROBLEM"], 1)
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            self.assertIn("review unreadable", handle.read())

    def test_bad_cursor_is_not_restarted(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-once /tmp/once.log status=ok\n"
            )
        with open(cur, "w", encoding="utf-8") as handle:
            handle.write("nope")
        with self.assertRaises(TriageInputError) as caught:
            run(done, notify, reviews, cur, out)
        self.assertEqual(caught.exception.why, "cursor unreadable")
        with open(cur, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "nope")
        self.assertFalse(os.path.exists(os.path.join(out, "triage.log")))
        self.assertFalse(os.path.exists(os.path.join(out, "counts.json")))

    def test_missing_done_log_exits_nonzero(self):
        _done, cur, out, notify, reviews = self._paths()
        missing = os.path.join(self.tmp, "missing.log")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = main([
                "--done-log", missing,
                "--notify-dir", notify,
                "--reviews-dir", reviews,
                "--cursor", cur,
                "--out-dir", out,
            ])
        self.assertEqual(rc, 1)
        self.assertIn("done log missing", err.getvalue())
        self.assertIn("PROBLEM", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(out, "counts.json")))

    def test_directory_done_log_is_unreadable(self):
        done, cur, out, notify, reviews = self._paths()
        os.makedirs(done)
        with self.assertRaises(TriageInputError) as caught:
            run(done, notify, reviews, cur, out)
        self.assertEqual(caught.exception.why, "done log unreadable")

    def test_fixture_overage_beats_pass_review(self):
        _done, cur, out, _notify, _reviews = self._paths()
        done = os.path.join(FIX, "real-done.log")
        notify = os.path.join(FIX, "notify")
        reviews = os.path.join(FIX, "reviews")
        counts = run(done, notify, reviews, cur, out)
        self.assertEqual(counts, {"OK": 5, "ACT": 0, "PROBLEM": 2})
        with open(os.path.join(out, "triage.log"), encoding="utf-8") as handle:
            log = handle.read()
        self.assertEqual(log.count("\n"), 7)
        self.assertIn("PROBLEM overage-sample ok", log)
        self.assertIn("overage", log)
        self.assertNotIn("cursor review PASS", log)
        self.assertIn("OK sample hold_ready", log)
        self.assertIn("log-only", log)
        self.assertIn("PROBLEM sample-lane timeout", log)
        self.assertIn("09:00:00 PT", log)
        for name in os.listdir(out):
            if not name.endswith(".md"):
                continue
            with open(os.path.join(out, name), encoding="utf-8") as handle:
                self.assertLessEqual(len(handle.read().splitlines()), 5)


if __name__ == "__main__":
    unittest.main()
