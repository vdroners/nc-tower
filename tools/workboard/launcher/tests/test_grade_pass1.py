# -*- coding: utf-8 -*-
"""
Unit tests for grade_pass1.py
Uses temporary git repositories for testing.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

import grade_pass1


class TempGitRepo:
    """Helper to create and manage a temporary git repository."""
    
    def __init__(self):
        self.path = Path(tempfile.mkdtemp(prefix="grade_test_"))
        self._init_repo()
    
    def _init_repo(self):
        """Initialize repo with main branch and initial commit."""
        self._git("init", "-b", "main")
        self._git("config", "user.name", "t")
        self._git("config", "user.email", "t@t")
        (self.path / "README.md").write_text("# Test Repo\n")
        self._git("add", "README.md")
        self._git("commit", "-m", "Initial commit")
    
    def _git(self, *args):
        """Run git command in the temp repo."""
        result = subprocess.run(
            ["git", "-C", str(self.path)] + list(args),
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr}")
        return result
    
    def commit(self, message: str, file: str = None, content: str = None):
        """Create a commit, optionally adding/modifying a file."""
        if file and content is not None:
            (self.path / file).write_text(content)
            self._git("add", file)
        self._git("commit", "-m", message)
    
    def create_branch(self, branch: str):
        """Create and checkout a new branch."""
        self._git("checkout", "-b", branch)
    
    def checkout(self, branch: str):
        """Checkout existing branch."""
        self._git("checkout", branch)
    
    def get_hash(self, ref: str = "HEAD", short: bool = True) -> str:
        """Get commit hash for ref."""
        args = ["rev-parse"]
        if short:
            args.append("--short")
        args.append(ref)
        result = self._git(*args)
        return result.stdout.strip()
    
    def cleanup(self):
        """Remove the temporary directory."""
        shutil.rmtree(self.path, ignore_errors=True)


class TestCommitsNotOnMain(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_branch_with_two_commits(self):
        """Branch with 2 commits -> both listed, newest first."""
        self.repo.create_branch("feature")
        self.repo.commit("Second commit", "file2.txt", "content2")
        hash2 = self.repo.get_hash()
        self.repo.commit("First commit", "file1.txt", "content1")
        hash1 = self.repo.get_hash()
        self.repo.checkout("main")
        
        commits = grade_pass1.commits_not_on_main(str(self.repo.path), "feature", "main")
        self.assertEqual(len(commits), 2)
        self.assertEqual(commits[0], hash1)
        self.assertEqual(commits[1], hash2)
    
    def test_branch_equals_main(self):
        """Branch == main -> no commits."""
        commits = grade_pass1.commits_not_on_main(str(self.repo.path), "main", "main")
        self.assertEqual(commits, [])


class TestUncommitted(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_untracked_file(self):
        """An untracked file -> uncommitted list contains it."""
        (self.repo.path / "untracked.txt").write_text("untracked")
        uncommitted = grade_pass1.uncommitted(str(self.repo.path))
        self.assertIn("untracked.txt", uncommitted)
    
    def test_modified_file(self):
        """A modified tracked file -> uncommitted list contains it."""
        self.repo.commit("Add file", "tracked.txt", "original")
        (self.repo.path / "tracked.txt").write_text("modified")
        uncommitted = grade_pass1.uncommitted(str(self.repo.path))
        self.assertIn("tracked.txt", uncommitted)


class TestChangedFiles(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_changed_files_between_branches(self):
        """Get files changed between base and branch."""
        self.repo.create_branch("feature")
        self.repo.commit("Add feature file", "feature.txt", "feature content")
        self.repo.checkout("main")
        
        changed = grade_pass1.changed_files(str(self.repo.path), "main", "feature")
        self.assertIn("feature.txt", changed)


class TestScopeCheck(unittest.TestCase):
    def test_exact_match(self):
        """Exact path match passes."""
        result = grade_pass1.scope_check(["src/main.py"], ["src/main.py"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["outside"], [])
    
    def test_glob_match(self):
        """Glob pattern match passes."""
        result = grade_pass1.scope_check(["src/utils/helper.py"], ["src/**/*.py"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["outside"], [])
    
    def test_outside_scope(self):
        """File not matching any pattern -> outside scope."""
        result = grade_pass1.scope_check(["src/main.py", "docs/readme.md"], ["src/**/*.py"])
        self.assertFalse(result["ok"])
        self.assertIn("docs/readme.md", result["outside"])


class TestDoneRows(unittest.TestCase):
    def test_checkbox_rows(self):
        """Extract - [x] rows with hashes."""
        text = """# Progress
- [x] Done task abc1234
- [ ] Not done task
- [x] Another done def567890 and more text
## Found, not fixed
- something"""
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["label"], "Done task abc1234")
        self.assertEqual(rows[0]["hashes"], ["abc1234"])
        self.assertEqual(rows[1]["hashes"], ["def567890"])
    
    def test_table_rows_with_done_status(self):
        """Extract markdown table rows where Status cell is done."""
        text = """| Task | Status | Hash |
