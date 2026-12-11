#!/usr/bin/env python3
"""Tests for jobtools: wakegate, poll_precheck, slimbrief, pregate, recheck. Temp dirs only, no network, no webhook."""
import json, os, subprocess, sys, tempfile, unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "jobtools"))
import wakegate, poll_precheck, slimbrief, pregate, recheck  # noqa: E402


class FakeTriage:
    """finish_triage stand-in so the policy tests do not depend on the live classifier."""
    def __init__(self, level, why="x", nxt="none", gate=False, boom=False):
        self.res = {"level": level, "why": why, "next": nxt, "status": "ok"}; self.gate = gate; self.boom = boom
    def parse_line(self, line): return {"name": line.split()[3]}
    def _read_review(self, d, n): return None, None
    def triage(self, *a):
        if self.boom: raise RuntimeError("boom")
        return dict(self.res)
    def is_gate_job(self, n, x=None): return self.gate
    def _public_field(self, t, e): return t


class WakeGate(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); os.environ.pop("WAKEGATE_DISABLE", None)
    def dec(self, ft, job="j1", status="ok", **kw):
        return wakegate.decide(job, "cc", status, None, cfg={}, triage_mod=ft, **kw)
    def test_ok_is_suppressed(self):
        r = self.dec(FakeTriage("OK")); self.assertFalse(r["wake"]); self.assertTrue(r["line"].startswith("AUTO OK"))
    def test_problem_wakes(self):
        r = self.dec(FakeTriage("PROBLEM", "failed", "review"), status="failed"); self.assertTrue(r["wake"]); self.assertTrue(r["line"].startswith("WAKE PROBLEM"))
    def test_act_needing_model_wakes(self):
        for nxt in ("requeue", "fix round", "review", "check done rows"):
            self.assertTrue(self.dec(FakeTriage("ACT", "w", nxt))["wake"], nxt)
    def test_auto_act_suppressed_only_for_auto_jobs(self):
        ft = FakeTriage("ACT", "gate PASS", "merge test")
        self.assertFalse(self.dec(ft, job="gate-mdu-s9-auto")["wake"])
        self.assertFalse(self.dec(ft, job="ft-foo-a1")["wake"])
        self.assertFalse(self.dec(ft, job="plain", chained=True)["wake"])
        self.assertTrue(self.dec(ft, job="plain")["wake"])
        self.assertFalse(self.dec(FakeTriage("ACT", "gate PASS", "merge test", gate=True), job="plain")["wake"])
    def test_launch_gate_for_builder_wakes(self):
        self.assertTrue(self.dec(FakeTriage("ACT", "ok with commits, no gate", "launch gate"), job="builder-x")["wake"])

    def test_watcher_owned_launch_gate_is_auto(self):
        d = tempfile.mkdtemp()
        lst = os.path.join(d, "track-a.list"); open(lst, "w").write("alf51-sim-ed\nalf51-ortho-notes\n")
        od = os.path.join(d, "owned"); os.makedirs(od)
        os.environ["WAKEGATE_OWNED_LISTS"] = lst
        os.environ["WAKEGATE_OWNED_DIR"] = od
        prev_owned = wakegate.OWNED_DIR
        wakegate.OWNED_DIR = od
        try:
            ft = FakeTriage("ACT", "ok with commits, no gate", "launch gate")
            r = wakegate.decide("alf51-sim-ed", "codex", "ok", None, cfg={}, triage_mod=ft)
            self.assertFalse(r["wake"], r)
            self.assertTrue(r["line"].startswith("AUTO ACT"))
            # fix-round child of a listed slice
            r = wakegate.decide("alf51-sim-ed-fix-r1", "codex", "ok", None, cfg={}, triage_mod=ft)
            self.assertFalse(r["wake"], r)
            # Track B / unlisted must still wake
            r = wakegate.decide("alf51-s-gcs-fs", "codex", "ok", None, cfg={}, triage_mod=ft)
            self.assertTrue(r["wake"], r)
            # marker alone (e.g. auto-gate-merge) is enough
            self.assertTrue(wakegate.mark_watcher_owned("some-slice", "auto-gate-merge"))
            r = wakegate.decide("some-slice", "cursor", "ok", None, cfg={}, triage_mod=ft)
            self.assertFalse(r["wake"], r)
        finally:
            os.environ.pop("WAKEGATE_OWNED_LISTS", None)
            os.environ.pop("WAKEGATE_OWNED_DIR", None)
            wakegate.OWNED_DIR = prev_owned
    def test_guard_overage_always_wake(self):
        self.assertTrue(self.dec(FakeTriage("OK"), guard=True)["wake"])
        self.assertTrue(self.dec(FakeTriage("OK"), overage=True)["wake"])
    def test_classifier_error_fails_open(self):
        r = self.dec(FakeTriage("OK", boom=True)); self.assertTrue(r["wake"]); self.assertIn("classifier error", r["reason"])
    def test_kill_switch_and_config(self):
        os.environ["WAKEGATE_DISABLE"] = "1"
        try: self.assertTrue(self.dec(FakeTriage("OK"))["wake"])
        finally: os.environ.pop("WAKEGATE_DISABLE")
        r = wakegate.decide("pager-x", "cc", "ok", None, cfg={"always_wake": ["pager-*"]}, triage_mod=FakeTriage("OK")); self.assertTrue(r["wake"])
    def test_real_classifier_if_present(self):
        try: wakegate.load_triage()
        except ImportError: self.skipTest("finish_triage not installed")
        r = wakegate.decide("zzz", "cc", "failed", None, cfg={}); self.assertTrue(r["wake"])
    def test_log_suppressed_and_digest(self):
        td = os.path.join(self.d, "triage")
        wakegate.log_suppressed({"job": "a", "tool": "cc", "status": "ok", "level": "OK", "reason": "ok", "next": "none"}, td)
        self.assertTrue(os.path.getsize(os.path.join(td, "suppressed.jsonl")) > 0)
        self.assertIn("SUPPRESSED OK a", open(os.path.join(td, "suppressed.log")).read())
        calls = []
        r = wakegate.run_digest(post=True, triage_dir=td, poster=lambda p: calls.append(p) or 200, now=datetime(2026, 12, 2, 13, 0))
        self.assertEqual(calls, []); self.assertFalse(r["wake"]); self.assertTrue(os.path.exists(r["file"]))   # OK-only: no POST
        wakegate.log_suppressed({"job": "b", "tool": "cc", "status": "ok", "level": "ACT", "reason": "gate PASS", "next": "merge test"}, td)
        r = wakegate.run_digest(post=True, triage_dir=td, poster=lambda p: calls.append(p) or 200, now=datetime(2026, 12, 2, 17, 0))
        self.assertEqual(len(calls), 1); self.assertTrue(r["posted"])
        self.assertTrue(calls[0]["extra"]["wake"]); self.assertTrue(calls[0]["extra"]["wake_lines"][0].startswith("WAKE ACT b"))
        r = wakegate.run_digest(post=True, triage_dir=td, poster=lambda p: calls.append(p) or 200)
        self.assertEqual(len(calls), 1); self.assertEqual(r["events"], 0)   # cursor advanced: nothing re-posted
    def test_digest_failed_post_keeps_cursor(self):
        td = os.path.join(self.d, "t2")
        wakegate.log_suppressed({"job": "b", "tool": "cc", "status": "ok", "level": "ACT", "reason": "r", "next": "merge test"}, td)
        r = wakegate.run_digest(post=True, triage_dir=td, poster=lambda p: 500)
        self.assertFalse(r["posted"]); self.assertFalse(os.path.exists(os.path.join(td, ".digest.cursor")))
        self.assertEqual(wakegate.run_digest(post=False, triage_dir=td)["events"], 1)
    def test_no_secret_in_outputs(self):
        src = open(os.path.join(HERE, "..", "jobtools", "wakegate.py")).read()
        self.assertNotIn("WEBHOOK_KEY", src); self.assertNotIn("WEBHOOK_URL", src)


