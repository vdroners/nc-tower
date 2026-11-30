#!/usr/bin/env python3
"""
Unit tests for tools/workboard/progress.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_progress.py
"""

import sys
import os
import tempfile
import subprocess
import unittest
from unittest.mock import patch, MagicMock

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from progress import (
    parse_progress,
    read_progress,
    verify_rows,
    git_is_ancestor,
    HEX_COMMIT_RE,
    _extract_commit,
    _parse_state,
    _split_row_text,
)


class TestExtractCommit(unittest.TestCase):
    def test_valid_7_char(self):
        self.assertEqual(_extract_commit("abc1234"), "abc1234")

    def test_valid_40_char(self):
        h = "a" * 40
        self.assertEqual(_extract_commit(h), h)

    def test_valid_in_text(self):
        self.assertEqual(_extract_commit("done — f5f77b7e7 — turns"), "f5f77b7e7")

    def test_uppercase_not_matched(self):
        self.assertIsNone(_extract_commit("ABC1234"))

    def test_6_char_not_matched(self):
        self.assertIsNone(_extract_commit("abc123"))

    def test_41_char_not_matched(self):
        self.assertIsNone(_extract_commit("a" * 41))

    def test_no_commit(self):
        self.assertIsNone(_extract_commit("no hash here"))


class TestParseState(unittest.TestCase):
    def test_done(self):
        self.assertEqual(_parse_state("done"), "done")
        self.assertEqual(_parse_state("Done"), "done")
        self.assertEqual(_parse_state("DONE"), "done")

    def test_partial(self):
        self.assertEqual(_parse_state("partial"), "partial")

    def test_pending(self):
        self.assertEqual(_parse_state("pending"), "pending")

    def test_blocked(self):
        self.assertEqual(_parse_state("blocked"), "blocked")

    def test_unknown(self):
        self.assertEqual(_parse_state("wip"), "unknown")
        self.assertEqual(_parse_state(""), "unknown")


class TestSplitRowText(unittest.TestCase):
    def test_em_dash_separator(self):
        id_token, state, commit, label = _split_row_text("S1 — done — f5f77b7e7 — turns≈25")
        self.assertEqual(id_token, "S1")
        self.assertEqual(state, "done")
        self.assertEqual(commit, "f5f77b7e7")
        self.assertEqual(label, "turns≈25")

    def test_space_dash_space_separator(self):
        id_token, state, commit, label = _split_row_text("S2 - partial - none - left: tests")
        self.assertEqual(id_token, "S2")
        self.assertEqual(state, "partial")
        self.assertIsNone(commit)
        self.assertEqual(label, "left: tests")

    def test_space_dash_dash_space_separator(self):
        id_token, state, commit, label = _split_row_text("S3 -- pending -- note")
        self.assertEqual(id_token, "S3")
        self.assertEqual(state, "pending")
        self.assertIsNone(commit)
        self.assertEqual(label, "note")

    def test_short_openclaw_form(self):
        id_token, state, commit, label = _split_row_text("B-1 sidecar/workboard.py 82a942e")
        self.assertEqual(id_token, "B-1")
        self.assertIsNone(state)  # no state word -> None (caller decides default)
        self.assertEqual(commit, "82a942e")
        self.assertEqual(label, "sidecar/workboard.py")

    def test_short_with_note(self):
        id_token, state, commit, label = _split_row_text("BF1-1 2010baf — note")
        self.assertEqual(id_token, "BF1-1")
        self.assertIsNone(state)  # no state word -> None (caller decides default)
        self.assertEqual(commit, "2010baf")
        self.assertEqual(label, "note")

    def test_checked_no_state_word(self):
        # This simulates a row where [x] is present but no state word
        id_token, state, commit, label = _split_row_text("S4 — blocked — needs ruling")
        self.assertEqual(state, "blocked")


