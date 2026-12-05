"""WP-S1 fix round 1 at the runner (rev-wp-s1 F1-F7, F9; line review X1-X3).

Each test names the item it pins (r1..r10). Synthetic fixtures only: probes,
the launcher, the git head reader and the wake notifier are injected. No test
reaches the real webhook, the real gateway or a real approval file.
"""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pipeline  # noqa: E402
import runner  # noqa: E402
import test_runner  # noqa: E402
import test_runner_s1 as s1  # noqa: E402  (module import: its classes are not re-collected)

NOW = s1.NOW
resolve_until = s1.resolve_until
HEAD_A = "a" * 40
HEAD_B = "b" * 40
HEAD_T = "c" * 40
SECRET = "sk-FAKEabcdef0123456789"


def iso_plus00(epoch):
    """The collector's overage until form (accounts._iso)."""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


class FixBase(s1.S1Base):
    def setUp(self):
        test_runner.RunnerTest.setUp(self)
        self.live_heads = {"gcs": HEAD_A, "tower": HEAD_T}
        self.head_calls = []
        self.cfg.head_reader = self._head
        self.cfg.repo_paths = {"gcs": self.tmp / "repo-gcs", "tower": self.tmp / "repo-tower"}
        self.notices = []
        self.cfg.notify = self._notify
        self.cfg.triage_dir.mkdir(parents=True, exist_ok=True)

    def _head(self, name, path):
        self.head_calls.append((name, str(path)))
        return self.live_heads.get(name)

    def _notify(self, **kwargs):
        self.notices.append(kwargs)
        return 200

    def board(self, heads=None, flags=None, accounts=None):
        heads = {"gcs": HEAD_A, "tower": HEAD_T} if heads is None else heads
        repos = {}
        for name, ahead in (("gcs", 3), ("tower", 1)):
            repos[name] = {"ahead": ahead}
            if heads.get(name, "absent") != "absent":
                repos[name]["head"] = heads.get(name)
        payload = {
            "schema": 1,
            "generated_at": "2023-11-14T22:13:20Z",
            "items": [],
            "queues": [],
            "needs_sarge": [],
            "pushdeploy": {"enabled": False, "last_result": "ok", "repos": repos, "flags": {},
                           "blocked_since": {}},
            "triage": {"flags": flags if flags is not None else []},
            "accounts": accounts if accounts is not None else [
                {"id": "p1", "plan": "Team", "overage": {"capable": False, "state": "never"}},
                {"id": "p2", "plan": "Pro", "overage": {"capable": True, "state": "off"}},
                {"id": "codex", "plan": "Codex", "overage": {"capable": True, "state": "off"}},
            ],
        }
        self.board_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    confirmed = s1.RunnerS1Test.confirmed
    mirror = s1.RunnerS1Test.mirror

    def approval(self, account="p2"):
        path = self.cfg.approvals_dir / f"overage-{account}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def plant_approval(self, until_epoch, account="p2"):
        """The exact file the runner writes (WP-S2 fix r1: the board asks the guards' reader,
        which accepts only the runner payload)."""
        until = datetime.fromtimestamp(until_epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        at = min(NOW, until_epoch - 60)
        record = {"args": {"account": account, "until": until}, "user": "sarge", "reason": None}
        runner.write_approval(self.cfg.approvals_dir / f"overage-{account}.json",
                              runner._overage_payload(None, record, until_epoch, at))
        return until

    def on_accounts(self, until_epoch, account="p2"):
        state = "on"
        rows = [
            {"id": "p1", "plan": "Team", "overage": {"capable": False, "state": "never"}},
            {"id": "p2", "plan": "Pro", "overage": {"capable": True, "state": "off"}},
            {"id": "codex", "plan": "Codex", "overage": {"capable": True, "state": "off"}},
        ]
        for row in rows:
            if row["id"] == account:
                row["overage"] = {"capable": True, "state": state, "until": iso_plus00(until_epoch)}
        return rows

    def flag_file(self, name="PUSHDEPLOY-gcs-held.md", mtime=NOW - 3600):
        path = self.cfg.triage_dir / name
        path.write_text("held\n", encoding="utf-8")
        os.utime(path, (mtime, mtime))
        return path, {"id": name[:-3].lower(), "kind": "pushdeploy", "since": pipeline._when(mtime)[1]}


# ---------------------------------------------------------------- R1 head

class R1HeadTest(FixBase):
    def test_r1_same_ahead_new_head_is_stale_preview(self):
        self.board()
        rec = self.confirmed("pushdeploy_run_now", {"repo": "gcs"})
        self.board(heads={"gcs": HEAD_B, "tower": HEAD_T})  # same ahead count, new commit
        self.live_heads["gcs"] = HEAD_B
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_preview")
        self.assertEqual(self.argvs, [])

    def test_r1_missing_head_refuses_at_preview_and_runner(self):
        for heads in ({"gcs": "absent", "tower": HEAD_T}, {"gcs": None, "tower": HEAD_T}):
            self.board(heads=heads)
            mod = runner.allowlist()
            data = runner._load_board(self.cfg)["data"]
            preview = mod.build_preview({"verb": ["pushdeploy_run_now"], "repo": ["gcs"]}, data, now=NOW)
            self.assertEqual((preview.get("reason"), preview.get("http")), ("head_not_reported", 409))
        rec = self.record("pushdeploy_run_now", {"repo": "gcs"}, confirm_text="run gcs now",
                          preview_hash="0" * 64, preview_at="2023-11-14T22:13:20Z")
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "head_not_reported")
        self.assertEqual(self.argvs, [])

    def test_r1_head_moved_between_confirm_and_launch_refuses_stale_head(self):
        self.board()
        rec = self.confirmed("pushdeploy_run_now", {"repo": "gcs"})
        self.live_heads["gcs"] = HEAD_B  # main moved after the collector pass
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_head")
        self.assertEqual(self.argvs, [])
        self.assertEqual(self.launches, [])
        self.assertEqual(self.head_calls[-1][0], "gcs")

    def test_r1_unreadable_repo_refuses_head_unavailable(self):
        self.board()
        self.cfg.head_reader = None  # the real git reader
        self.cfg.repo_paths = {"gcs": self.tmp / "no-such-repo", "tower": self.tmp / "no-such-repo"}
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}))
        self.assertEqual(outcome["reason"], "head_unavailable")
        self.assertEqual(self.argvs, [])

    def test_r1_real_git_head_matches_launches_and_audits_head(self):
        repo = self.tmp / "repo-gcs"
        repo.mkdir()
        test_git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(test_git + ["init", "-q", "-b", "main"], check=True, capture_output=True)
        (repo / "f").write_text("1", encoding="utf-8")
        subprocess.run(test_git + ["add", "f"], check=True, capture_output=True)
        subprocess.run(test_git + ["commit", "-q", "-m", "x"], check=True, capture_output=True)
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "main"], check=True,
                             capture_output=True, text=True).stdout.strip()
        self.cfg.head_reader = None
        self.cfg.repo_paths = {"gcs": repo, "tower": self.tmp / "none"}
        self.board(heads={"gcs": sha, "tower": HEAD_T})
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["result"]["head"], sha)
        self.assertNotIn(sha, "\0".join(self.argvs[0]))
        self.assertEqual(self.audit()[-1]["result"]["head"], sha)
        self.assertEqual(self.mirror()[-1]["detail"]["head"], sha)

    def test_r1_config_repo_paths_default_and_env(self):
        cfg = runner.config_from_env({"HOME": str(self.tmp)}, home=self.tmp)
        self.assertEqual(cfg.repo_paths, {"gcs": Path("/media/4TB/nc-gcs"), "tower": Path("/media/4TB/nc-tower")})
        cfg = runner.config_from_env({"HOME": str(self.tmp), "WORKBOARD_REPO_GCS": "/x/g",
                                      "WORKBOARD_REPO_TOWER": "/x/t"}, home=self.tmp)
        self.assertEqual(cfg.repo_paths, {"gcs": Path("/x/g"), "tower": Path("/x/t")})


