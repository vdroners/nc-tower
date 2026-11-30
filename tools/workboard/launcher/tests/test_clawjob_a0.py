#!/usr/bin/env python3
"""A0-4 tests for the repo copy of clawjob.

Classifier fixtures are synthetic. They follow the marker found in today's
failed runs (the phrase "incomplete or malformed tool call", and
"disposition": "empty") without copying log text. Job fixtures use a temp
HOME, a fake openclaw, and a fake gitleaks. They do not touch the live
launcher or the live jobs directories.
"""

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import tempfile
import unittest

LAUNCHER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAW = os.path.join(LAUNCHER, "clawjob")
PY = "/usr/bin/python3"

loader = importlib.machinery.SourceFileLoader("clawjob_a0", CLAW)
spec = importlib.util.spec_from_loader(loader.name, loader)
claw = importlib.util.module_from_spec(spec)
loader.exec_module(claw)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write_exe(path, body):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    os.chmod(path, stat.S_IRWXU)


def agent_json(provider, usage=None, last=None, turns=2, disposition=None):
    agent = {"provider": provider, "assistantTurns": turns}
    if usage is not None:
        agent["usage"] = usage
    if last is not None:
        agent["lastCallUsage"] = last
    meta = {"agentMeta": agent}
    if disposition:
        meta["terminalReply"] = {"disposition": disposition}
    return json.dumps({"result": {"meta": meta}})


class ClassifyTests(unittest.TestCase):
    def test_existing_labels_and_1305_guard(self):
        cases = [
            ("rate_limited", "Error: 429 Too Many Requests"),
            ("rate_limited", '{"ok": false, "error": {"type": "cli_error", "message": "Rate-limit recovery stopped after 9 automatic retries | 1305"}}'),
            ("rate_limited", "Error: provider overloaded"),
            ("rate_limited", "HTTP/1.1 503 Service Unavailable"),
            ("provider_timeout", "ETIMEDOUT"),
            ("provider_timeout", "timed out waiting for model"),
            ("provider_timeout", "gateway timeout"),
            ("none", "wrote /tmp/build-1305/out.log sha deadbeef1305cafebabe"),
            ("none", "processed 1305 files into /var/log/job-1305/trace.log"),
            ("none", "the timeout flag is 30"),
        ]
        for want, text in cases:
            got = claw.classify_attempt(text) or "none"
            self.assertEqual(want, got, text[:60])

    def test_bad_tool_marker_and_guards(self):
        phrase = "Provider returned an incomplete or malformed tool call"
        self.assertEqual("bad_tool_call", claw.classify_attempt(phrase))
        wrapped = json.dumps({"message": phrase})
        self.assertEqual("bad_tool_call", claw.classify_attempt(wrapped))
        self.assertEqual("rate_limited", claw.classify_attempt("429 Too Many Requests\n" + phrase))
        self.assertIsNone(claw.classify_attempt(
            'self.assertEqual("incomplete or malformed tool call", err)'))
        self.assertIsNone(claw.classify_attempt(
            'def test_bad_tool_call():\n    pytest "incomplete or malformed tool call"'))
        self.assertIsNone(claw.classify_attempt(
            "wrote /tmp/incomplete or malformed tool call/out.log"))
        self.assertIsNone(claw.classify_attempt(
            "sha deadbeefdeadbeefdeadbeefdeadbeef incomplete-or-malformed-tool-call"))

    def test_usage_prefers_run_total_over_last_call(self):
        full = {"input": 100, "output": 20, "cacheRead": 5, "cacheWrite": 1, "cost": {"total": 0}}
        last = {"input": 3, "output": 1, "cacheRead": 1, "cacheWrite": 0, "reasoningTokens": 4, "cost": {"total": 0}}
        text = agent_json("zai", usage=full, last=last, turns=8)
        provider, counts, partial, turns = claw.extract_attempt_usage(text)
        self.assertEqual("zai", provider)
        self.assertFalse(partial)
        self.assertEqual(100, counts["in"])
        self.assertEqual(8, turns)
        only_last = agent_json("gemini", last=last, turns=4)
        provider, counts, partial, turns = claw.extract_attempt_usage(only_last)
        self.assertEqual("gemini", provider)
        self.assertTrue(partial)
        self.assertEqual(3, counts["in"])
        self.assertEqual(4, counts["reasoning"])


class JobTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="wb-a0-claw-")
        self.runs = os.path.join(self.home, "runs")
        self.done = os.path.join(self.home, "done.log")
        self.notify = os.path.join(self.home, "notify")
        os.makedirs(self.runs)
        os.makedirs(self.notify)
        os.makedirs(os.path.join(self.home, ".openclaw"))
        with open(os.path.join(self.home, ".openclaw", ".env"), "w", encoding="utf-8") as handle:
            handle.write("\n")
        self.gitleaks = os.path.join(self.home, "gitleaks")
        write_exe(self.gitleaks, "#!/bin/bash\nexit 0\n")
        self.call_file = os.path.join(self.home, "calls")
        with open(self.call_file, "w", encoding="utf-8") as handle:
            handle.write("0\n")
        self.base_env = os.environ.copy()
        self.base_env.update({
            "HOME": self.home,
            "RUNS_DIR": self.runs,
            "CLAWJOB_DONE_LOG": self.done,
            "CLAWJOB_CLAUDE_NOTIFY_DIR": self.notify,
            "CLAWJOB_GITLEAKS": self.gitleaks,
            "CLAW_BACKOFF_BASE": "1",
            "CLAW_BACKOFF_CAP": "2",
            "CLAW_BACKOFF_TOTAL": "6",
            "CLAW_429_SLEEP": "0",
            "CLAW_WATCH_SEC": "0",
        })

    def fake_openclaw(self, body):
        path = os.path.join(self.home, "openclaw")
        write_exe(path, "#!/bin/bash\n" + body + "\n")
        self.base_env["CLAWJOB_OPENCLAW"] = path
        return path

    def run_job(self, name, extra, model="zai/glm-4.7-flash", floor=0):
        cmd = [PY, CLAW, "--name", name, "--prompt", "Title: t\nWhy: y\nhello",
               "--model", model, "--floor", str(floor), "--claude-notify", "--timeout", "30"]
        cmd.extend(extra)
        return subprocess.run(cmd, env=self.base_env, capture_output=True, text=True)

    def calls(self):
        with open(self.call_file, encoding="utf-8") as handle:
            return int(handle.read().strip() or "0")

    def job_json(self, name):
        with open(os.path.join(self.home, "claw-jobs", name + ".json"), encoding="utf-8") as handle:
            return json.load(handle)

    def run_record(self):
        files = [os.path.join(self.runs, name) for name in os.listdir(self.runs) if name.endswith(".json")]
        self.assertEqual(1, len(files), files)
        with open(files[0], encoding="utf-8") as handle:
            return json.load(handle)

    def test_requeue_ok_keeps_legacy_reason_and_skips_notify(self):
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            'echo \'{"ok":false,"error":{"message":"recovery stopped | 1305"}}\' >&2\n'
            "exit 1" % (self.call_file, self.call_file))
        proc = self.run_job("t-rq", ["--requeue-ok"])
        self.assertEqual(5, proc.returncode, proc.stderr[-300:])
        body = self.job_json("t-rq")
        self.assertEqual("requeued", body["status"])
        self.assertEqual("rate_limited", body["reason"])
        self.assertEqual("provider", body["reason_category"])
        self.assertEqual("rate_limit", body["reason_detail"])
        done = read(self.done).strip()
        self.assertIn("status=requeued reason=rate_limited", done)
        self.assertEqual(1, len(done.splitlines()))
        self.assertFalse(os.path.exists(os.path.join(self.notify, "t-rq.md")))

    def test_fail_fast_and_requeue_is_an_error(self):
        proc = self.run_job("t-both", ["--fail-fast", "--requeue-ok"])
        self.assertEqual(2, proc.returncode)
        self.assertIn("fail-fast", proc.stderr)
        self.assertIn("requeue-ok", proc.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "claw-jobs", "t-both.json")))

    def test_backoff_still_retries_without_fail_fast(self):
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            'if [ "$n" -ge 2 ]; then echo \'{"ok":true}\'; exit 0; fi\n'
            'echo \'{"ok":false,"error":{"message":"recovery stopped | 1305"}}\' >&2\n'
            "exit 1" % (self.call_file, self.call_file))
        proc = self.run_job("t-backoff", [])
        self.assertEqual(0, proc.returncode, proc.stderr[-400:])
        log = read(os.path.join(self.home, "claw-jobs", "t-backoff.log"))
        self.assertEqual(2, log.count("RATE-LIMITED attempt"))
        self.assertNotIn("FAIL-FAST:", log)
        self.assertGreaterEqual(self.calls(), 3)
        body = self.job_json("t-backoff")
        self.assertEqual("ok", body["status"])
        with open(self.done, encoding="utf-8") as handle:
            line = handle.read().strip()
        self.assertTrue(line.endswith("status=ok"), line)

    def test_fail_fast_rate_limit_timeout_and_bad_tool(self):
        specs = [
            ("t-ff-rl", "zai/glm-4.7-flash",
             "echo 'Error: 429 Too Many Requests' >&2; exit 1",
             3, "throttled", "rate_limited", "rate_limit"),
            ("t-ff-to", "gemini/gemini-3.5-flash-lite",
             "echo 'timed out waiting for model' >&2; exit 1",
             3, "throttled", "provider_timeout", "timeout"),
            ("t-ff-bt", "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
             "echo 'Provider returned an incomplete or malformed tool call'; exit 1",
             4, "failed", "bad_tool_call", "bad_tool_call"),
        ]
        for name, model, body, code, status, klass, detail in specs:
            with open(self.call_file, "w", encoding="utf-8") as handle:
                handle.write("0\n")
            with open(self.done, "w", encoding="utf-8") as handle:
                handle.write("")
            # one run record dir per case
            case_runs = os.path.join(self.home, "runs-" + name)
            os.makedirs(case_runs, exist_ok=True)
            self.base_env["RUNS_DIR"] = case_runs
            self.fake_openclaw(
                'n=$(cat "%s"); echo $((n+1)) > "%s"\n%s' % (self.call_file, self.call_file, body))
            proc = self.run_job(name, ["--fail-fast"], model=model)
            self.assertEqual(code, proc.returncode, name + " " + proc.stderr[-300:])
            self.assertEqual(1, self.calls(), name)
            log = read(os.path.join(self.home, "claw-jobs", name + ".log"))
            self.assertIn("FAIL-FAST: %s on %s after " % (klass, model), log)
            self.assertNotIn("backing off", log)
            self.assertNotIn("RATE-LIMITED", log)
            body_json = self.job_json(name)
            self.assertEqual(status, body_json["status"])
            self.assertEqual("provider", body_json["reason_category"])
            self.assertEqual(detail, body_json["reason_detail"])
            with open(self.done, encoding="utf-8") as handle:
                done = handle.read().strip().splitlines()
            self.assertEqual(1, len(done), done)
            self.assertIn("status=%s" % status, done[0])
            self.assertIn("reason=%s" % klass, done[0])
            self.assertTrue(os.path.isfile(os.path.join(self.notify, name + ".md")))
            records = [fn for fn in os.listdir(case_runs) if fn.endswith(".json")]
            self.assertEqual(1, len(records), name)
            with open(os.path.join(case_runs, records[0]), encoding="utf-8") as handle:
                rec = json.load(handle)
            self.assertEqual("openclaw", rec["builder"])
            self.assertEqual("build", rec["kind"])
            self.assertEqual(model, rec["model"])
            self.assertEqual(status, rec["status"])
            self.assertEqual({"category": "provider", "detail": detail}, rec["reason"])

    def test_fail_fast_does_not_change_openrouter_retry(self):
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            'echo \'HTTP/1.1 429 Too Many Requests\'; exit 1' % (self.call_file, self.call_file))
        proc = self.run_job("t-or", ["--fail-fast"], model="openrouter/particle-ai/particle-1:free")
        self.assertEqual(3, proc.returncode, proc.stderr[-300:])
        self.assertGreaterEqual(self.calls(), 2)
        log = read(os.path.join(self.home, "claw-jobs", "t-or.log"))
        self.assertNotIn("FAIL-FAST:", log)
        self.assertIn("2 identical 429s", log)

    def test_bad_tool_without_flag_does_not_retry_or_exit_4(self):
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            'echo \'Provider returned an incomplete or malformed tool call\'; exit 1'
            % (self.call_file, self.call_file))
        proc = self.run_job("t-bt", [])
        self.assertEqual(1, proc.returncode, proc.stderr[-300:])
        self.assertEqual(1, self.calls())
        body = self.job_json("t-bt")
        self.assertEqual("failed", body["status"])
        self.assertEqual("bad_tool_call", body["reason_detail"])
        log = read(os.path.join(self.home, "claw-jobs", "t-bt.log"))
        self.assertNotIn("FAIL-FAST:", log)

    def test_empty_reply_and_no_final_text(self):
        self.fake_openclaw('echo \'{"result":{"meta":{"terminalReply":{"disposition":"empty"}}}}\'; exit 1')
        proc = self.run_job("t-empty", [])
        self.assertEqual(1, proc.returncode, proc.stderr[-300:])
        body = self.job_json("t-empty")
        self.assertEqual("empty_reply", body["reason_detail"])
        self.assertEqual("provider", body["reason_category"])
        self.fake_openclaw("exit 1")
        # fresh runs dir so the empty-reply record is not mixed in
        case_runs = os.path.join(self.home, "runs-blank")
        os.makedirs(case_runs)
        self.base_env["RUNS_DIR"] = case_runs
        proc = self.run_job("t-blank", [])
        self.assertEqual(1, proc.returncode, proc.stderr[-300:])
        self.assertEqual("empty_reply", self.job_json("t-blank")["reason_detail"])

    def test_ok_with_no_commits_on_a_repo(self):
        src = os.path.join(self.home, "src")
        os.makedirs(src)
        subprocess.check_call(["git", "init", "-q", "-b", "main", src])
        subprocess.check_call(["git", "-C", src, "-c", "user.email=t@t", "-c", "user.name=t",
                                "commit", "-q", "--allow-empty", "-m", "base"])
        self.fake_openclaw("echo '{\"ok\":true}'; exit 0")
        proc = subprocess.run(
            [PY, CLAW, "--name", "t-nocommit", "--prompt", "hello", "--repo", src,
             "--model", "zai/glm-4.7-flash", "--floor", "0", "--claude-notify", "--timeout", "30"],
            env=self.base_env, capture_output=True, text=True)
        self.assertEqual(0, proc.returncode, proc.stderr[-400:])
        body = self.job_json("t-nocommit")
        self.assertEqual("ok", body["status"])
        self.assertEqual("code", body["reason_category"])
        self.assertEqual("no_commits", body["reason_detail"])
        with open(self.done, encoding="utf-8") as handle:
            line = handle.read().strip()
        self.assertTrue(line.endswith("status=ok"), line)
        rec = self.run_record()
        self.assertEqual(0, rec["commits_on_branch"])
        self.assertEqual({"category": "code", "detail": "no_commits"}, rec["reason"])

    def test_token_totals_sum_every_attempt_and_mark_partial(self):
        full = agent_json("zai", usage={"input": 10, "output": 2, "cacheRead": 4, "cacheWrite": 0, "cost": {"total": 0}},
                           last={"input": 1, "output": 1, "cacheRead": 0, "cacheWrite": 0}, turns=3)
        last_only = agent_json("zai", last={"input": 7, "output": 1, "cacheRead": 2, "cacheWrite": 0, "reasoningTokens": 5}, turns=4)
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            'if [ "$n" -ge 1 ]; then echo \'%s\'; exit 0; fi\n'
            'echo \'%s\'\n'
            'echo \'recovery stopped | 1305\' >&2\n'
            "exit 1" % (self.call_file, self.call_file, last_only.replace("'", "'\\''"), full.replace("'", "'\\''")))
        proc = self.run_job("t-tokens", [])
        self.assertEqual(0, proc.returncode, proc.stderr[-400:])
        rec = self.run_record()
        zai = rec["tokens"]["zai"]
        # attempt 1 full 10 (not the last-call 1) + attempt 2 partial 7
        self.assertEqual(17, zai["in"])
        self.assertEqual(3, zai["out"])
        self.assertTrue(zai["partial"])
        self.assertGreaterEqual(zai["calls"], 7)
        self.assertEqual(0, rec.get("cost_usd"))

    def test_gitleaks_block_records_guard(self):
        self.base_env.pop("CLAWJOB_GITLEAKS", None)
        proc = self.run_job("t-guard", [])
        self.assertEqual(4, proc.returncode, proc.stderr[-300:])
        body = self.job_json("t-guard")
        self.assertEqual("blocked-secret-scan", body["status"])
        self.assertEqual("stopped", body["reason_category"])
        self.assertEqual("by_guard", body["reason"])
        rec = self.run_record()
        self.assertEqual("blocked-secret-scan", rec["status"])
        self.assertEqual({"category": "stopped", "detail": "by_guard"}, rec["reason"])

    def test_denied_exec_reason(self):
        journal = os.path.join(self.home, "journal")
        write_exe(journal, "#!/bin/bash\nprintf '%s\\n' 'exec denied: allowlist miss' 'exec denied: allowlist miss' 'exec denied: allowlist miss'\n")
        self.base_env["CLAW_JOURNAL_CMD"] = journal
        self.fake_openclaw("sleep 30")
        proc = self.run_job("t-deny", ["--max-denied", "3"])
        self.assertEqual(1, proc.returncode, proc.stderr[-300:])
        body = self.job_json("t-deny")
        self.assertEqual("aborted_denied_execs", body["status"])
        self.assertEqual("harness", body["reason_category"])
        self.assertEqual("denied_execs", body["reason_detail"])

    def test_quota_abort_writes_run_record(self):
        # Pinned OpenRouter :free below the floor must leave a provider/quota record
        # and must not start the agent.
        self.base_env["CLAW_QUOTA_JSON"] = json.dumps({"remaining": 0})
        self.fake_openclaw(
            'n=$(cat "%s"); echo $((n+1)) > "%s"\n'
            "echo should-not-run; exit 0" % (self.call_file, self.call_file))
        proc = self.run_job(
            "t-quota", [], model="openrouter/particle-ai/particle-1:free", floor=8)
        self.assertEqual(1, proc.returncode, proc.stderr[-400:])
        self.assertIn("free quota too low", proc.stderr)
        self.assertEqual(0, self.calls())
        rec = self.run_record()
        self.assertEqual("throttled", rec["status"])
        self.assertEqual({"category": "provider", "detail": "quota"}, rec["reason"])
        self.assertEqual("openclaw", rec["builder"])
        self.assertEqual("openrouter/particle-ai/particle-1:free", rec["model"])
        self.assertTrue(rec.get("ended_at"))
        body = self.job_json("t-quota")
        self.assertEqual("throttled", body["status"])
        self.assertEqual("provider", body["reason_category"])
        self.assertEqual("quota", body["reason_detail"])

    def test_runrecord_failure_does_not_fail_the_job(self):
        self.base_env["RUNRECORD"] = os.path.join(self.home, "missing-runrecord.py")
        self.fake_openclaw("echo '{\"ok\":true}'; exit 0")
        proc = self.run_job("t-rr", [])
        self.assertEqual(0, proc.returncode, proc.stderr[-400:])
        self.assertIn("runrecord: start failed", proc.stderr)
        self.assertEqual("ok", self.job_json("t-rr")["status"])


if __name__ == "__main__":
    unittest.main()