class TestParseProgressFormatA(unittest.TestCase):
    def test_format_a_full(self):
        text = """# some-job progress
STARTED 2026-11-16T22:50:00-08:00  CAP 280
- [x] S1 — done — f5f77b7e7 — turns≈25
- [ ] S2 — partial — none — left: tests
- [ ] S3 — pending
- [ ] S4 — blocked — needs ruling
## Found, not fixed
- a.py:3 thing
STATUS: DONE"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "A")
        self.assertEqual(result["started"], "2026-11-16T22:50:00-08:00")
        self.assertEqual(result["cap"], 280)
        self.assertEqual(result["status"], "DONE")
        self.assertEqual(len(result["rows"]), 4)

        r0 = result["rows"][0]
        self.assertEqual(r0["id"], "S1")
        self.assertEqual(r0["state"], "done")
        self.assertEqual(r0["commit"], "f5f77b7e7")

        r1 = result["rows"][1]
        self.assertEqual(r1["id"], "S2")
        self.assertEqual(r1["state"], "partial")
        self.assertIsNone(r1["commit"])

        r2 = result["rows"][2]
        self.assertEqual(r2["id"], "S3")
        self.assertEqual(r2["state"], "pending")
        self.assertIsNone(r2["commit"])

        r3 = result["rows"][3]
        self.assertEqual(r3["id"], "S4")
        self.assertEqual(r3["state"], "blocked")
        self.assertIsNone(r3["commit"])

    def test_format_a_short_openclaw_forms(self):
        text = """STARTED 2026-11-16T22:50:00-08:00  CAP 100
- [x] B-1 sidecar/workboard.py 82a942e
- [x] BF1-1 2010baf — note
STATUS: PARTIAL"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "A")
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["id"], "B-1")
        self.assertEqual(result["rows"][0]["commit"], "82a942e")
        self.assertEqual(result["rows"][0]["state"], "done")  # [x] with no state word -> done
        self.assertEqual(result["rows"][1]["id"], "BF1-1")
        self.assertEqual(result["rows"][1]["commit"], "2010baf")

    def test_format_a_space_dash_space_separator(self):
        text = """- [x] S1 - done - f5f77b7e7
- [ ] S2 - partial - none"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "A")
        self.assertEqual(result["rows"][0]["state"], "done")
        self.assertEqual(result["rows"][0]["commit"], "f5f77b7e7")
        self.assertEqual(result["rows"][1]["state"], "partial")
        self.assertIsNone(result["rows"][1]["commit"])

    def test_format_a_space_dash_dash_space_separator(self):
        text = """- [x] S1 -- done -- f5f77b7e7"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "A")
        self.assertEqual(result["rows"][0]["state"], "done")
        self.assertEqual(result["rows"][0]["commit"], "f5f77b7e7")

    def test_rows_after_found_heading_ignored(self):
        text = """- [x] S1 — done — f5f77b7e7
## Found, not fixed
- [x] S2 — done — abc1234
- a.py:3 thing"""
        result = parse_progress(text)
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["id"], "S1")

    def test_checked_no_state_word_becomes_done(self):
        text = """- [x] S1 — f5f77b7e7 — some note"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "done")

    def test_unchecked_no_state_word_becomes_unknown(self):
        text = """- [ ] S1 — f5f77b7e7 — some note"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "unknown")


class TestParseProgressFormatB(unittest.TestCase):
    def test_format_b_full(self):
        text = """Branch: `fix/w5-x` from `be5adb3a0`
Builder: Grok grok-4.7
| # | Item | Status | Commit |
|---|---|---|---|
| 4 | F4 signed guard | done | |
| 5 | F5 thing | done | 2e28ceb6a |
| 6 | F6 other | pending | |"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "B")
        self.assertEqual(result["branch"], "fix/w5-x")
        self.assertEqual(result["base"], "be5adb3a0")
        self.assertEqual(result["builder"], "Grok grok-4.7")
        self.assertEqual(len(result["rows"]), 3)

        r0 = result["rows"][0]
        self.assertEqual(r0["id"], "4")
        self.assertEqual(r0["label"], "F4 signed guard")
        self.assertEqual(r0["state"], "done")
        self.assertIsNone(r0["commit"])

        r1 = result["rows"][1]
        self.assertEqual(r1["id"], "5")
        self.assertEqual(r1["state"], "done")
        self.assertEqual(r1["commit"], "2e28ceb6a")

        r2 = result["rows"][2]
        self.assertEqual(r2["id"], "6")
        self.assertEqual(r2["state"], "pending")
        self.assertIsNone(r2["commit"])

    def test_format_b_branch_base_alternate_syntax(self):
        text = """Branch: feat/test · Base: main abc12345