# ---------------------------------------------------------------- R2 replay

class R2ReplayTest(FixBase):
    def submit(self, body, at):
        mod = runner.allowlist()
        return mod.submit_command(body, commands_dir=self.commands, now=lambda: at,
                                  board_loader=lambda: runner._load_board(self.cfg)["data"])

    def run_now_body(self, key="replay-k1"):
        self.board()
        mod = runner.allowlist()
        preview = mod.build_preview({"verb": ["pushdeploy_run_now"], "repo": ["gcs"]},
                                    runner._load_board(self.cfg)["data"], now=NOW)
        self.assertTrue(preview["ok"], preview)
        return {"verb": "pushdeploy_run_now", "args": {"repo": "gcs"}, "user": "sarge",
                "idempotency_key": key, "confirm_text": preview["phrase"],
                "preview_hash": preview["preview_hash"], "preview_at": preview["preview_at"]}

    def test_r2_replay_after_completion_returns_same_uuid_and_runs_once(self):
        body = self.run_now_body()
        first = self.submit(body, NOW)
        self.assertTrue(first["ok"], first)
        outcomes = runner.process_pending(self.cfg)
        self.assertTrue(outcomes[0]["ok"], outcomes)
        again = self.submit(body, NOW + 120)
        self.assertEqual(again["uuid"], first["uuid"])
        self.assertTrue(again["idempotent"])
        self.assertEqual(list((self.commands / "pending").glob("*.json")), [])
        self.assertEqual(runner.process_pending(self.cfg), [])
        self.assertEqual(len(self.argvs), 1)
        done = json.loads((self.commands / "done" / f"{first['uuid']}.json").read_text(encoding="utf-8"))
        self.assertEqual(done["idempotency_key"], "replay-k1")
        self.assertEqual(done["requested_at"], runner._iso(NOW))
        status = runner.allowlist().command_status(first["uuid"], commands_dir=self.commands)
        self.assertEqual(status["state"], "done")
        self.assertNotIn("idempotency_key", json.dumps(status))
        self.assertNotIn("requested_at", status)

    def test_r2_refused_command_replays_its_refusal(self):
        self.cfg.kill_switch.write_text("off\n", encoding="utf-8")
        body = {"verb": "pushdeploy_pause", "args": {}, "user": "sarge", "idempotency_key": "replay-k2",
                "confirm_text": ""}
        first = self.submit(body, NOW)
        runner.process_pending(self.cfg)
        again = self.submit(body, NOW + 300)
        self.assertEqual((again["uuid"], again["idempotent"]), (first["uuid"], True))
        status = runner.allowlist().command_status(first["uuid"], commands_dir=self.commands)
        self.assertEqual((status["state"], status["reason"]), ("refused", "kill_switch"))
        self.assertEqual(list((self.commands / "pending").glob("*.json")), [])

    def test_r2_after_ten_minutes_a_new_submit_is_allowed(self):
        body = self.run_now_body(key="replay-k3")
        first = self.submit(body, NOW)
        runner.process_pending(self.cfg)
        body2 = dict(body)
        later = NOW + 601
        mod = runner.allowlist()
        preview = mod.build_preview({"verb": ["pushdeploy_run_now"], "repo": ["gcs"]},
                                    runner._load_board(self.cfg)["data"], now=later)
        body2.update(preview_hash=preview["preview_hash"], preview_at=preview["preview_at"])
        second = self.submit(body2, later)
        self.assertTrue(second["ok"], second)
        self.assertFalse(second["idempotent"])
        self.assertNotEqual(second["uuid"], first["uuid"])