class Poll(unittest.TestCase):
    def test_first_run_then_unchanged_then_changed(self):
        d = tempfile.mkdtemp(); state = {"items": ["a", "b"]}
        fn = lambda: list(state["items"])
        r = poll_precheck.run_check("t", fn, d); self.assertTrue(r["changed"]); self.assertTrue(r["summary"].startswith("first run"))
        r = poll_precheck.run_check("t", fn, d); self.assertFalse(r["changed"]); self.assertEqual(r["summary"], "no change")
        state["items"] = ["a", "c"]
        r = poll_precheck.run_check("t", fn, d); self.assertTrue(r["changed"]); self.assertIn("+1: c", r["summary"]); self.assertIn("-1: b", r["summary"])
        on_disk = json.load(open(os.path.join(d, "POLL-t.json"))); self.assertEqual(on_disk["hash"], r["hash"]); self.assertIsInstance(on_disk["changed"], bool)
    def test_check_error_reports_changed(self):
        d = tempfile.mkdtemp()
        def bad(): raise ValueError("x")
        r = poll_precheck.run_check("t", bad, d); self.assertTrue(r["changed"]); self.assertIn("check failed", r["summary"])
    def test_cursor_agents_builtin_reads_fixture(self):
        d = tempfile.mkdtemp(); os.makedirs(f"{d}/queue")
        json.dump({"jobs": [{"name": "x", "builder": "cursor", "status": "launched"}, {"name": "y", "builder": "cc", "status": "launched"}]}, open(f"{d}/queue/queue.json", "w"))
        open(f"{d}/done.log", "w").write("2026-12-02 10:00:00 cursor rev-a /l.log model=m\n2026-12-02 10:01:00 cc other /l2.log\n")
        ps = f"{d}/ps.txt"; open(ps, "w").write(" 101 /usr/bin/node cursorjob --name x\n 102 sleep 5\n")
        old = (poll_precheck.JOBS, poll_precheck.PS_CMD); poll_precheck.JOBS, poll_precheck.PS_CMD = d, ps
        try: items = poll_precheck.chk_cursor_agents()
        finally: poll_precheck.JOBS, poll_precheck.PS_CMD = old
        text = "\n".join(items)
        self.assertIn("proc 101", text); self.assertNotIn("sleep", text); self.assertIn("queue x launched", text)
        self.assertNotIn("queue y", text); self.assertIn("rev-a", text); self.assertNotIn(" other ", text)


