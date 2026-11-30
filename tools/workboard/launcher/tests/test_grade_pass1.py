#!/usr/bin/env python3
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
        # Create initial file and commit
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
        # Create feature branch
        self.repo.create_branch("feature")
        self.repo.commit("Second commit", "file2.txt", "content2")
        hash2 = self.repo.get_hash()
        self.repo.commit("First commit", "file1.txt", "content1")
        hash1 = self.repo.get_hash()
        
        # Go back to main
        self.repo.checkout("main")
        
        # Test
        commits = grade_pass1.commits_not_on_main(str(self.repo.path), "feature", "main")
        self.assertEqual(len(commits), 2)
        self.assertEqual(commits[0], hash1)  # newest first
        self.assertEqual(commits[1], hash2)
    
    def test_branch_equals_main(self):
        """Branch == main -> no commits -> suggest fail 'no commits'."""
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
        self.assertEqual(rows[1]["hashes"], [])  # no hash
    
    def test_label_truncation(self):
        """Label truncated to 140 chars."""
        long_label = "x" * 200
        text = f"- [x] {long_label} abc1234"
        rows = grade_pass1.done_rows(text)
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
    
    def test_no_hash_unverified(self):
        """Row with no hash -> unverified."""
        rows = [{"label": "Task", "hashes": []}]
        result = grade_pass1.check_done_rows(str(self.repo.path), rows, "main")
        self.assertEqual(result["verified"], 0)
        self.assertEqual(len(result["unverified"]), 1)
    
    def test_branch_only_hash(self):
        """Hash only on branch (not base) -> verified on branch, not on base."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feat.txt", "feat")
        hash_val = self.repo.get_hash()
        self.repo.checkout("main")
        
        rows = [{"label": "Task", "hashes": [hash_val]}]
        
        # Check against branch - should verify
        result_branch = grade_pass1.check_done_rows(str(self.repo.path), rows, "feature")
        self.assertEqual(result_branch["verified"], 1)
        
        # Check against base (main) - should NOT verify
        result_base = grade_pass1.check_done_rows(str(self.repo.path), rows, "main")
        self.assertEqual(result_base["verified"], 0)
        self.assertEqual(len(result_base["unverified"]), 1)


class TestGrade(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
        # Progress file outside the repo to avoid being detected as uncommitted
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
    
    def test_no_commits_suggest_fail(self):
        """No commits on branch -> suggest fail with 'no commits'."""
        self.repo.create_branch("feature")
        self.repo.checkout("main")
        
        self.write_progress("- [x] Done task\n")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", str(self.progress_file),
            ["feature.txt"], "main"
        )
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("no commits", result["reasons"])
    
    def test_uncommitted_suggest_fail(self):
        """Uncommitted files -> suggest fail with 'uncommitted files'."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feature.txt", "feat")
        self.repo.checkout("main")
        
        # Create untracked file on feature branch
        self.repo.checkout("feature")
        (self.repo.path / "untracked.txt").write_text("untracked")
        self.repo.checkout("main")
        
        self.write_progress("- [x] Done task\n")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", str(self.progress_file),
            ["feature.txt"], "main"
        )
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("uncommitted files", result["reasons"])
    
    def test_outside_scope_suggest_fail(self):
        """Changed file outside allowed patterns -> suggest fail with 'outside scope'."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feature.txt", "feat")
        self.repo.commit("Outside commit", "outside.txt", "outside")
        self.repo.checkout("main")
        
        self.write_progress("- [x] Done task\n")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", str(self.progress_file),
            ["feature.txt"], "main"
        )
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("outside scope", result["reasons"])
    
    def test_unverified_row_suggest_fail(self):
        """Unverified checklist row -> suggest fail with 'claimed, unverified'."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feature.txt", "feat")
        self.repo.checkout("main")
        
        self.write_progress("- [x] Done task fakehash1234567890\n")
        
        result = grade_pass1.grade(
            str(self.repo.path), "feature", str(self.progress_file),
            ["feature.txt"], "main"
        )
        self.assertEqual(result["suggest"], "fail")
        self.assertIn("claimed, unverified", result["reasons"])


class TestBadBranchName(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
    
    def tearDown(self):
        self.repo.cleanup()
    
    def test_bad_branch_name_no_git_call(self):
        """Bad branch name like 'x;rm' -> no git call, returns []."""
        # Patch subprocess.run to detect if it's called
        original_run = subprocess.run
        call_count = {"count": 0}
        
        def mock_run(*args, **kwargs):
            call_count["count"] += 1
            return original_run(*args, **kwargs)
        
        subprocess.run = mock_run
        try:
            result = grade_pass1.commits_not_on_main(str(self.repo.path), "x;rm", "main")
            self.assertEqual(result, [])
            # Should not have called git because validation rejects the branch name
            self.assertEqual(call_count["count"], 0)
        finally:
            subprocess.run = original_run


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.repo = TempGitRepo()
        # Progress file outside the repo to avoid being detected as uncommitted
        self.progress_dir = Path(tempfile.mkdtemp(prefix="grade_progress_"))
        self.progress_file = self.progress_dir / "progress.md"
        self.output_file = self.progress_dir / "output.md"
    
    def tearDown(self):
        self.repo.cleanup()
        shutil.rmtree(self.progress_dir, ignore_errors=True)
    
    def test_cli_writes_file_and_heading(self):
        """CLI writes the file and first line is the heading."""
        self.repo.create_branch("feature")
        self.repo.commit("Feature commit", "feature.txt", "feat")
        hash_val = self.repo.get_hash()
        self.repo.checkout("main")
        
        self.progress_file.write_text(f"- [x] Done task {hash_val}\n")
        
        # Run CLI via subprocess from the launcher directory
        launcher_dir = Path(__file__).parent.parent  # go up from tests/ to launcher/
        cmd = [
            sys.executable, "-m", "grade_pass1",
            "--item", "TEST-1",
            "--worktree", str(self.repo.path),
            "--branch", "feature",
            "--progress", str(self.progress_file),
            "--allow", "feature.txt",
            "--out", str(self.output_file)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, cwd=str(launcher_dir))
        self.assertEqual(result.returncode, 0)
        
        # Check output file
        self.assertTrue(self.output_file.exists())
        content = self.output_file.read_text()
        self.assertTrue(content.startswith("# TEST-1 pass1 (grade-pass1, no model)"))
        self.assertIn("SUGGEST: pass", content)


if __name__ == "__main__":
    unittest.main()