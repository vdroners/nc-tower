#!/usr/bin/env python3
"""
Unit tests for tools/workboard/nowdoing.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_nowdoing.py
"""

import sys
import os
import unittest

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nowdoing import (
    from_claude_tool,
    from_grok,
    from_grok_marker,
    from_openclaw,
    now_doing,
)

WORKTREE = "/home/vdroners/claw-work/jobs/ft-wb-nowdoing-step-a1/repo"
FAKE_KEY = "sk-abcdefghijklmnopqrstuvwxyz0123456789ABCD"


class TestFromClaudeTool(unittest.TestCase):
    def test_read_inside_worktree_is_relative(self):
        out = from_claude_tool("Read", {"file_path": WORKTREE + "/tools/workboard/nowdoing.py"}, WORKTREE)
        self.assertEqual(out, "Reading tools/workboard/nowdoing.py")

    def test_read_outside_worktree_is_basename(self):
        out = from_claude_tool("Read", {"file_path": "/etc/hosts"}, WORKTREE)
        self.assertEqual(out, "Reading hosts")

    def test_edit_and_write(self):
        self.assertEqual(from_claude_tool("Edit", {"file_path": WORKTREE + "/AGENTS.md"}, WORKTREE), "Editing AGENTS.md")
        self.assertEqual(from_claude_tool("Write", {"path": WORKTREE + "/README.md"}, WORKTREE), "Editing README.md")

    def test_search_tools(self):
        self.assertEqual(from_claude_tool("Grep", {"pattern": "x"}, WORKTREE), "Searching code")
        self.assertEqual(from_claude_tool("Glob", {"pattern": "x"}, WORKTREE), "Searching code")

    def test_bash_allowlisted_first_word(self):
        self.assertEqual(from_claude_tool("Bash", {"command": "git status --short"}, WORKTREE), "Running git")
        self.assertEqual(from_claude_tool("Bash", {"command": "python3 -m unittest x"}, WORKTREE), "Running python3")

    def test_bash_not_allowlisted_is_anonymous(self):
        self.assertEqual(from_claude_tool("Bash", {"command": "rm -rf /tmp/x"}, WORKTREE), "Running a command")
        self.assertEqual(from_claude_tool("Bash", {"command": "curl https://x"}, WORKTREE), "Running a command")

    def test_unknown_tool_names_the_tool(self):
        self.assertEqual(from_claude_tool("WebFetch", {"url": "https://x"}, WORKTREE), "Running WebFetch")

    def test_missing_path_falls_back_to_generic(self):
        self.assertEqual(from_claude_tool("Read", {}, WORKTREE), "Reading code")
        self.assertEqual(from_claude_tool("Edit", {}, WORKTREE), "Editing code")

    def test_bad_inputs_return_none(self):
        self.assertIsNone(from_claude_tool(None, {}, WORKTREE))
        self.assertIsNone(from_claude_tool("  ", {}, WORKTREE))
        # a non-dict tool_input is still safe: it just has no usable path
        self.assertEqual(from_claude_tool("Read", None, WORKTREE), "Reading code")


class TestFromGrok(unittest.TestCase):
    def test_search_replace_is_editing(self):
        self.assertEqual(from_grok("search_replace", path=WORKTREE + "/AGENTS.md", worktree=WORKTREE), "Editing AGENTS.md")

    def test_grep_title(self):
        self.assertEqual(from_grok("grep", path="/etc/hosts", worktree=WORKTREE), "Searching code")

    def test_terminal_title_allowlisted(self):
        self.assertEqual(from_grok("run_terminal_command", command="make deploy"), "Running make")
        self.assertEqual(from_grok("run_terminal_command", command="sudo rm -rf /"), "Running a command")

    def test_unknown_title_names_the_tool(self):
        self.assertEqual(from_grok("some_other_tool"), "Running some_other_tool")
        self.assertIsNone(from_grok(None))

    def test_no_worktree_uses_basename(self):
        self.assertEqual(from_grok("search_replace", path="/var/tmp/foo.py", worktree=None), "Editing foo.py")


class TestGrokMarker(unittest.TestCase):
    def test_run_started(self):
        self.assertEqual(from_grok_marker("===== grokjob run 2 started 2026-11-30 09:00:00 ====="), "Run 2 started")
        self.assertEqual(from_grok_marker("===== grokjob run 2 ====="), "Run 2 started")

    def test_max_turns(self):
        self.assertEqual(from_grok_marker("===== grokjob: run ended status=maxturns; max turns ====="), "Max turns reached")

    def test_other_marker_is_none(self):
        self.assertIsNone(from_grok_marker("===== grokjob code index: kind=full ====="))
        self.assertIsNone(from_grok_marker("not a marker"))
        self.assertIsNone(from_grok_marker(""))


class TestFromOpenclaw(unittest.TestCase):
    def test_rate_limited(self):
        line = "RATE-LIMITED attempt 2: 429 Too Many Requests (openrouter); backing off 30s (waited 45 of 300 s)"
        self.assertEqual(from_openclaw(line), "Waiting on rate limit (45/300 s)")

    def test_provider_timeout(self):
        self.assertEqual(from_openclaw("provider_timeout: ETIMEDOUT"), "Provider timeout")
        self.assertEqual(from_openclaw("timed out waiting for model response"), "Provider timeout")

    def test_requeue_and_tests(self):
        self.assertEqual(from_openclaw("REQUEUED 1/3 at 2026-11-30T09:00:00"), "Requeued")
        self.assertEqual(from_openclaw("running unittest tools/workboard/tests/test_nowdoing.py"), "Running tests")
        self.assertEqual(from_openclaw("vitest run"), "Running tests")

    def test_unknown_line_is_none(self):
        self.assertIsNone(from_openclaw("some ordinary log line"))
        self.assertIsNone(from_openclaw(None))


class TestNowDoing(unittest.TestCase):
    def test_first_usable_candidate_wins(self):
        out = now_doing(["Reading tools/workboard/nowdoing.py", "Editing AGENTS.md"], "Fix the gate")
        self.assertEqual(out, "Reading tools/workboard/nowdoing.py")

    def test_falls_back_to_checklist_label(self):
        self.assertEqual(now_doing([None, ""], "Write nowdoing.py"), "Write nowdoing.py")

    def test_falls_back_to_no_detail(self):
        self.assertEqual(now_doing([], None), "Working (no detail)")

    def test_log_tail_does_not_publish_folded_credential_chunks(self):
        text = "Request Bearer SampleA1\nSampleB2\nSampleC3\nSampleD4"
        self.assertEqual(now_doing([], log_tail=text, activity="Queue activity"), "Queue activity")

    def test_cap_at_140(self):
        long_label = "Build the work board collector now doing template module " * 6
        out = now_doing([long_label])
        self.assertLessEqual(len(out), 140)
        self.assertTrue(out.endswith("…"))

    def test_planted_key_is_masked(self):
        out = now_doing(["Reading " + FAKE_KEY])
        self.assertNotIn("sk-", out)
        self.assertIn("[MASKED]", out)

    def test_drop_word_becomes_no_detail(self):
        self.assertEqual(now_doing(["cat password.txt"], "Reading hosts"), "Reading hosts")


if __name__ == "__main__":
    unittest.main()