class Slim(unittest.TestCase):
    TRAPS = ("# Known traps\n\n## A. Save paths\n1. **Echo paths.** Check `ApiController.php` on every save.\n2. **Other.** Unrelated thing in Foo.vue.\n"
             "## H. Rulings\n3. **Rulings stay.** Do not re-decide.\n## B. Seat\n4. **Seat lock.** A seat ruling applies everywhere.\n")
    def test_mandatory_lines_always_present(self):
        txt, info = slimbrief.render("j", "/w/j", "feat/j", "main", "cursorjob", "composer-2.5", 100, "Do X in bar.js", [], [], self.TRAPS)
        for need in ("Push allowed: NO", "Co-authored-by: cursorjob (model: composer-2.5)", "`/w/j`", "`feat/j`", "never `git add -A`"):
            self.assertIn(need, txt)
    def test_traps_matched_by_path_tag_and_always(self):
        txt, info = slimbrief.render("j", "/w", "b", "main", "b", "m", 100, "touch ApiController.php", [], [], self.TRAPS)
        self.assertEqual(info["picked"], [1, 3]); self.assertEqual(info["skipped"], [2, 4])
        self.assertIn("Traps not inlined", txt); self.assertNotIn("Unrelated thing", txt)
        txt, info = slimbrief.render("j", "/w", "b", "main", "b", "m", 100, "x", ["src/Foo.vue"], ["seat"], self.TRAPS)
        self.assertEqual(info["picked"], [2, 3, 4])
    def test_only_relevant_section_and_smaller_than_full(self):
        big = "\n".join(f"## S{i}\nplan text {i} " * 5 for i in range(200))
        txt, _ = slimbrief.render("j", "/w", "b", "main", "b", "m", 100, "## S3\nplan text 3", [], [], self.TRAPS)
        self.assertNotIn("plan text 4", txt); self.assertLess(len(txt), len(big))
    def test_cli(self):
        d = tempfile.mkdtemp(); sec = os.path.join(d, "s.md"); open(sec, "w").write("Edit ApiController.php"); tr = os.path.join(d, "t.md"); open(tr, "w").write(self.TRAPS)
        out = os.path.join(d, "o.md")
        self.assertEqual(slimbrief.main(["--job", "j", "--worktree", "/w", "--branch", "b", "--section", sec, "--traps", tr, "--out", out]), 0)
        self.assertIn("Push allowed: NO", open(out).read())


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