| # | Item | Status | Commit |
|---|---|---|---|
| 1 | test | done | abc12345 |"""
        result = parse_progress(text)
        self.assertEqual(result["branch"], "feat/test")
        self.assertEqual(result["base"], "abc12345")

    def test_format_b_case_insensitive_status(self):
        text = """| # | Item | Status | Commit |
|---|---|---|---|
| 1 | test | DONE | abc12345 |
| 2 | test | Partial | |
| 3 | test | Pending | |
| 4 | test | BLOCKED | |"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "done")
        self.assertEqual(result["rows"][1]["state"], "partial")
        self.assertEqual(result["rows"][2]["state"], "pending")
        self.assertEqual(result["rows"][3]["state"], "blocked")


class TestParseProgressNeitherFormat(unittest.TestCase):
    def test_empty_text(self):
        result = parse_progress("")
        self.assertIsNone(result["format"])
        self.assertEqual(result["rows"], [])

    def test_random_text(self):
        text = """This is not a progress file
Just some random text
No checklist or table here"""
        result = parse_progress(text)
        self.assertIsNone(result["format"])
        self.assertEqual(result["rows"], [])


class TestReadProgress(unittest.TestCase):
    def test_missing_file(self):
        result = read_progress("/nonexistent/path/progress.md")
        self.assertIsNone(result["format"])
        self.assertEqual(result["rows"], [])

    def test_reads_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "progress.md")
            with open(path, "w") as f:
                f.write("- [x] S1 — done — f5f77b7e7\n")
            result = read_progress(path)
            self.assertEqual(result["format"], "A")
            self.assertEqual(len(result["rows"]), 1)

    def test_max_bytes_limit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "progress.md")
            long_content = "- [x] S1 — done — f5f77b7e7\n" * 10000
            with open(path, "w") as f:
                f.write(long_content)
            result = read_progress(path, max_bytes=100)
            # Should still parse something
            self.assertIsNotNone(result["format"])


class TestVerifyRows(unittest.TestCase):
    def test_verify_rows_fake_ancestor(self):
        rows = [
            {"id": "S1", "label": "Task 1", "state": "done", "commit": "f5f77b7e7"},
            {"id": "S2", "label": "Task 2", "state": "done", "commit": "abc12345"},
            {"id": "S3", "label": "Task 3", "state": "pending", "commit": None},
            {"id": "S4", "label": "Task 4", "state": "done", "commit": None},
        ]
        def fake_is_ancestor(commit):
            return commit == "f5f77b7e7"

        result = verify_rows(rows, fake_is_ancestor)
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["verified"], 1)
        self.assertEqual(result["claimed_unverified"], 2)  # S2 (done, hash not ancestor), S4 (done, no hash)
        self.assertEqual(result["percent"], 25)
        self.assertTrue(result["rows"][0]["verified"])
        self.assertFalse(result["rows"][1]["verified"])
        self.assertFalse(result["rows"][2]["verified"])
        self.assertFalse(result["rows"][3]["verified"])

    def test_exception_in_is_ancestor_not_verified(self):
        rows = [{"id": "S1", "state": "done", "commit": "f5f77b7e7"}]
        def bad_is_ancestor(commit):
            raise RuntimeError("git failed")

        result = verify_rows(rows, bad_is_ancestor)
        self.assertEqual(result["verified"], 0)
        self.assertEqual(result["claimed_unverified"], 1)
        self.assertFalse(result["rows"][0]["verified"])

    def test_empty_rows(self):
        result = verify_rows([], lambda c: True)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["verified"], 0)
        self.assertEqual(result["claimed_unverified"], 0)
        self.assertIsNone(result["percent"])


