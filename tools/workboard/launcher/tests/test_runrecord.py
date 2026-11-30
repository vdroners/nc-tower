#!/usr/bin/env python3
"""Unit tests for runrecord. Fixtures are synthetic, modelled on the
progress-file shapes in ~/claude-jobs (checklist lines and Status tables).
Secrets are concatenated so the source file does not contain a live token.
"""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

LAUNCHER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, LAUNCHER)
import runrecord  # noqa: E402

SCRIPT = os.path.join(LAUNCHER, "runrecord.py")
PY = "/usr/bin/python3"


def fake(prefix, body):
    return prefix + body


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class TestScrub(unittest.TestCase):
    def test_masks_planted_secrets_and_keeps_commit_hash(self):
        sk = fake("sk-", "FAKEkey12345")
        xai = fake("xai-", "FAKEkey12345")
        ghp = fake("ghp_", "FAKEkey12345")
        gho = fake("gho_", "FAKEkey12345")
        aiza = fake("AIza", "FAKEkey12345")
        nv = fake("nvapi-", "FAKEkey12345")
        bearer = fake("Bearer ", "FAKEtoken123")
        url = fake("https://", "user:s3cret") + "@example.com/a"
        hex64 = "ab" * 32
        hex40 = "cd" * 20
        b64 = "QUJD" * 10
        text = " ".join([sk, xai, ghp, gho, aiza, nv, bearer, url, hex64, b64])
        masked = runrecord.scrub(text, "why")
        for secret in (sk, xai, ghp, gho, aiza, nv, "FAKEtoken123", "user:s3cret", hex64, b64):
            self.assertNotIn(secret, masked)
        self.assertIn("***", masked)
        self.assertEqual(runrecord.scrub(hex40, "base"), hex40)
        self.assertEqual(runrecord.scrub(hex40, "commit"), hex40)
        self.assertNotIn(hex40, runrecord.scrub("note " + hex40, "why"))
        self.assertNotIn(hex64, runrecord.scrub(hex64, "commit"))
        short = "ab" * 15 + "a"  # 31 hex chars, under the 32 cutoff
        self.assertEqual(runrecord.scrub(short, "why"), short)

    def test_caps_at_300(self):
        # Spaces keep this out of the 32-char secret-run mask so the cap is what fires.
        raw = "word " * 80
        self.assertGreater(len(raw), 300)
        self.assertEqual(len(runrecord.scrub(raw, "why")), 300)
        self.assertTrue(runrecord.scrub(raw, "why").startswith("word "))

    def test_url_userinfo_masked(self):
        raw = fake("http://", "alice:hunter2") + "@host/x"
        masked = runrecord.scrub(raw, "log")
        self.assertNotIn("alice", masked)
        self.assertNotIn("hunter2", masked)
        self.assertTrue(masked.startswith("http://***@"))


class TestStartEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rr-unit-")
        self.runs = os.path.join(self.tmp, "runs")
        os.makedirs(self.runs)
        self.env = {
            "PATH": "/usr/bin:/bin",
            "HOME": self.tmp,
            "RUNS_DIR": self.runs,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self._umask = os.umask(0o077)

    def tearDown(self):
        os.umask(self._umask)

    def run_rr(self, args):
        return subprocess.run(
            [PY, SCRIPT, *args],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )

    def test_start_end_round_trip_and_mode(self):
        title = "Title with " + fake("sk-", "FAKEkey12345")
        proc = self.run_rr([
            "start", "--builder", "grok", "--item", "wb-a0", "--kind", "build",
            "--model", "grok-4.7", "--provider", "xai", "--branch", "feat/x",
            "--base", "cd" * 20, "--attempt", "2", "--title", title, "--why", "because",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        run_id = proc.stdout.strip()
        self.assertRegex(run_id, r"^\d{8}-\d{6}-grok-wb-a0-[0-9a-f]{4}$")
        path = os.path.join(self.runs, run_id + ".json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        data = json.loads(read(path))
        self.assertEqual(data["builder"], "grok")
        self.assertEqual(data["attempt"], 2)
        self.assertEqual(data["base"], "cd" * 20)
        self.assertNotIn("FAKEkey12345", json.dumps(data))
        self.assertNotIn("ended_at", data)
        self.assertRegex(data["started_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        tokens = json.dumps({"xai": {"in": 3, "out": 4, "calls": 1, "partial": False, "nope": 1}})
        end = self.run_rr([
            "end", run_id, "--status", "ok", "--turns", "5", "--cost-usd", "1.25",
            "--commits-on-branch", "2", "--grade", "A",
            "--reason-category", "code", "--reason-detail", "no_commits",
            "--tokens-json", tokens,
        ])
        self.assertEqual(end.returncode, 0, end.stderr)
        ended = json.loads(read(path))
        self.assertEqual(ended["status"], "ok")
        self.assertEqual(ended["turns"], 5)
        self.assertEqual(ended["cost_usd"], 1.25)
        self.assertEqual(ended["commits_on_branch"], 2)
        self.assertEqual(ended["reason"], {"category": "code", "detail": "no_commits"})
        self.assertEqual(ended["tokens"], {"xai": {"in": 3, "out": 4, "calls": 1, "partial": False}})
        self.assertIn("ended_at", ended)
        self.assertEqual(ended["run_id"], run_id)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)

    def test_second_start_does_not_overwrite(self):
        first = self.run_rr(["start", "--builder", "claude", "--item", "item-a", "--kind", "build"])
        second = self.run_rr(["start", "--builder", "claude", "--item", "item-a", "--kind", "build"])
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotEqual(first.stdout.strip(), second.stdout.strip())
        names = [name for name in os.listdir(self.runs) if name.endswith(".json")]
        self.assertEqual(len(names), 2)

    def test_end_unknown_run_is_nonzero(self):
        proc = self.run_rr(["end", "20260101-000000-grok-missing-abcd", "--status", "ok"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(os.listdir(self.runs), [])

    def test_bad_reason_does_not_rewrite(self):
        proc = self.run_rr(["start", "--builder", "cursor", "--item", "it", "--kind", "chore"])
        run_id = proc.stdout.strip()
        path = os.path.join(self.runs, run_id + ".json")
        before = read(path)
        bad = self.run_rr([
            "end", run_id, "--status", "failed",
            "--reason-category", "provider", "--reason-detail", "nope",
        ])
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(read(path), before)

    def test_reason_note_round_trip(self):
        proc = self.run_rr(["start", "--builder", "claude", "--item", "gateitem", "--kind", "gate"])
        run_id = proc.stdout.strip()
        end = self.run_rr([
            "end", run_id, "--status", "failed",
            "--reason-category", "harness", "--reason-detail", "launcher",
            "--reason-note", "gate ran, no record",
        ])
        self.assertEqual(end.returncode, 0, end.stderr)
        data = json.loads(read(os.path.join(self.runs, run_id + ".json")))
        self.assertEqual(data["reason"]["category"], "harness")
        self.assertEqual(data["reason"]["detail"], "launcher")
        self.assertEqual(data["reason"]["note"], "gate ran, no record")
        self.assertIn("ended_at", data)

    def test_reason_enum_accepts_only_known_pairs(self):
        for category, details in runrecord.REASONS.items():
            for detail in details:
                self.assertEqual(
                    runrecord.project_reason(category, detail),
                    {"category": category, "detail": detail},
                )
        for category, detail in (("provider", "no_commits"), ("nope", "rate_limit"), ("code", "")):
            with self.assertRaises(ValueError):
                runrecord.project_reason(category, detail)

    def test_collision_retries_without_overwrite(self):
        previous = os.environ.get("RUNS_DIR")
        os.environ["RUNS_DIR"] = self.runs
        existing = "20260101-000000-grok-item-aaaa"
        path = os.path.join(self.runs, existing + ".json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"keep":true}\n')
        os.chmod(path, 0o640)
        ids = iter([existing, existing, "20260101-000000-grok-item-bbbb"])
        original = runrecord.new_run_id
        runrecord.new_run_id = lambda builder, item: next(ids)
        captured = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured):
                code = runrecord.main([
                    "start", "--builder", "grok", "--item", "item", "--kind", "build",
                ])
        finally:
            runrecord.new_run_id = original
            if previous is None:
                os.environ.pop("RUNS_DIR", None)
            else:
                os.environ["RUNS_DIR"] = previous
        self.assertEqual(code, 0)
        self.assertEqual(captured.getvalue().strip(), "20260101-000000-grok-item-bbbb")
        self.assertEqual(read(path), '{"keep":true}\n')
        self.assertTrue(os.path.isfile(os.path.join(self.runs, "20260101-000000-grok-item-bbbb.json")))

    def test_default_runs_dir_is_under_home(self):
        env = dict(self.env)
        del env["RUNS_DIR"]
        proc = subprocess.run(
            [PY, SCRIPT, "start", "--builder", "openclaw", "--item", "z", "--kind", "verify"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        run_id = proc.stdout.strip()
        path = os.path.join(self.tmp, "claude-jobs", "runs", run_id + ".json")
        self.assertTrue(os.path.isfile(path))
        self.assertFalse(os.path.exists(os.path.expanduser("~/claude-jobs/runs/" + run_id + ".json")))

    def test_exclusive_create_refuses_existing(self):
        path = os.path.join(self.runs, "one.json")
        runrecord.atomic_create(path, b'{"a":1}\n')
        with self.assertRaises(FileExistsError):
            runrecord.atomic_create(path, b'{"a":2}\n')
        self.assertEqual(read(path), '{"a":1}\n')


def git(repo, *args):
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": repo,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Sarge",
        "GIT_AUTHOR_EMAIL": "dan@19labs.com",
        "GIT_COMMITTER_NAME": "Sarge",
        "GIT_COMMITTER_EMAIL": "dan@19labs.com",
    }
    subprocess.check_call(
        ["git", "-C", repo, "-c", "commit.gpgsign=false", "-c", "user.name=Sarge",
         "-c", "user.email=dan@19labs.com", *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )


class TestDoneCheck(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="rr-git-")
        git(self.repo, "init", "-b", "feat")
        git(self.repo, "config", "user.email", "dan@19labs.com")
        git(self.repo, "config", "user.name", "Sarge")
        path = os.path.join(self.repo, "f.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("a\n")
        git(self.repo, "add", "f.txt")
        git(self.repo, "commit", "-m", "one")
        self.sha1 = subprocess.check_output(
            ["git", "-C", self.repo, "rev-parse", "HEAD"], text=True,
        ).strip()
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("b\n")
        git(self.repo, "commit", "-am", "two")
        self.sha2 = subprocess.check_output(
            ["git", "-C", self.repo, "rev-parse", "HEAD"], text=True,
        ).strip()
        git(self.repo, "checkout", "-b", "side")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("c\n")
        git(self.repo, "commit", "-am", "side")
        self.side = subprocess.check_output(
            ["git", "-C", self.repo, "rev-parse", "HEAD"], text=True,
        ).strip()
        git(self.repo, "checkout", "feat")
        self.progress = os.path.join(self.repo, "progress.md")

    def check(self, text, branch="feat", worktree=None):
        with open(self.progress, "w", encoding="utf-8") as handle:
            handle.write(text)
        proc = subprocess.run(
            [PY, SCRIPT, "donecheck", "--progress", self.progress,
             "--worktree", worktree or self.repo, "--branch", branch],
            capture_output=True, text=True, check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": self.repo, "LANG": "C.UTF-8"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_checklist_and_table_formats(self):
        s1, s2 = self.sha1[:7], self.sha2[:7]
        text = "\n".join([
            "# synthetic",
            f"- [x] D4-1 — done — {s1} — turns≈12",
            "- [ ] D4-2 — pending — none",
            "- [x] D4-3 — done — this commit",
            f"- [x] D4-6 — done — {s1},{s2} — turns≈95",
            f"- [x] BAD — done — {self.side[:7]}",
            "",
            "| Item | Status | Commit |",
            "|---|---|---|",
            f"| A1 Split | done | {self.sha1} |",
            "| A8 Tests | done | this commit |",
            "| A9 Report | done | written report.md |",
            "| B1 Wait | pending | |",
            f"| B2 Half | partial | {s2} |",
            f"| C1 Pass | ok | {s2} |",
            f"| C2 Mark | ✅ | {s1} |",
            f"| C3 Note | found, not fixed | {s1} |",
            "",
        ])
        report = self.check(text)
        states = {}
        for row in report["rows"]:
            key = row["label"].split("—")[0].strip().split("|")[0].strip()
            states[key] = row["state"]
        self.assertEqual(states["D4-1"], "verified")
        self.assertEqual(states["D4-2"], "open")
        self.assertEqual(states["D4-3"], "claimed_unverified")
        self.assertEqual(states["D4-6"], "verified")
        self.assertEqual(states["BAD"], "claimed_unverified")
        self.assertEqual(states["A1 Split"], "verified")
        self.assertEqual(states["A8 Tests"], "claimed_unverified")
        self.assertEqual(states["A9 Report"], "claimed_unverified")
        self.assertEqual(states["B1 Wait"], "open")
        self.assertEqual(states["B2 Half"], "open")
        self.assertEqual(states["C1 Pass"], "verified")
        self.assertEqual(states["C2 Mark"], "verified")
        self.assertEqual(states["C3 Note"], "open")
        self.assertEqual(report["verified"], 5)
        self.assertEqual(report["claimed_unverified"], 4)
        self.assertEqual(report["total"], 13)
        verified_commits = [row["commit"] for row in report["rows"] if row["state"] == "verified"]
        self.assertIn(self.sha1, verified_commits)
        self.assertNotIn("***", "".join(verified_commits))

    def test_git_error_fail_closed(self):
        text = f"- [x] Only — done — {self.sha1[:7]}\n"
        report = self.check(text, worktree=os.path.join(self.repo, "no-such-worktree"))
        self.assertEqual(report["verified"], 0)
        self.assertEqual(report["claimed_unverified"], 1)
        missing = self.check(text, branch="no-such-branch")
        self.assertEqual(missing["verified"], 0)
        self.assertEqual(missing["claimed_unverified"], 1)

    def test_unreadable_progress_exits_nonzero(self):
        proc = subprocess.run(
            [PY, SCRIPT, "donecheck", "--progress", os.path.join(self.repo, "missing.md"),
             "--worktree", self.repo, "--branch", "feat"],
            capture_output=True, text=True, check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": self.repo},
        )
        self.assertNotEqual(proc.returncode, 0)
        report = json.loads(proc.stdout)
        self.assertEqual(report["verified"], 0)
        self.assertEqual(report["claimed_unverified"], 0)


if __name__ == "__main__":
    unittest.main()
