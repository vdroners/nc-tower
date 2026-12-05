import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pushdeploy_state as pd


def git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                   check=True, capture_output=True)


class PushdeployStateTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def build(self, **kw):
        return pd.build_pushdeploy(self.d / "state.json", self.d / "log", self.d / "ENABLED", **kw)

    def test_missing_state(self):
        r = self.build(repos={})
        self.assertFalse(r["enabled"])
        self.assertIsNone(r["last_run"])
        self.assertEqual(r["log_tail"], [])

    def test_state_and_enabled(self):
        (self.d / "state.json").write_text('{"last_run": 100.5, "flags": {"rollback-gcs": 5, "x": "bad"}, "blocked_since": {"a": 7}}')
        (self.d / "ENABLED").write_text("")
        r = self.build(repos={}, now=200.5)
        self.assertTrue(r["enabled"])
        self.assertEqual(r["last_run"], 100.5)
        self.assertEqual(r["last_run_age_s"], 100.0)
        self.assertEqual(r["flags"], {"rollback-gcs": 5.0})
        self.assertEqual(r["blocked_since"], {"a": 7.0})

    def test_corrupt_state(self):
        (self.d / "state.json").write_text("{nope")
        self.assertIsNone(self.build(repos={})["last_run"])

    def test_ahead_count_no_fetch(self):
        up = self.d / "up"
        up.mkdir()
        git(up, "init", "-b", "main")
        git(up, "commit", "--allow-empty", "-m", "a")
        clone = self.d / "clone"
        subprocess.run(["git", "clone", str(up), str(clone)], check=True, capture_output=True)
        git(clone, "commit", "--allow-empty", "-m", "b")
        git(clone, "commit", "--allow-empty", "-m", "c")
        git(up, "commit", "--allow-empty", "-m", "upstream-new")  # must not be fetched
        self.assertEqual(pd.ahead_count(clone), 2)
        r = self.build(repos={"r": clone, "gone": self.d / "nope"})
        self.assertEqual(r["repos"]["r"]["ahead"], 2)
        self.assertIsNone(r["repos"]["gone"]["ahead"])

    def test_git_timeout(self):
        bindir = Path(tempfile.mkdtemp())
        fake = bindir / "git"
        fake.write_text("#!/bin/sh\nsleep 5\n")
        fake.chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = str(bindir) + os.pathsep + old
        try:
            t = time.time()
            self.assertIsNone(pd.ahead_count(self.d, timeout=0.3))
            self.assertLess(time.time() - t, 3)
        finally:
            os.environ["PATH"] = old

    def test_log_tail_masks_tokens(self):
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        (self.d / "log").write_text("ok line\npush with %s done\nlast\n" % tok)
        tail = self.build(repos={})["log_tail"]
        self.assertTrue(tail)
        self.assertNotIn(tok, "\n".join(tail))
        self.assertIn("last", tail)

    def test_log_tail_bounded(self):
        (self.d / "log").write_text("\n".join("line %d" % i for i in range(500)))
        self.assertLessEqual(len(self.build(repos={})["log_tail"]), pd.LOG_TAIL_LINES)

    def test_env_and_config_never_read(self):
        (self.d / ".env").write_text("SECRET_TOKEN=zzz")
        (self.d / "config.json").write_text('{"k": "zzz"}')
        r = self.build(repos={})
        self.assertNotIn("zzz", repr(r))
        src = Path(pd.__file__).read_text()
        import re; self.assertIsNone(re.search(r"\.env\b", src))

    def test_collect_attach(self):
        import collect
        home = self.d / "home"
        (home / ".local/state/pushdeploy").mkdir(parents=True)
        (home / ".local/state/pushdeploy/state.json").write_text('{"last_run": 1}')
        cfg = collect.Config.from_env({"HOME": str(home)})
        board = {}
        orig = pd.DEFAULT_REPOS
        pd.DEFAULT_REPOS = {}
        try:
            collect._attach_pushdeploy(board, cfg, 10.0)
        finally:
            pd.DEFAULT_REPOS = orig
        self.assertEqual(board["pushdeploy"]["last_run"], 1.0)
        self.assertFalse(board["pushdeploy"]["enabled"])


class PushdeployHeadTest(unittest.TestCase):
    """WP-S1 fix R1: the collector reports the full SHA of main per repo."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_head_from_temp_git_repo(self):
        repo = self.d / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "a").write_text("1")
        git(repo, "add", "a")
        git(repo, "commit", "-q", "-m", "one")
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "main"], capture_output=True,
                             text=True, check=True).stdout.strip()
        self.assertEqual(pd.head_sha(repo), sha)
        r = pd.build_pushdeploy(self.d / "state.json", self.d / "log", self.d / "ENABLED",
                                repos={"gcs": repo, "tower": self.d / "missing"})
        self.assertEqual(r["repos"]["gcs"]["head"], sha)
        self.assertRegex(r["repos"]["gcs"]["head"], r"^[0-9a-f]{40}$")
        self.assertIsNone(r["repos"]["tower"]["head"])

    def test_head_none_without_main(self):
        repo = self.d / "empty"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        self.assertIsNone(pd.head_sha(repo))
        self.assertIsNone(pd.head_sha(self.d / "nope"))


if __name__ == "__main__":
    unittest.main()