def mkrepo():
    d = tempfile.mkdtemp()
    sh(d, "git", "init", "-q", "-b", "main"); sh(d, "git", "config", "user.email", "t@t"); sh(d, "git", "config", "user.name", "t")
    return d


class PreGate(unittest.TestCase):
    def test_pass_and_fail_paths(self):
        wt = mkrepo(); out = tempfile.mkdtemp()
        open(f"{wt}/a.txt", "w").write("x\n"); sh(wt, "git", "add", "a.txt"); sh(wt, "git", "commit", "-qm", "base")
        cfg = {"steps": {"gitleaks": {"cmd": "true"}, "bundle": {"cmd": "true", "skip_if": "no_bundle"}, "lint": {"cmd": "echo lint-ok", "skip_if": "no_frontend"},
                         "tests": {"cmd": "true"}}}
        r = pregate.run("j", wt, "main", cfg, out)
        self.assertEqual(r["verdict"], "pass"); self.assertEqual(r["action"], "launch gate")
        st = {x["name"]: x["status"] for x in r["results"]}; self.assertEqual(st["bundle"], "skip"); self.assertEqual(st["lint"], "skip")
        cfg["steps"]["tests"] = {"cmd": "echo 'FAIL token=abcd1234' ; exit 3"}
        r = pregate.run("j", wt, "main", cfg, out)
        self.assertEqual(r["verdict"], "fail"); self.assertEqual(r["failed"], ["tests"]); self.assertIn("fix round", r["action"])
        md = open(f"{out}/PREGATE-j.md").read(); self.assertIn("tests failed", md); self.assertNotIn("abcd1234", md)
    def test_failure_does_not_stop_other_cheap_checks_unless_fail_fast(self):
        wt = mkrepo(); out = tempfile.mkdtemp(); open(f"{wt}/a", "w").write("x"); sh(wt, "git", "add", "a"); sh(wt, "git", "commit", "-qm", "b")
        cfg = {"steps": {"gitleaks": {"cmd": "exit 1"}, "bundle": {"cmd": "true"}, "lint": {"cmd": "true"}, "tests": {"cmd": "true"}}}
        r = pregate.run("j", wt, "main", cfg, out); self.assertEqual({x["name"]: x["status"] for x in r["results"]}["tests"], "pass")
        r = pregate.run("j", wt, "main", cfg, out, fail_fast=True); self.assertEqual({x["name"]: x["status"] for x in r["results"]}["tests"], "skip")
    def test_lint_runs_only_on_changed_frontend_files(self):
        wt = mkrepo(); out = tempfile.mkdtemp(); os.makedirs(f"{wt}/apps/nc_gcs/src")
        open(f"{wt}/z", "w").write("x"); sh(wt, "git", "add", "z"); sh(wt, "git", "commit", "-qm", "b")
        sh(wt, "git", "checkout", "-qb", "feat"); open(f"{wt}/apps/nc_gcs/src/a.vue", "w").write("<template/>"); sh(wt, "git", "add", "-A"); sh(wt, "git", "commit", "-qm", "c")
        cfg = {"steps": {"gitleaks": {"cmd": "true"}, "bundle": {"cmd": "true"}, "tests": {"cmd": "true"}, "lint": {"cmd": "echo {changed_frontend} | grep -q src/a.vue"}}}
        self.assertEqual(pregate.run("j", wt, "main", cfg, out)["verdict"], "pass")
    def test_gitleaks_binary_catches_a_secret_if_present(self):
        if not os.path.exists(pregate.GITLEAKS): self.skipTest("no gitleaks")
        wt = mkrepo(); out = tempfile.mkdtemp(); open(f"{wt}/z", "w").write("x"); sh(wt, "git", "add", "z"); sh(wt, "git", "commit", "-qm", "b")
        sh(wt, "git", "checkout", "-qb", "feat")
        open(f"{wt}/c.py", "w").write('aws_key = "AKIA' + 'IOSFODNN7EXAMPLQ"\naws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"\n')
        sh(wt, "git", "add", "c.py"); sh(wt, "git", "commit", "-qm", "leak")
        r = pregate.run("j", wt, "main", {"steps": {"bundle": {"cmd": "true"}, "lint": {"cmd": "true"}, "tests": {"cmd": "true"}}}, out)
        self.assertEqual(r["verdict"], "fail"); self.assertEqual(r["failed"], ["gitleaks"])