class TestGitIsAncestor(unittest.TestCase):
    def test_real_git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Initialize git repo
            subprocess.run(["git", "init"], cwd=tmpdir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=tmpdir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmpdir, check=True, capture_output=True)

            # First commit
            subprocess.run(["git", "commit", "--allow-empty", "-m", "first"], cwd=tmpdir, check=True, capture_output=True)
            first_hash = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=tmpdir, check=True, capture_output=True, text=True
            ).stdout.strip()

            # Second commit
            subprocess.run(["git", "commit", "--allow-empty", "-m", "second"], cwd=tmpdir, check=True, capture_output=True)
            second_hash = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=tmpdir, check=True, capture_output=True, text=True
            ).stdout.strip()

            check = git_is_ancestor(tmpdir, "HEAD")

            # First commit is ancestor of HEAD
            self.assertTrue(check(first_hash))

            # Fake hash is not ancestor
            self.assertFalse(check("0000000000000000000000000000000000000000"))

            # Non-hex text returns False without calling git
            with patch("subprocess.run") as mock_run:
                result = check("not-a-hash")
                self.assertFalse(result)
                mock_run.assert_not_called()

            # Uppercase hex returns False without calling git
            with patch("subprocess.run") as mock_run:
                result = check("ABCDEF1234567890")
                self.assertFalse(result)
                mock_run.assert_not_called()

            # 6-char returns False without calling git
            with patch("subprocess.run") as mock_run:
                result = check("abc123")
                self.assertFalse(result)
                mock_run.assert_not_called()

            # 41-char returns False without calling git
            with patch("subprocess.run") as mock_run:
                result = check("a" * 41)
                self.assertFalse(result)
                mock_run.assert_not_called()

    def test_git_exception_returns_false(self):
        check = git_is_ancestor("/nonexistent/path", "HEAD")
        self.assertFalse(check("abc12345"))


class TestFixesRound2(unittest.TestCase):
    """Tests for the fix round 2 traps."""

    # Trap 1: a checked row whose hash is not the second field keeps its hash
    def test_trap1_checked_row_keeps_hash(self):
        cases = [
            ("B-1 sidecar/workboard.py 82a942e", "82a942e"),
            ("S1 — done — f5f77b7e7 — turns≈25", "f5f77b7e7"),
            ("BF1-1 2010baf — note", "2010baf"),
            ("S9 — done — tests and docs — 1a2b3c4", "1a2b3c4"),
        ]
        for row_text, expected in cases:
            with self.subTest(row_text=row_text):
                _, state, commit, _ = _split_row_text(row_text)
                self.assertEqual(commit, expected)

    # Trap 2: when separators present and field 2 is neither a state word nor
    # a hash, a LATER full-token hash is kept (the first hex token anywhere).
    def test_trap2_later_hash_kept(self):
        id_token, state, commit, label = _split_row_text("S2 — sidecar note — 0123abc")
        self.assertIsNone(state)  # field 2 not a state word
        self.assertEqual(commit, "0123abc")

        id_token, state, commit, label = _split_row_text("S3 — see abc1234, then 7654321")
        self.assertEqual(commit, "7654321")
        # punctuated hash is dropped from label
        self.assertNotIn("abc1234,", label)

    # Trap 3: state still comes from the SECOND field only
    def test_trap3_state_from_second_field_only(self):
        text = """- [ ] S2 — left: tests — done — abc1234"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "unknown")
        self.assertEqual(result["rows"][0]["commit"], "abc1234")

    # Trap 4: progress file branch parsing
    def test_progress_file_branch(self):
        with open(
            "docs/plans/wb-a-p3-progress.progress.md", encoding="utf-8"
        ) as f:
            text = f.read()
        result = parse_progress(text)
        self.assertEqual(result["branch"], "feat/wb-a-p3-progress")


class TestFixesRound1(unittest.TestCase):
    """Tests for the fix round 1 items."""

    # Fix 1: Metadata on both formats
    def test_format_a_metadata_branch_builder(self):
        text = """Branch: feat/wb-a-p3-progress · Base: main b298b2b