# ---------------------------------------------------------------- R3 clear flag source

class R3ClearFlagTest(FixBase):
    def test_r3_replaced_flag_is_refused_and_not_renamed(self):
        path, row = self.flag_file()
        self.board(flags=[row])
        rec = self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]})
        path.unlink()
        path.write_text("a new problem\n", encoding="utf-8")
        os.utime(path, (NOW - 60, NOW - 60))  # same name, new file
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "flag_replaced")
        self.assertEqual(path.read_text(encoding="utf-8"), "a new problem\n")
        self.assertEqual(list(self.cfg.triage_dir.glob("*.cleared-*")), [])

    def test_r3_same_file_is_cleared(self):
        path, row = self.flag_file()
        self.board(flags=[row])
        name, outcome = self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertFalse(path.exists())
        self.assertEqual(len(list(self.cfg.triage_dir.glob("PUSHDEPLOY-gcs-held.md.cleared-*-board"))), 1)

    def test_r3_missing_or_unparseable_since_is_refused(self):
        for n, since in enumerate((None, "4:12 PM", "2023-11-14T21:13:20")):  # none, junk, no offset
            path, row = self.flag_file()
            if since is None:
                del row["since"]
            else:
                row["since"] = since
            self.board(flags=[row])
            name, outcome = self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]},
                                                        idempotency_key=f"s-{n}"))
            self.assertEqual(outcome["reason"], "flag_since_unknown", since)
            self.assertTrue(path.exists())
            self.assertEqual(list(self.cfg.triage_dir.glob("*.cleared-*")), [])


# ---------------------------------------------------------------- R4 overage revalidation

