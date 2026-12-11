"""Tests for the free-lane finish-triage summarizer (ALF-28 G2b)."""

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
    _run_summarizer,
    _should_skip_summary,
    _scrub_for_summarizer,
    main,
    run,
    summarize,
)


def _planted_key() -> str:
    """sk- plus 40 random letters. Seeded so the plant is stable, not a real key."""
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rng = random.Random(28)
    body = "".join(rng.choice(alphabet) for _ in range(40))
    return "sk-" + body


class SummarizeFallbackTests(unittest.TestCase):
    """The pure-Python summarize() returns empty list by default (off)."""

    def test_empty_by_default(self):
        self.assertEqual(summarize("review text", "notify text", "OK"), [])
        self.assertEqual(summarize("review text", "notify text", "ACT"), [])
        self.assertEqual(summarize("review text", "notify text", "PROBLEM"), [])
        self.assertEqual(summarize(None, None, "OK"), [])


class ScrubForSummarizerTests(unittest.TestCase):
    """Input to summarizer is scrubbed and capped."""

    def test_cap_and_scrub(self):
        secret = _planted_key()
        text = f"Review with {secret} inside"
        out = _scrub_for_summarizer(text)
        self.assertNotIn(secret, out)
        self.assertNotIn("sk-", out)
        self.assertIn("[MASKED]", out)

    def test_none_returns_empty(self):
        self.assertEqual(_scrub_for_summarizer(None), "")
        self.assertEqual(_scrub_for_summarizer(""), "")

    def test_cap_at_8k(self):
        long_text = "x" * 10000
        out = _scrub_for_summarizer(long_text)
        self.assertLessEqual(len(out), 8000)


class ShouldSkipSummaryTests(unittest.TestCase):
    """Jobs with safety tags or OK-without-review skip the summarizer."""

    def test_safety_tag_skips(self):
        for tag in ("safety", "seat", "auth", "gateway", "migration", "arm", "flight"):
            job = f"ft-{tag}-something"
            self.assertTrue(_should_skip_summary(job, "ACT", "review"))
            self.assertTrue(_should_skip_summary(job, "PROBLEM", "review"))

    def test_safety_tag_case_insensitive(self):
        self.assertTrue(_should_skip_summary("ft-SAFETY-check", "ACT", "review"))
        self.assertTrue(_should_skip_summary("ft-SeAt-test", "ACT", "review"))

    def test_ok_no_review_skips(self):
        self.assertTrue(_should_skip_summary("ft-normal-job", "OK", None))
        self.assertTrue(_should_skip_summary("ft-normal-job", "OK", ""))

    def test_ok_with_review_runs(self):
        self.assertFalse(_should_skip_summary("ft-normal-job", "OK", "PASS\n"))
        self.assertFalse(_should_skip_summary("ft-normal-job", "OK", "some review"))

    def test_act_problem_always_runs(self):
        self.assertFalse(_should_skip_summary("ft-normal-job", "ACT", None))
        self.assertFalse(_should_skip_summary("ft-normal-job", "PROBLEM", None))
        self.assertFalse(_should_skip_summary("ft-normal-job", "ACT", "review"))
        self.assertFalse(_should_skip_summary("ft-normal-job", "PROBLEM", "review"))


class RunSummarizerTests(unittest.TestCase):
    """External summarizer command execution and output handling."""

    def _fixture_cmd(self):
        # A simple Python one-liner that echoes fixed bullets.
        return 'python3 -c \'import sys; data=sys.stdin.read(); print("- bullet one"); print("- bullet two"); print("- bullet three")\''

    def test_fixture_cmd_works(self):
        bullets = _run_summarizer(self._fixture_cmd(), "review", "notify", "ACT")
        self.assertEqual(len(bullets), 3)
        self.assertEqual(bullets[0], "bullet one")
        self.assertEqual(bullets[1], "bullet two")
        self.assertEqual(bullets[2], "bullet three")

    def test_max_three_bullets(self):
        # Use single quotes for Python -c to avoid shlex.split issues with nested quotes
        cmd = 'python3 -c \'import sys; [print("- bullet {}".format(i)) for i in range(10)]\''
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertEqual(len(bullets), 3)

    def test_non_bullet_lines_ignored(self):
        cmd = 'python3 -c \'import sys; print("not a bullet"); print("- real bullet"); print("also not")\''
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertEqual(bullets, ["real bullet"])

    def test_star_bullets_accepted(self):
        cmd = 'python3 -c \'print("* star bullet"); print("- dash bullet")\''
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertIn("star bullet", bullets)
        self.assertIn("dash bullet", bullets)

    def test_empty_command_returns_empty(self):
        self.assertEqual(_run_summarizer("", "review", "notify", "ACT"), [])

    def test_command_failure_returns_empty(self):
        cmd = "python3 -c \"import sys; sys.exit(1)\""
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertEqual(bullets, [])

    def test_input_scrubbed_and_capped(self):
        secret = _planted_key()
        review = f"Review with {secret}"
        notify = f"Notify with {secret}"
        # Command that prints the input it received
        cmd = "python3 -c \"import sys; print(sys.stdin.read())\""
        bullets = _run_summarizer(cmd, review, notify, "ACT")
        # The secret should not appear in output (it becomes a bullet)
        for bullet in bullets:
            self.assertNotIn(secret, bullet)
            self.assertNotIn("sk-", bullet)

    def test_output_scrubbed(self):
        secret = _planted_key()
        # Command that outputs a secret in a bullet
        cmd = f'python3 -c "print(\'- {secret}\')"'
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertEqual(len(bullets), 1)
        self.assertNotIn(secret, bullets[0])
        self.assertNotIn("sk-", bullets[0])
        self.assertIn("[MASKED]", bullets[0])

    def test_timeout_returns_empty(self):
        # Command that sleeps longer than the 10s timeout
        cmd = "python3 -c \"import time; time.sleep(15)\""
        bullets = _run_summarizer(cmd, "review", "notify", "ACT")
        self.assertEqual(bullets, [])