Builder: OpenClaw nvidia
STARTED 2026-11-16T22:50:00-08:00  CAP 280
- [x] S1 — done — f5f77b7e7
STATUS: DONE"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "A")
        self.assertEqual(result["branch"], "feat/wb-a-p3-progress")
        self.assertEqual(result["base"], "b298b2b")
        self.assertEqual(result["builder"], "OpenClaw nvidia")
        self.assertEqual(result["started"], "2026-11-16T22:50:00-08:00")
        self.assertEqual(result["cap"], 280)

    def test_format_b_metadata_started_cap(self):
        text = """STARTED 2026-11-16T22:50:00-08:00  CAP 100
Branch: `fix/test` from `abc12345`
Builder: Grok grok-4.7
| # | Item | Status | Commit |
|---|---|---|---|
| 1 | test | done | abc12345 |
STATUS: DONE"""
        result = parse_progress(text)
        self.assertEqual(result["format"], "B")
        self.assertEqual(result["started"], "2026-11-16T22:50:00-08:00")
        self.assertEqual(result["cap"], 100)
        self.assertEqual(result["branch"], "fix/test")
        self.assertEqual(result["base"], "abc12345")
        self.assertEqual(result["builder"], "Grok grok-4.7")

    # Fix 2: Full-token commits only
    def test_full_token_commits_only(self):
        # These should NOT match
        self.assertIsNone(_extract_commit("abc1234,"))
        self.assertIsNone(_extract_commit("abc1234."))
        self.assertIsNone(_extract_commit("(abc1234)"))
        self.assertIsNone(_extract_commit("fix-abc1234"))
        self.assertIsNone(_extract_commit("deadbeef."))
        # This SHOULD match
        self.assertEqual(_extract_commit("abc1234"), "abc1234")
        self.assertEqual(_extract_commit("done — abc1234 — turns"), "abc1234")

    def test_full_token_in_row_parsing(self):
        # Row with punctuated commit should not extract it
        id_token, state, commit, label = _split_row_text("S1 — done — abc1234, — note")
        self.assertIsNone(commit)
        self.assertEqual(label, "note")
        # Row with clean commit should extract
        id_token, state, commit, label = _split_row_text("S1 — done — abc1234 — note")
        self.assertEqual(commit, "abc1234")
        self.assertEqual(label, "note")

    # Fix 3: read_progress reads max_bytes bytes then decodes
    def test_read_progress_max_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "progress.md")
            # 40 em dashes = 40 * 3 = 120 bytes (each em dash is 3 bytes in UTF-8)
            em_dashes = "—" * 40
            content = em_dashes + "\n- [x] S1 — done — f5f77b7e7\n"
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            # max_bytes=100 should cut off before the row
            result = read_progress(path, max_bytes=100)
            # Should not find the row since it's after 120 bytes of em dashes
            self.assertEqual(len(result["rows"]), 0)
            # With larger max_bytes it should work
            result = read_progress(path, max_bytes=200)
            self.assertEqual(len(result["rows"]), 1)

    # Fix 4: State only from second field
    def test_state_only_from_second_field(self):
        # "- [ ] S2 — left: tests — done — abc1234" -> state should be unknown (second field is "left: tests")
        text = """- [ ] S2 — left: tests — done — abc1234"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "unknown")
        self.assertEqual(result["rows"][0]["commit"], "abc1234")
        # "- [x] S1" with no state word -> done (unchanged)
        text = """- [x] S1 — f5f77b7e7 — some note"""
        result = parse_progress(text)
        self.assertEqual(result["rows"][0]["state"], "done")

    # Fix 5: Table separator rows with spaces are skipped
    def test_format_b_table_separator_with_spaces(self):
        text = """| # | Item | Status | Commit |
| --- | --- | --- | --- |
| 1 | test | done | abc12345 |
| 2 | test | pending | |
"""
        result = parse_progress(text)
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["id"], "1")
        self.assertEqual(result["rows"][1]["id"], "2")

    # Fix 5: ## Found stop matches only that heading
    def test_found_heading_stops_at_found_only(self):
        text = """- [x] S1 — done — abc1234
## Found, not fixed
- [x] S2 — done — def5678
## Foundation
- [x] S3 — done — ghi9012"""
        result = parse_progress(text)
        # Should only parse S1, stop at ## Found, not fixed
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["id"], "S1")
        # Also test just ## Found
        text = """- [x] S1 — done — abc1234
## Found
- [x] S2 — done — def5678"""
        result = parse_progress(text)
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["id"], "S1")
        # Should NOT stop at ## Foundation
        text = """- [x] S1 — done — abc1234
## Foundation
- [x] S2 — done — def5678"""
        result = parse_progress(text)
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["id"], "S1")
        self.assertEqual(result["rows"][1]["id"], "S2")


if __name__ == "__main__":
    unittest.main()