class R4OverageTest(FixBase):
    def test_r4_second_approval_on_the_same_preview_is_stale(self):
        self.board()
        first = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                               idempotency_key="o-1")
        second = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+3h")},
                                idempotency_key="o-2")
        name, outcome = self.run_one(first)
        self.assertTrue(outcome["ok"], outcome)
        name, outcome = self.run_one(second)
        self.assertEqual(outcome["reason"], "stale_overage")
        self.assertEqual(self.approval()["until"], resolve_until("@+2h"))
        self.assertTrue((self.cfg.approvals_dir / ".overage.lock").exists())

    def test_r4_lapsed_live_file_vs_board_on_is_refused(self):
        self.board(accounts=self.on_accounts(NOW + 3600))
        self.plant_approval(NOW - 60)  # lapsed on the host; the board still says on
        before = (self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8")
        rec = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+3h")})
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_overage")
        self.assertEqual((self.cfg.approvals_dir / "overage-p2.json").read_text(encoding="utf-8"), before)

    def test_r4_matching_state_writes(self):
        self.board(accounts=self.on_accounts(NOW + 3600))
        self.plant_approval(NOW + 3600)
        name, outcome = self.run_one(self.confirmed("approve_overage",
                                                    {"account": "p2", "until": resolve_until("@+3h")}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["outcome"], "adjusted")
        self.assertEqual(self.approval()["until"], resolve_until("@+3h"))

    def test_r4_revoke_still_works_under_the_lock(self):
        self.plant_approval(NOW + 3600)
        name, outcome = self.run_one(self.record("revoke_overage", {"account": "p2"}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertIsNone(self.approval())
        self.assertTrue((self.cfg.approvals_dir / ".overage.lock").exists())


# ---------------------------------------------------------------- R5 flight guard

class R5FlightTest(FixBase):
    def cases(self):
        path, row = self.flag_file()
        self.board(flags=[row])
        return [
            ("pushdeploy_resume", lambda k: self.confirmed("pushdeploy_resume", {}, idempotency_key=k),
             lambda: self.cfg.pushdeploy_enabled.exists()),
            ("pushdeploy_clear_flag",
             lambda k: self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}, idempotency_key=k),
             lambda: not path.exists()),
            ("approve_overage",
             lambda k: self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                                      idempotency_key=k),
             lambda: self.approval() is not None),
        ]

    def test_r5_open_or_unknown_flight_session_refuses_each_new_write(self):
        for verb, make, happened in self.cases():
            for n, (result, reason) in enumerate((((False, "flight_session_open"), "flight_session_open"),
                                                  (None, "flight_probe_unknown"),
                                                  ((False, "flight_probe_missing"), "flight_probe_missing"))):
                self.flight_result = result
                name, outcome = self.run_one(make(f"{verb}-{n}"))
                self.assertEqual(outcome["reason"], reason, verb)
                self.assertFalse(happened(), verb)
        self.assertEqual(self.argvs, [])

    def test_r5_clear_probe_lets_each_through(self):
        for verb, make, happened in self.cases():
            self.flight_result = (True, "ok")
            name, outcome = self.run_one(make(f"{verb}-ok"))
            self.assertTrue(outcome["ok"], (verb, outcome))
            self.assertTrue(happened(), verb)

    def test_r5_pause_revoke_shorten_run_with_an_open_session(self):
        self.flight_result = (False, "flight_session_open")
        self.armed_result = (False, "not_safe")
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        self.cfg.pushdeploy_enabled.write_text("", encoding="utf-8")
        name, outcome = self.run_one(self.record("pushdeploy_pause", {}, idempotency_key="p"))
        self.assertTrue(outcome["ok"], outcome)
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        name, outcome = self.run_one(self.confirmed("shorten_overage",
                                                    {"account": "p2", "until": resolve_until("@+1h")},
                                                    idempotency_key="s"))
        self.assertTrue(outcome["ok"], outcome)
        name, outcome = self.run_one(self.record("revoke_overage", {"account": "p2"}, idempotency_key="r"))
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(self.flight_calls, [])
        self.assertEqual(self.armed_calls, [])


# ---------------------------------------------------------------- R6 files and audit

def _group_rw(path):
    mode = os.stat(path).st_mode
    return bool(mode & stat.S_IRGRP) and bool(mode & stat.S_IWGRP) and not mode & stat.S_IROTH


class R6FilesAuditTest(FixBase):
    def test_r6a_runner_reads_a_sidecar_file_written_under_umask_077(self):
        self.board()
        mod = runner.allowlist()
        old = os.umask(0o077)
        try:
            result = mod.submit_command({"verb": "pushdeploy_pause", "args": {}, "user": "sarge",
                                         "idempotency_key": "um-1", "confirm_text": ""},
                                        commands_dir=self.commands, now=lambda: NOW)
            pending = self.commands / "pending" / f"{result['uuid']}.json"
            self.assertTrue(_group_rw(pending), oct(os.stat(pending).st_mode))
            self.assertTrue(_group_rw(runner.allowlist().audit_mirror_path(self.commands)))
            outcomes = runner.process_pending(self.cfg)
        finally:
            os.umask(old)
        self.assertTrue(outcomes[0]["ok"], outcomes)
        done = self.commands / "done" / f"{result['uuid']}.json"
        self.assertTrue(_group_rw(done), oct(os.stat(done).st_mode))
        self.assertTrue(_group_rw(self.cfg.audit_mirror))

    def test_r6b_failed_mirror_append_returns_false_and_logs_one_fixed_line(self):
        mod = runner.allowlist()
        self.assertIs(mod.append_audit(self.tmp / "ok.jsonl", {"outcome": "ok"}), True)
        self.cfg.audit_mirror = self.tmp / "mirror-is-a-dir"
        self.cfg.audit_mirror.mkdir()
        self.assertIs(mod.append_audit(self.cfg.audit_mirror, {"outcome": "ok"}), False)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            name, outcome = self.run_one(self.record("pushdeploy_pause", {}, reason=SECRET))
        self.assertTrue(outcome["ok"], outcome)
        self.assertIn("workboard-runner: audit mirror append failed", err.getvalue())
        self.assertNotIn(SECRET, err.getvalue())
        self.assertNotIn("pushdeploy_pause", err.getvalue())

    def _sidecar_line(self, **fields):
        runner.allowlist().append_audit(self.cfg.audit_mirror, {"at": "2023-11-14T22:13:20Z", **fields})

    def canonical_sidecar(self):
        return [line for line in self.audit() if line.get("source") == "sidecar"]

    def test_r6c_ingest_once_resume_from_cursor_mask_and_skip_runner_lines(self):
        self._sidecar_line(source="sidecar", verb="approve_overage", outcome="refused", reason="never_account",
                           user="sarge")
        self._sidecar_line(source="runner", verb="pushdeploy_pause", outcome="ok", uuid="runner-only-uuid")
        self._sidecar_line(source="sidecar", verb="revoke_overage", outcome="queued", args={"x": SECRET})
        with open(self.cfg.audit_mirror, "a", encoding="utf-8") as fh:
            fh.write('{"source":"sidecar","outcome":"refused","note":"free text here","confirm_text":"x"}\n')
            fh.write("not json\n")
        runner.process_pending(self.cfg)
        got = self.canonical_sidecar()
        self.assertEqual([g.get("verb") for g in got], ["approve_overage", "revoke_overage", None])
        raw = self.cfg.audit_log.read_text(encoding="utf-8")
        self.assertNotIn(SECRET, raw)
        self.assertNotIn("free text here", raw)
        self.assertNotIn("runner-only-uuid", raw)
        for line in got:
            self.assertLessEqual(set(line), set(runner.allowlist().AUDIT_KEYS))
        runner.process_pending(self.cfg)  # no new mirror lines: nothing re-ingested
        self.assertEqual(len(self.canonical_sidecar()), 3)
        self._sidecar_line(source="sidecar", verb="pushdeploy_pause", outcome="queued")
        runner.process_pending(self.cfg)
        self.assertEqual([g.get("verb") for g in self.canonical_sidecar()][-1], "pushdeploy_pause")
        self.assertEqual(len(self.canonical_sidecar()), 4)
        # A rotated (shrunk) mirror is read from the start, once.
        self.cfg.audit_mirror.write_text("", encoding="utf-8")
        self._sidecar_line(source="sidecar", verb="ack_problem", outcome="queued")
        runner.process_pending(self.cfg)
        runner.process_pending(self.cfg)
        self.assertEqual([g.get("verb") for g in self.canonical_sidecar()][-1], "ack_problem")
        self.assertEqual(len(self.canonical_sidecar()), 5)
        cursor = self.cfg.audit_mirror.parent / ".audit-ingest.cursor"
        self.assertTrue(cursor.is_file())

    def test_r6c_cursor_survives_a_restart(self):
        self._sidecar_line(source="sidecar", verb="ack_problem", outcome="queued")
        runner.process_pending(self.cfg)
        self.cfg = runner.Config(**{**self.cfg.__dict__})  # a fresh runner process, same files
        runner.process_pending(self.cfg)
        self.assertEqual(len(self.canonical_sidecar()), 1)

    def test_r6e_unwritable_canonical_log_refuses_mutating_verbs(self):
        path, row = self.flag_file()
        self.board(flags=[row])
        blocker = self.tmp / "not-a-dir"
        blocker.write_text("x", encoding="utf-8")
        recs = [
            self.confirmed("pushdeploy_resume", {}, idempotency_key="e1"),
            self.confirmed("pushdeploy_run_now", {"repo": "gcs"}, idempotency_key="e2"),
            self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}, idempotency_key="e3"),
            self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                           idempotency_key="e4"),
        ]
        self.cfg.audit_log = blocker / "workboard-audit.log"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for rec in recs:
                name, outcome = self.run_one(rec)
                self.assertEqual(outcome["reason"], "audit_unavailable", rec["verb"])
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        self.assertEqual(self.argvs, [])
        self.assertTrue(path.exists())
        self.assertIsNone(self.approval())

    def test_r6e_pause_revoke_shorten_run_with_the_sink_down(self):
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        shorten = self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+1h")},
                                 idempotency_key="d2")
        blocker = self.tmp / "not-a-dir"
        blocker.write_text("x", encoding="utf-8")
        self.cfg.audit_log = blocker / "workboard-audit.log"
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        self.cfg.pushdeploy_enabled.write_text("", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            name, outcome = self.run_one(self.record("pushdeploy_pause", {}, idempotency_key="d1"))
            self.assertTrue(outcome["ok"], outcome)
            name, outcome = self.run_one(shorten)
            self.assertTrue(outcome["ok"], outcome)
            name, outcome = self.run_one(self.record("revoke_overage", {"account": "p2"}, idempotency_key="d3"))
            self.assertTrue(outcome["ok"], outcome)
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        self.assertIsNone(self.approval())

    def test_r6e_started_line_precedes_the_outcome(self):
        self.board()
        name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}))
        self.assertTrue(outcome["ok"], outcome)
        lines = [line for line in self.audit() if line.get("uuid") == name]
        self.assertEqual([line["outcome"] for line in lines], ["started", "ok"])