class IntegrationTests(unittest.TestCase):
    """Full run() integration with --summarize-cmd."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="finish-summarize-")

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

    def _fixture_cmd(self):
        return 'python3 -c \'import sys; data=sys.stdin.read(); print("- summary bullet one"); print("- summary bullet two")\''

    def test_summarizer_appends_to_md_file(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-test-job /tmp/test.log status=ok\n"
            )
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        self.assertEqual(counts["ACT"], 1)
        md_path = os.path.join(out, "test-job.md")
        self.assertTrue(os.path.exists(md_path))
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("free-lane summary, unverified:", content)
        self.assertIn("- summary bullet one", content)
        self.assertIn("- summary bullet two", content)

    def test_summarizer_capped_at_three_bullets(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-test-job /tmp/test.log status=ok\n"
            )
        cmd = 'python3 -c \'import sys; [print("- bullet {}".format(i)) for i in range(5)]\''
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "test-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        bullet_count = content.count("\n- bullet ")
        self.assertLessEqual(bullet_count, 3)

    def test_skipped_for_safety_tag(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-safety-check /tmp/test.log status=ok\n"
            )
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "safety-check.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertNotIn("free-lane summary", content)

    def test_skipped_for_ok_no_review(self):
        done, cur, out, notify, reviews = self._paths()
        # Use status=merged which gives level=OK (not ACT)
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-normal-job /tmp/test.log status=merged\n"
            )
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "normal-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertNotIn("free-lane summary", content)

    def test_runs_for_ok_with_review(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-normal-job /tmp/test.log status=ok\n"
            )
        with open(os.path.join(reviews, "ft-normal-job.1.md"), "w") as handle:
            handle.write("PASS\n")
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "normal-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("free-lane summary, unverified:", content)

    def test_runs_for_act(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-act-job /tmp/test.log status=incomplete_unverified\n"
            )
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "act-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("free-lane summary, unverified:", content)

    def test_runs_for_problem(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-problem-job /tmp/test.log status=failed\n"
            )
        cmd = self._fixture_cmd()
        counts = run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        md_path = os.path.join(out, "problem-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("free-lane summary, unverified:", content)

    def test_planted_key_never_in_output_files(self):
        secret = _planted_key()
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                f"2026-12-01 09:00:00 cc ft-scrub-job /tmp/test.log status={secret} note={secret}\n"
            )
        # Command that echoes input
        cmd = "python3 -c \"import sys; print(sys.stdin.read())\""
        run(done, notify, reviews, cur, out, summarize_cmd=cmd)
        # Check all output files
        for dirpath, _dirs, files in os.walk(out):
            for name in files:
                with open(os.path.join(dirpath, name), encoding="utf-8") as handle:
                    content = handle.read()
                self.assertNotIn(secret, content)
                self.assertNotIn("sk-", content)

    def test_dry_run_does_not_write_files(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-dry /tmp/test.log status=ok\n"
            )
        cmd = self._fixture_cmd()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run(done, notify, reviews, cur, out, dry_run=True, summarize_cmd=cmd)
        # No files should be created in out dir
        self.assertFalse(os.path.exists(os.path.join(out, "triage.log")))
        self.assertFalse(os.path.exists(os.path.join(out, "counts.json")))
        self.assertFalse(os.path.exists(os.path.join(out, "dry.md")))

    def test_cli_summarize_cmd_flag(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-cli-job /tmp/test.log status=ok\n"
            )
        cmd = self._fixture_cmd()
        rc = main([
            "--done-log", done,
            "--notify-dir", notify,
            "--reviews-dir", reviews,
            "--cursor", cur,
            "--out-dir", out,
            "--summarize-cmd", cmd,
        ])
        self.assertEqual(rc, 0)
        md_path = os.path.join(out, "cli-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("free-lane summary, unverified:", content)

    def test_default_off_leaves_deterministic_text_only(self):
        done, cur, out, notify, reviews = self._paths()
        with open(done, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-01 09:00:00 cc ft-default-job /tmp/test.log status=ok\n"
            )
        counts = run(done, notify, reviews, cur, out)  # no summarize_cmd
        md_path = os.path.join(out, "default-job.md")
        with open(md_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertNotIn("free-lane summary", content)
        # Should have exactly 5 lines (job, level, status, why, next)
        self.assertEqual(len(content.strip().splitlines()), 5)


if __name__ == "__main__":
    unittest.main()