class Recheck(unittest.TestCase):
    def setup_repo(self, body_lines=200):
        wt = mkrepo(); os.makedirs(f"{wt}/src")
        open(f"{wt}/src/a.js", "w").write("\n".join(f"line{i}" for i in range(1, body_lines + 1)) + "\nBAD_CALL()\n")
        open(f"{wt}/src/b.js", "w").write("keep\n")
        sh(wt, "git", "add", "-A"); sh(wt, "git", "commit", "-qm", "build"); return wt, sh(wt, "git", "rev-parse", "HEAD")
    def fix(self, wt, old, new, f="src/a.js"):
        p = f"{wt}/{f}"; s = open(p).read().replace(old, new); open(p, "w").write(s); sh(wt, "git", "commit", "-qam", "fix")
    F = [{"id": "F1", "file": "src/a.js", "lines": [195, 201], "checks": [{"grep": "BAD_CALL", "expect": "absent"}]}]
    def test_small_confined_fix_narrow_pass(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "good()")
        r = recheck.run("j", wt, base, self.F, test_cmd="true", out_dir=tempfile.mkdtemp())
        self.assertEqual((r["decision"], r["code"]), ("NARROW PASS", 0))
    def test_failed_finding_check_goes_to_fix_round(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "BAD_CALL(1)")
        r = recheck.run("j", wt, base, self.F, test_cmd="true", out_dir=tempfile.mkdtemp()); self.assertEqual((r["decision"], r["code"]), ("FIX ROUND", 1))
    def test_failed_tests_go_to_fix_round(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "good()")
        r = recheck.run("j", wt, base, self.F, test_cmd="exit 1", out_dir=tempfile.mkdtemp()); self.assertEqual(r["decision"], "FIX ROUND")
    def test_touching_unflagged_file_or_lines_needs_full_review(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "good()"); self.fix(wt, "keep", "kept", "src/b.js")
        r = recheck.run("j", wt, base, self.F, test_cmd="true", out_dir=tempfile.mkdtemp()); self.assertEqual(r["decision"], "FULL REVIEW"); self.assertTrue(any("b.js" in x for x in r["reasons"]))
        wt, base = self.setup_repo(); self.fix(wt, "line5\n", "line5x\n")
        r = recheck.run("j", wt, base, self.F, test_cmd="true", out_dir=tempfile.mkdtemp()); self.assertEqual(r["decision"], "FULL REVIEW"); self.assertTrue(any("outside" in x for x in r["reasons"]))
    def test_large_fix_needs_full_review(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "\n".join(f"n{i}" for i in range(80)))
        r = recheck.run("j", wt, base, self.F, max_lines=60, test_cmd="true", out_dir=tempfile.mkdtemp()); self.assertEqual(r["decision"], "FULL REVIEW")
    def test_safety_gateway_seat_slices_always_full(self):
        for job, tags in (("seat-lock-fix", []), ("x", ["gateway"]), ("auth-x", []), ("plain", ["permission"])):
            wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "good()")
            r = recheck.run(job, wt, base, self.F, test_cmd="true", tags=tags, out_dir=tempfile.mkdtemp())
            self.assertEqual(r["decision"], "FULL REVIEW", job)
        wt, base = self.setup_repo(); os.makedirs(f"{wt}/services/mavlink-gateway"); open(f"{wt}/services/mavlink-gateway/g.py", "w").write("BAD_CALL()\n")
        sh(wt, "git", "add", "-A"); sh(wt, "git", "commit", "-qm", "g"); base = sh(wt, "git", "rev-parse", "HEAD")
        self.fix(wt, "BAD_CALL()", "ok()", "services/mavlink-gateway/g.py")
        F = [{"id": "F", "file": "services/mavlink-gateway/g.py", "lines": [1, 1], "checks": [{"grep": "BAD_CALL"}]}]
        self.assertEqual(recheck.run("plain", wt, base, F, test_cmd="true", out_dir=tempfile.mkdtemp())["decision"], "FULL REVIEW")
    def test_finding_without_machine_check_needs_full_review(self):
        wt, base = self.setup_repo(); self.fix(wt, "BAD_CALL()", "good()")
        F = [{"id": "F1", "file": "src/a.js", "lines": [195, 201]}]
        self.assertEqual(recheck.run("j", wt, base, F, test_cmd="true", out_dir=tempfile.mkdtemp())["decision"], "FULL REVIEW")