# ---------------------------------------------------------------- R7 shorten

class R7ShortenTest(FixBase):
    def test_r7_shorten_with_armed_aircraft_and_open_flight_one_confirm(self):
        self.armed_result = (False, "not_safe")
        self.flight_result = (False, "flight_session_open")
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        mod = runner.allowlist()
        preview = mod.build_preview({"verb": ["shorten_overage"], "account": ["p2"],
                                     "until": [resolve_until("@+1h")]},
                                    runner._load_board(self.cfg)["data"], now=NOW)
        self.assertEqual((preview["class"], preview["confirm"], preview["phrase"]), ("C1", "single", None))
        self.assertEqual(preview["facts"]["direction"], "shorter")
        rec = self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+1h")})
        self.assertEqual(rec["confirm_text"], "")
        name, outcome = self.run_one(rec)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["outcome"], "adjusted")
        self.assertEqual(self.approval()["until"], resolve_until("@+1h"))
        self.assertEqual(self.mirror()[-1]["outcome"], "adjusted")

    def test_r7_extension_or_creation_via_shorten_is_refused(self):
        for accounts, plant, reason_key in (
            (self.on_accounts(NOW + 3600), NOW + 3600, "ext"),
            (None, None, "new"),
        ):
            self.board(accounts=accounts)
            if plant:
                self.plant_approval(plant)
            mod = runner.allowlist()
            preview = mod.build_preview({"verb": ["shorten_overage"], "account": ["p2"],
                                         "until": [resolve_until("@+2h")]},
                                        runner._load_board(self.cfg)["data"], now=NOW)
            self.assertEqual(preview.get("reason"), "not_a_shortening", reason_key)
            rec = self.record("shorten_overage", {"account": "p2", "until": resolve_until("@+2h")},
                              preview_hash="0" * 64, preview_at="2023-11-14T22:13:20Z",
                              idempotency_key="x-" + reason_key)
            name, outcome = self.run_one(rec)
            self.assertEqual(outcome["reason"], "not_a_shortening", reason_key)
        self.assertIsNone(self.approval("codex"))

    def test_r7_handler_refuses_when_live_approval_is_not_longer(self):
        # Board and file agree, but the request is not earlier than the live until.
        self.board(accounts=self.on_accounts(NOW + 3600))
        self.plant_approval(NOW + 3600)
        with self.assertRaises(runner.Refuse) as ctx:
            runner._do_shorten_overage(self.cfg, self.record("shorten_overage",
                                                             {"account": "p2", "until": resolve_until("@+2h")}),
                                       runner._load_board(self.cfg))
        self.assertEqual(ctx.exception.reason, "not_a_shortening")

    def test_r7_stale_live_approval_is_refused(self):
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        rec = self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+1h")})
        self.plant_approval(NOW + 2 * 3600)  # changed on the host after the preview
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_overage")
        self.assertEqual(self.approval()["until"], resolve_until("@+2h"))

    def test_r7_p1_and_missing_hash_refused(self):
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.plant_approval(NOW + 3 * 3600)
        name, outcome = self.run_one(self.record("shorten_overage", {"account": "p1",
                                                                     "until": resolve_until("@+1h")}))
        self.assertEqual(outcome["reason"], "never_account")
        rec = self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+1h")},
                             idempotency_key="nh")
        del rec["preview_hash"], rec["preview_at"]
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "preview_required")
        self.assertEqual(self.approval()["until"], resolve_until("@+3h"))