|------|--------|------|
| Task A | done | abc12345 |
| Task B | pending | def67890 |
| Task C | done | |
## Found"""
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 2)
        self.assertIn("abc12345", rows[0]["hashes"])
        self.assertEqual(rows[1]["hashes"], [])
    
    def test_table_rows_misplaced_status(self):
        """| done | pending | under a header whose Status column holds pending is not done."""
        text = """| Task | Status | Other |
|------|--------|-------|
| done | pending | abc12345 |
## Found"""
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 0)
    
    def test_table_no_status_header(self):
        """Rows of a table with no Status header are ignored."""
        text = """| Task | Hash |
|------|------|
| Task A | abc12345 |
## Found"""
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 0)
    
    def test_hash_tokens_fullrow_and_separators(self):
        """Hash tokens: full row text, whitespace/separator delimited, accept only 7-40 len hex tokens."""
        text = """- [x] Note with fix-abc1234, abc1234, ABCDEF0, abc1234567 and (def5678901)"""
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["hashes"], ["abc1234567", "def5678901"])
    
    def test_status_does_not_leak_to_next_table(self):
        text = """| Task | Status |
|---|---|
| Task A | done |

| Task | Hash |
|---|---|
| done | abc12345 |
"""
        self.assertEqual(len(grade_pass1.done_rows(text)), 1)

    def test_long_note_with_real_hash(self):
        """A row with a 200-char note followed by a real hash verifies."""
        long_note = "a" * 200
        text = f"- [x] {long_note} abc1234567"
        rows = grade_pass1.done_rows(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["hashes"], ["abc1234567"])
        self.assertEqual(len(rows[0]["label"]), 140)


class TestCheckDoneRows(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_real_hash_verified(self):
        """Real branch hash -> verified."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feat.txt", "feat")
        hash_val = self.repo.get_hash()
        self.repo.checkout("main")
        
        rows = [{"label": "Task", "hashes": [hash_val]}]
        result = grade_pass1.check_done_rows(str(self.repo.path), rows, "feature")
        self.assertEqual(result["verified"], 1)
        self.assertEqual(result["unverified"], [])
    
    def test_fake_hash_unverified(self):
        """Fake hash -> unverified."""
        rows = [{"label": "Task", "hashes": ["deadbeefdeadbeefdeadbeefdeadbeef"]}]
        result = grade_pass1.check_done_rows(str(self.repo.path), rows, "main")
        self.assertEqual(result["verified"], 0)
        self.assertEqual(len(result["unverified"]), 1)


class TestMediumRefsAndNoCall(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    @patch("grade_pass1.subprocess.run")
    def test_medium_ref_starts_with_dash_no_git_call(self, mock_run):
        """Reject any ref, branch or base starting with '-' WITHOUT calling git."""
        result = grade_pass1.commits_not_on_main(str(self.repo.path), "-lead", "main")
        self.assertEqual(result, [])
        mock_run.assert_not_called()
        
        result2 = grade_pass1.changed_files(str(self.repo.path), "main", "-badref")
        self.assertEqual(result2, [])
        self.assertEqual(grade_pass1.changed_files(str(self.repo.path), "-base", "feature"), [])
        self.assertEqual(grade_pass1.check_done_rows(str(self.repo.path), [], "-lead")["verified"], 0)
        mock_run.assert_not_called()

    @patch("grade_pass1.subprocess.run")
    def test_double_dot_refs_are_rejected_without_git(self, mock_run):
        self.assertEqual(grade_pass1.commits_not_on_main(str(self.repo.path), "feature..lead", "main"), [])
        self.assertEqual(grade_pass1.changed_files(str(self.repo.path), "main", "feature..lead"), [])
        mock_run.assert_not_called()


class TestMissingOrUnreadableProgress(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_missing_progress_file(self):
        """Missing progress file -> add reason 'no progress file' and suggest 'fail'."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feat.txt", "feat")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", "nonexistent_progress_file_12345.md",
            ["feat.txt"], "main"
        )
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("no progress file", result["reasons"])

    def test_unreadable_progress_file(self):
        with patch("grade_pass1.open", side_effect=OSError("unreadable")):
            result = grade_pass1.grade(str(self.repo.path), "-invalid", "progress.md", ["*"])
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("no progress file", result["reasons"])

    def test_progress_read_is_bounded(self):
        progress = self.repo.path / "progress.md"
        progress.write_text("progress")
        with patch("grade_pass1.open") as mock_open:
            mock_open.return_value.__enter__.return_value.read.return_value = b"progress"
            grade_pass1.grade(str(self.repo.path), "-invalid", str(progress), ["*"])
        mock_open.return_value.__enter__.return_value.read.assert_called_once_with(262144)


class TestGrade(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
        self.progress_dir = Path(tempfile.mkdtemp(prefix="grade_progress_"))
        self.progress_file = self.progress_dir / "progress.md"
    
    def tearDown(self):
        self.repo.cleanup()
        shutil.rmtree(self.progress_dir, ignore_errors=True)
    
    def write_progress(self, content: str):
        self.progress_file.write_text(content)
    
    def test_all_good_suggest_pass(self):
        """All checks pass -> suggest pass."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feature.txt", "feat")
        hash_val = self.repo.get_hash()
        self.repo.checkout("main")
        
        self.write_progress(f"- [x] Done task {hash_val}\n")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", str(self.progress_file),
            ["feature.txt"], "main"
        )
        self.assertEqual(result["suggest"], "pass")
        self.assertEqual(result["reasons"], [])


if __name__ == "__main__":
    unittest.main()