class Gatehook(unittest.TestCase):
    def test_slice_and_is_gate(self):
        sh = os.path.join(HERE, "..", "jobtools", "gatehook.sh")
        def run(*args):
            return subprocess.run(["bash", sh, *args], capture_output=True, text=True)
        r = run("is-gate", "rev-alf51-sim-ed"); self.assertEqual(r.returncode, 0)
        r = run("is-gate", "alf51-sim-ed"); self.assertNotEqual(r.returncode, 0)
        r = run("slice", "rev-alf51-sim-ed"); self.assertEqual(r.stdout.strip(), "alf51-sim-ed")
        r = run("slice", "ft-foo-composer-g2"); self.assertEqual(r.stdout.strip(), "foo")

    def test_harvest_findings_from_review(self):
        d = tempfile.mkdtemp()
        rev = os.path.join(d, "reviews"); os.makedirs(rev)
        open(os.path.join(rev, "rev-j.md"), "w").write(
            "VERDICT: FIX NEEDED\n\n```json\n"
            '[{"id": "F1", "file": "src/a.js", "lines": [10, 12], "checks": [{"grep": "BAD", "expect": "absent"}]}]\n'
            "```\n")
        env = os.environ.copy(); env["GATEHOOK_REVDIR"] = rev
        sh = os.path.join(HERE, "..", "jobtools", "gatehook.sh")
        r = subprocess.run(["bash", sh, "harvest", "j"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.load(open(os.path.join(rev, "rev-j.findings.json")))
        self.assertEqual(data[0]["id"], "F1")

    def test_maybe_pregate_skips_non_gate_and_honors_skip(self):
        sh = os.path.join(HERE, "..", "jobtools", "gatehook.sh")
        r = subprocess.run(["bash", sh, "maybe-pregate", "plain-build", "/tmp"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        r = subprocess.run(["bash", sh, "maybe-pregate", "rev-x", "/tmp"], capture_output=True, text=True,
                           env={**os.environ, "SKIP_PREGATE": "1"})
        self.assertEqual(r.returncode, 0)


class SlimDefault(unittest.TestCase):
    def test_jobprompt_doc_says_slim_is_default(self):
        src = open(os.path.expanduser("~/.local/bin/jobprompt")).read()
        self.assertIn("slim is the default", src)
        self.assertIn("--full", src)
        self.assertIn("Push allowed: NO", open(os.path.join(HERE, "..", "jobtools", "slimbrief.py")).read())

if __name__ == "__main__":
    unittest.main(verbosity=2)