# ---------------------------------------------------------------- R8 wake notice

class R8WakeTest(FixBase):
    def payload_text(self):
        return json.dumps(self.notices)

    def one(self, status):
        self.assertEqual(len(self.notices), 1, self.notices)
        note = self.notices[0]
        self.assertEqual(note["job"], "workboard")
        self.assertEqual(note["status"], status)
        self.assertEqual(note["notify_file"], str(self.cfg.audit_log))
        self.assertIs(note["extra"]["wake"], True)
        self.assertEqual(len(note["extra"]["wake_lines"]), 1)
        self.notices.clear()
        return note

    def test_r8_approval_adjustment_shorten_resume_run_now_notify_once(self):
        self.board()
        free = "please hurry " + SECRET
        self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")},
                                    idempotency_key="w1", reason=free, note=free))
        note = self.one("approval")
        self.assertIn("approve_overage", note["summary"])
        self.assertIn("p2", note["summary"])
        self.assertIn(resolve_until("@+1h"), note["summary"])
        self.board(accounts=self.on_accounts(NOW + 3600))
        self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+3h")},
                                    idempotency_key="w2", reason=free))
        self.assertIn("adjusted", self.one("approval")["summary"])
        self.board(accounts=self.on_accounts(NOW + 3 * 3600))
        self.run_one(self.confirmed("shorten_overage", {"account": "p2", "until": resolve_until("@+2h")},
                                    idempotency_key="w3", reason=free))
        self.assertIn("shorten_overage", self.one("approval")["summary"])
        self.board()
        self.run_one(self.confirmed("pushdeploy_resume", {}, idempotency_key="w4", reason=free))
        self.one("approval")
        self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}, idempotency_key="w5", note=free))
        self.one("approval")

    def test_r8_refused_c3_notifies_once_with_reason_word_and_no_free_text(self):
        self.board()
        self.armed_result = (False, "not_safe")
        free = "my reason " + SECRET
        self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")},
                                    reason=free, note=free))
        note = self.one("refused")
        self.assertIn("not_safe", note["summary"])
        self.assertIn("not_safe", note["extra"]["wake_lines"][0])
        self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}, idempotency_key="w6", reason=free))
        self.one("refused")
        self.run_one(self.confirmed("pushdeploy_resume", {}, idempotency_key="w7", reason=free))
        self.one("refused")
        self.assertNotIn("my reason", self.payload_text())

    def test_r8_free_text_never_in_payload(self):
        self.board()
        free = "do it now " + SECRET
        self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")},
                                    reason=free, note=free))
        self.armed_result = (False, "not_safe")
        self.run_one(self.confirmed("pushdeploy_resume", {}, idempotency_key="f2", reason=free, note=free))
        text = self.payload_text()
        self.assertEqual(len(self.notices), 2)
        self.assertNotIn("do it now", text)
        self.assertNotIn(SECRET, text)

    def test_r8_pause_revoke_clear_and_c0_c1_do_not_notify(self):
        path, row = self.flag_file()
        self.board(flags=[row])
        self.run_one(self.record("pushdeploy_pause", {}, idempotency_key="n1"))
        self.run_one(self.record("revoke_overage", {"account": "p2"}, idempotency_key="n2"))
        self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}, idempotency_key="n3"))
        self.run_one(self.record("ack_problem", {"item": "nothing"}, idempotency_key="n4"))
        self.armed_result = (False, "not_safe")
        self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": row["id"]}, idempotency_key="n5"))
        self.assertEqual(self.notices, [])

    def test_r8_notifier_that_raises_does_not_change_the_outcome(self):
        self.board()

        def boom(**kwargs):
            raise RuntimeError("webhook down https://hook.invalid/secret-key")

        self.cfg.notify = boom
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(self.cfg.pushdeploy_enabled.exists())
        self.assertIn("workboard-runner: wake notice failed", err.getvalue())
        self.assertNotIn("hook.invalid", err.getvalue())

    def test_r8_default_notifier_loads_jobqueue_by_path(self):
        self.board()
        seen = self.tmp / "seen.json"
        fake = self.tmp / "fake-jobqueue"
        fake.write_text(
            "import json\n"
            "def notify_webhook(job, status, summary, notify_file, finished_at=None, header_mode='bearer', extra=None):\n"
            f"    open({str(seen)!r}, 'w').write(json.dumps(dict(job=job, status=status, summary=summary,"
            " notify_file=notify_file, extra=extra)))\n"
            "    return 200\n",
            encoding="utf-8",
        )
        self.cfg.notify = None
        self.cfg.jobqueue = str(fake)
        name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}))
        self.assertTrue(outcome["ok"], outcome)
        got = json.loads(seen.read_text(encoding="utf-8"))
        self.assertEqual((got["job"], got["status"]), ("workboard", "approval"))
        self.assertEqual(got["notify_file"], str(self.cfg.audit_log))
        self.assertTrue(got["extra"]["wake"])

    def test_r8_config_jobqueue_default_and_env(self):
        cfg = runner.config_from_env({"HOME": str(self.tmp)}, home=self.tmp)
        self.assertEqual(cfg.jobqueue, str(self.tmp / ".local" / "bin" / "jobqueue"))
        cfg = runner.config_from_env({"HOME": str(self.tmp), "WORKBOARD_JOBQUEUE": "/x/jq"}, home=self.tmp)
        self.assertEqual(cfg.jobqueue, "/x/jq")
        self.assertIsNone(cfg.notify)


# ---------------------------------------------------------------- R9 redirects

class _Redirect(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):  # noqa: N802
        _Redirect.hits.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/api/flights/active"):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere")
            self.end_headers()
            return
        body = b'{"flights": []}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class R9RedirectTest(FixBase):
    def test_r9_default_opener_does_not_follow_a_redirect(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Redirect)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            env = self.tmp / "gcs.env"
            env.write_text("GATEWAY_SERVICE_TOKEN=tok-FAKE-redirect\n", encoding="utf-8")
            self.cfg.gateway_env = str(env)
            self.cfg.gateway_url = f"http://127.0.0.1:{httpd.server_address[1]}"
            _Redirect.hits.clear()
            ok, why = runner.gateway_flight_check(self.cfg)
        finally:
            httpd.shutdown()
            thread.join(timeout=5)
        self.assertEqual((ok, why), (False, "flight_probe_unknown"))
        self.assertEqual([h[0] for h in _Redirect.hits], ["/api/flights/active"])

    def test_r9_injected_302_is_refused(self):
        (ok, why), _seen = s1.RunnerS1Test._gateway(self, status=302)
        self.assertEqual((ok, why), (False, "flight_probe_unknown"))


# ---------------------------------------------------------------- R10 order

class R10OrderTest(FixBase):
    def test_r10_approve_then_revoke_in_opposite_uuid_order_ends_revoked(self):
        self.board()
        approve = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                                 idempotency_key="ord-1", requested_at="2023-11-14T22:13:10Z")
        revoke = self.record("revoke_overage", {"account": "p2"}, idempotency_key="ord-2",
                             requested_at="2023-11-14T22:13:15Z")
        self.plant(revoke, n=1)  # sorts first by uuid
        self.plant(approve, n=2)
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual([o["uuid"][-1] for o in outcomes], ["2", "1"])
        self.assertIsNone(self.approval())

    def test_r10_bad_stamp_goes_last_in_name_order(self):
        self.board()
        self.plant(self.record("ack_problem", {"item": "x"}, idempotency_key="b1", requested_at="junk"), n=1)
        self.plant(self.record("ack_problem", {"item": "x"}, idempotency_key="b2",
                               requested_at="2023-11-14T22:13:15Z"), n=3)
        path = self.commands / "pending" / f"{test_runner._uid(2)}.json"
        path.write_text("{not json", encoding="utf-8")
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual([o["uuid"][-1] for o in outcomes], ["3", "1", "2"])


if __name__ == "__main__":
    unittest.main()
