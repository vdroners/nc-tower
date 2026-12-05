"""WP-S1 host approvals at the runner (the authoritative layer).

Forged rows come from tests/fixtures/workboard-hard-limits.json, the same
table the PHP and sidecar tests read (trap 28). Files are planted straight
into pending/ so the sidecar is bypassed: the runner must refuse on its own.
Synthetic fixtures only; launch, armed and flight probes are injected.
"""

import io
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pipeline  # noqa: E402
import runner  # noqa: E402
import test_runner  # noqa: E402

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "workboard-hard-limits.json").read_text(
        encoding="utf-8"
    )
)
NOW = 1700000000.0  # RunnerTest's clock
HEADS = {"gcs": "a" * 40, "tower": "c" * 40}  # collector repos[*].head (fix R1)
FLAG_MTIME = NOW - 3600
FLAG_SINCE = pipeline._when(FLAG_MTIME)[1]  # the collector's since for that mtime (fix R3)


def iso_plus00(epoch):
    """The collector's overage until form (accounts._iso)."""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def resolve_until(value, now=NOW):
    if not isinstance(value, str) or not value.startswith("@"):
        return value
    sign = 1 if value[1] == "+" else -1
    amount = int(value[2:-1]) * (3600 if value[-1] == "h" else 60)
    return datetime.fromtimestamp(now + sign * amount, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class S1Base(unittest.TestCase):
    pass


# Reuse RunnerTest's fixture plumbing without re-running its tests.
for _name in ("setUp", "tearDown", "_launch", "_argv", "_kill", "_alive", "_armed", "_flight",
              "record", "plant", "run_one", "done", "audit"):
    setattr(S1Base, _name, getattr(test_runner.RunnerTest, _name))


class RunnerS1Test(S1Base):
    def setUp(self):
        S1Base.setUp(self)
        # Live head of main = the head the board reports, unless a test moves it.
        self.cfg.head_reader = lambda name, _path: HEADS.get(name)
        self.cfg.repo_paths = {"gcs": self.tmp / "repo-gcs", "tower": self.tmp / "repo-tower"}

    def write_s1_board(self, **changes):
        payload = {
            "schema": 1,
            "generated_at": "2023-11-14T22:13:20Z",
            "items": [],
            "queues": [],
            "needs_sarge": [],
            "pushdeploy": {
                "enabled": False,
                "last_result": "ok",
                "repos": {"gcs": {"ahead": 3, "head": HEADS["gcs"]}, "tower": {"ahead": 1, "head": HEADS["tower"]}},
                "flags": {},
                "blocked_since": {},
            },
            "triage": {"flags": [{"id": "pushdeploy-gcs-held", "kind": "pushdeploy", "since": FLAG_SINCE}]},
            "accounts": [
                {"id": "p1", "plan": "Team", "overage": {"capable": False, "state": "never"}},
                {"id": "p2", "plan": "Pro", "overage": {"capable": True, "state": "off"}},
                {"id": "codex", "plan": "Codex", "overage": {"capable": True, "state": "off"}},
            ],
        }
        payload.update(changes)
        self.board_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    def write_s1_board_overage(self, account, until_epoch):
        """The board as the collector shows it once an approval is live."""
        board = json.loads(self.board_path.read_text(encoding="utf-8"))
        for row in board["accounts"]:
            if row["id"] == account:
                row["overage"] = {"capable": True, "state": "on", "until": iso_plus00(until_epoch)}
        self.board_path.write_text(json.dumps(board), encoding="utf-8")

    def confirmed(self, verb, args, **extra):
        """A record exactly as the sidecar would store it after a real preview."""
        mod = runner.allowlist()
        board = runner._load_board(self.cfg)
        self.assertIsNotNone(board)
        query = {"verb": [verb], **{k: [v] for k, v in args.items()}}
        preview = mod.build_preview(query, board["data"], now=NOW)
        self.assertTrue(preview.get("ok"), preview)
        return self.record(
            verb,
            dict(args),
            confirm_text=preview["phrase"] or "",
            preview_hash=preview["preview_hash"],
            preview_at=preview["preview_at"],
            **extra,
        )

    def mirror(self):
        path = self.cfg.audit_mirror
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def nothing_happened(self):
        self.assertEqual(self.argvs, [])
        self.assertEqual(self.launches, [])
        self.assertEqual(self.kills, [])
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        approvals = self.cfg.approvals_dir
        self.assertEqual(list(approvals.iterdir()) if approvals.exists() else [], [])

    # ---- hard limits and forged rows ----

    def test_tables_match_fixture(self):
        mod = runner.allowlist()
        self.assertEqual(sorted(mod.HARD_LIMITS["never_verbs"]), FIXTURE["never_verbs"])
        self.assertEqual(sorted(mod.HARD_LIMITS["never_accounts"]), FIXTURE["never_accounts"])
        self.assertEqual(sorted(mod.RETIRED_VERBS), FIXTURE["retired_verbs"])
        self.assertEqual(set(runner._ACTIONS) | {"stop_job"}, set(FIXTURE["verbs"]))
        self.assertFalse(set(runner._ACTIONS) & set(FIXTURE["retired_verbs"] + FIXTURE["never_verbs"]))

    def test_every_forged_row_is_refused_at_the_runner(self):
        self.write_s1_board()
        names = {}
        for row in FIXTURE["forged"]:
            body = json.loads(json.dumps(row["body"]))
            if isinstance(body.get("args"), dict) and "until" in body["args"]:
                body["args"]["until"] = resolve_until(body["args"]["until"])
            body["requested_at"] = "2023-11-14T22:13:20Z"
            names[self.plant(body)] = row
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual(len(outcomes), len(FIXTURE["forged"]))
        for outcome in outcomes:
            row = names[outcome["uuid"]]
            self.assertFalse(outcome["ok"], row["name"])
            self.assertEqual(outcome["reason"], row["reason"], row["name"])
            self.assertEqual(self.done(outcome["uuid"])["reason"], row["reason"], row["name"])
        self.nothing_happened()
        self.assertEqual(self.armed_calls, [])
        self.assertEqual(len(self.audit()), len(FIXTURE["forged"]))
        mirror = self.mirror()
        self.assertEqual(len(mirror), len(FIXTURE["forged"]))
        self.assertTrue(all(line["outcome"] == "refused" for line in mirror))
        raw = self.cfg.audit_mirror.read_text(encoding="utf-8")
        self.assertNotIn("x" * 40, raw)
        self.assertNotIn("../", raw)
        self.assertNotIn("touch x", raw)

    def test_retired_fu_verbs_are_refused_and_have_no_handler(self):
        self.write_s1_board()
        for verb in FIXTURE["retired_verbs"]:
            self.assertNotIn(verb, runner._ACTIONS)
        name, outcome = self.run_one(self.record("fu_queue_resume", {"queue": "fu"}))
        self.assertEqual(outcome["reason"], "retired_verb")
        self.nothing_happened()

    # ---- kill switch, board, preview ----

    def test_kill_switch_refuses_every_s1_verb(self):
        self.write_s1_board()
        self.cfg.kill_switch.write_text("off\n", encoding="utf-8")
        records = [
            self.record("pushdeploy_pause", {}),
            self.confirmed("pushdeploy_resume", {}),
            self.confirmed("pushdeploy_run_now", {"repo": "gcs"}),
            self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")}),
            self.record("revoke_overage", {"account": "p2"}),
        ]
        for n, rec in enumerate(records):
            rec["idempotency_key"] = f"k-{n}"
            self.plant(rec)
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual({o["reason"] for o in outcomes}, {"kill_switch"})
        self.nothing_happened()
        self.assertEqual(self.armed_calls, [])
        self.assertEqual(self.flight_calls, [])

    def test_stale_preview_at_the_runner_refuses(self):
        self.write_s1_board()
        rec = self.confirmed("pushdeploy_run_now", {"repo": "gcs"})
        board = self.write_s1_board()
        board["pushdeploy"]["repos"]["gcs"]["ahead"] = 7
        self.board_path.write_text(json.dumps(board), encoding="utf-8")
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "stale_preview")
        self.nothing_happened()
        self.assertEqual(self.armed_calls, [])

    def test_preview_verb_without_hash_refuses(self):
        self.write_s1_board()
        rec = self.confirmed("pushdeploy_resume", {})
        del rec["preview_hash"], rec["preview_at"]
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "preview_required")
        self.nothing_happened()

    def test_preview_verbs_refuse_without_a_board(self):
        rec = self.record("pushdeploy_resume", {}, confirm_text="resume pushdeploy",
                          preview_hash="0" * 64, preview_at="2023-11-14T22:13:20Z")
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "board_unavailable")
        self.nothing_happened()

    # ---- pause / resume ----

    def test_pause_removes_enabled_without_armed_probe_and_needs_no_board(self):
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        self.cfg.pushdeploy_enabled.write_text("", encoding="utf-8")
        name, outcome = self.run_one(self.record("pushdeploy_pause", {}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertFalse(self.cfg.pushdeploy_enabled.exists())
        self.assertEqual(outcome["result"], {"enabled": False, "was_enabled": True})
        self.assertEqual(self.armed_calls, [])
        self.assertEqual(self.mirror()[-1]["outcome"], "ok")

    def test_pause_refuses_a_symlinked_flag(self):
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        target = self.tmp / "elsewhere"
        target.mkdir()
        os.symlink(target, self.cfg.pushdeploy_enabled)
        name, outcome = self.run_one(self.record("pushdeploy_pause", {}))
        self.assertEqual(outcome["reason"], "enabled_flag_not_a_file")
        self.assertTrue(target.is_dir())

    def test_resume_creates_enabled_after_armed_probe(self):
        self.write_s1_board()
        name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(self.cfg.pushdeploy_enabled.is_file())
        self.assertEqual(len(self.armed_calls), 1)

    def test_resume_refuses_when_armed_or_armed_result_missing(self):
        for result, reason in (((False, "not_safe"), "not_safe"), (None, "unknown"), ((False, ""), "unknown")):
            self.write_s1_board()
            self.armed_result = result
            name, outcome = self.run_one(self.confirmed("pushdeploy_resume", {}, idempotency_key=f"r-{reason}"))
            self.assertEqual(outcome["reason"], reason)
            self.assertFalse(self.cfg.pushdeploy_enabled.exists())

    # ---- run now ----

    def test_run_now_fixed_argv_and_free_text_never_in_argv(self):
        self.write_s1_board()
        rec = self.confirmed("pushdeploy_run_now", {"repo": "gcs", "mode": "deploy-only"},
                             reason="; rm x $(id) --force-batch", note="--force-batch")
        name, outcome = self.run_one(rec)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(len(self.argvs), 1)
        argv = self.argvs[0]
        self.assertEqual(argv[0], "systemd-run")
        self.assertEqual(argv[1:2], ["--user"])
        self.assertTrue(argv[2].startswith("--unit=pushdeploy-now-gcs-"))
        self.assertEqual(argv[3:], ["--collect", "/usr/bin/python3", str(self.cfg.pushdeploy_bin),
                                    "run", "--live", "--repo", "gcs", "--deploy-only"])
        joined = "\0".join(argv)
        for text in ("rm x", "$(id)", "--force-batch", "sarge"):
            self.assertNotIn(text, joined)
        self.assertEqual(len(self.armed_calls), 1)
        self.assertEqual(len(self.flight_calls), 1)
        self.assertTrue(outcome["result"]["launched"])

    def test_run_now_refuses_armed_with_visible_reason(self):
        self.write_s1_board()
        self.armed_result = (False, "not_safe")
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}))
        self.assertEqual(outcome["reason"], "not_safe")
        self.assertEqual(self.done(name)["reason"], "not_safe")
        self.assertEqual(self.argvs, [])

    def test_run_now_refuses_open_flight_session_with_visible_reason(self):
        self.write_s1_board()
        self.flight_result = (False, "flight_session_open")
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "tower"}))
        self.assertEqual(outcome["reason"], "flight_session_open")
        self.assertEqual(self.done(name)["reason"], "flight_session_open")
        self.assertEqual(self.argvs, [])

    def test_run_now_fails_closed_on_missing_or_broken_probes(self):
        cases = [
            ("armed", None, "unknown"),
            ("flight", None, "flight_probe_unknown"),
            ("flight", ("yes",), "flight_probe_unknown"),
            ("flight", (True,), "flight_probe_unknown"),
        ]
        for n, (which, value, reason) in enumerate(cases):
            self.write_s1_board()
            self.armed_result, self.flight_result = (True, "ok"), (True, "ok")
            if which == "armed":
                self.armed_result = value
            else:
                self.flight_result = value
            name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"},
                                                        idempotency_key=f"f-{n}"))
            self.assertEqual(outcome["reason"], reason, (which, value))
        self.assertEqual(self.argvs, [])

    def test_run_now_with_no_injected_probe_and_no_gateway_config_refuses(self):
        self.write_s1_board()
        self.cfg.flight_check = None
        self.cfg.gateway_url = ""
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}))
        self.assertEqual(outcome["reason"], "flight_probe_missing")
        self.assertEqual(self.argvs, [])

    def test_run_now_launch_failure_is_refused(self):
        self.write_s1_board()
        self.cfg.argv_runner = lambda argv: 1
        name, outcome = self.run_one(self.confirmed("pushdeploy_run_now", {"repo": "gcs"}))
        self.assertEqual(outcome["reason"], "launch_failed")

    # ---- gateway flight probe ----

    def _gateway(self, status=200, body=b'{"flights": []}', raises=None, token="tok-FAKE-abc123"):
        env = self.tmp / "gcs.env"
        env.write_text(f"OTHER=1\nGATEWAY_SERVICE_TOKEN='{token}'\n" if token else "OTHER=1\n", encoding="utf-8")
        self.cfg.gateway_env = str(env)
        self.cfg.gateway_url = "http://gateway.invalid:8180"
        seen = []

        class Resp(io.BytesIO):
            def __init__(self, data, code):
                super().__init__(data)
                self.status = code

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(req, timeout):
            seen.append(req)
            if raises:
                raise raises
            return Resp(body, status)

        return runner.gateway_flight_check(self.cfg, opener=opener), seen

    def test_gateway_probe_only_safe_on_200_with_no_flights(self):
        (ok, why), seen = self._gateway()
        self.assertEqual((ok, why), (True, "ok"))
        self.assertEqual(seen[0].full_url, "http://gateway.invalid:8180/api/flights/active")
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer tok-FAKE-abc123")
        cases = [
            ({"body": b'{"flights": [{"id": 1}]}'}, "flight_session_open"),
            ({"status": 503}, "flight_probe_unknown"),
            ({"body": b"not json"}, "flight_probe_unknown"),
            ({"body": b'{"flights": null}'}, "flight_probe_unknown"),
            ({"raises": OSError("down")}, "flight_probe_unknown"),
            ({"token": ""}, "flight_probe_no_token"),
        ]
        for kwargs, reason in cases:
            (ok, why), _seen = self._gateway(**kwargs)
            self.assertEqual((ok, why), (False, reason), kwargs)
            self.assertNotIn("tok-FAKE", why)

    # ---- clear flag ----

    def test_clear_flag_renames_to_cleared_and_checks_source_first(self):
        self.write_s1_board()
        self.cfg.triage_dir.mkdir(parents=True)
        src = self.cfg.triage_dir / "PUSHDEPLOY-gcs-held.md"
        src.write_text("held\n", encoding="utf-8")
        os.utime(src, (FLAG_MTIME, FLAG_MTIME))  # the file the board row describes
        name, outcome = self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": "pushdeploy-gcs-held"}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertFalse(src.exists())
        cleared = list(self.cfg.triage_dir.glob("PUSHDEPLOY-gcs-held.md.cleared-*-board"))
        self.assertEqual(len(cleared), 1)
        self.assertEqual(cleared[0].read_text(encoding="utf-8"), "held\n")
        self.assertEqual(len(self.armed_calls), 1)

    def test_clear_flag_refuses_missing_or_symlinked_source(self):
        self.write_s1_board()
        self.cfg.triage_dir.mkdir(parents=True)
        name, outcome = self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": "pushdeploy-gcs-held"}))
        self.assertEqual(outcome["reason"], "flag_missing")
        target = self.tmp / "real.md"
        target.write_text("x", encoding="utf-8")
        os.symlink(target, self.cfg.triage_dir / "PUSHDEPLOY-gcs-held.md")
        name, outcome = self.run_one(self.confirmed("pushdeploy_clear_flag", {"flag": "pushdeploy-gcs-held"},
                                                    idempotency_key="k2"))
        self.assertEqual(outcome["reason"], "flag_not_a_file")
        self.assertTrue(target.is_file())
        self.assertEqual(list(self.cfg.triage_dir.glob("*.cleared-*")), [])

    # ---- overage ----

    def test_approve_overage_writes_atomic_file_and_audits(self):
        self.write_s1_board()
        until = resolve_until("@+2h")
        rec = self.confirmed("approve_overage", {"account": "p2", "until": until}, reason="big batch sk-FAKEabcdef012345")
        name, outcome = self.run_one(rec)
        self.assertTrue(outcome["ok"], outcome)
        path = self.cfg.approvals_dir / "overage-p2.json"
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"account", "user", "at", "until", "duration_s", "reason"})
        self.assertEqual((data["account"], data["user"], data["until"], data["duration_s"]), ("p2", "sarge", until, 7200))
        self.assertNotIn("sk-FAKE", path.read_text(encoding="utf-8"))
        # .overage.lock is the fix-R4 flock file; no temp file is left behind.
        self.assertEqual(sorted(p.name for p in self.cfg.approvals_dir.iterdir()), [".overage.lock", "overage-p2.json"])
        line = self.mirror()[-1]
        self.assertEqual((line["outcome"], line["verb"]), ("ok", "approve_overage"))
        self.assertEqual(line["detail"]["until"], until)
        self.assertNotIn("big batch", self.cfg.audit_mirror.read_text(encoding="utf-8"))
        self.assertEqual(len(self.armed_calls), 1)

    def test_adjusting_an_active_approval_is_audited_as_adjusted(self):
        self.write_s1_board()
        first = resolve_until("@+1h")
        self.run_one(self.confirmed("approve_overage", {"account": "codex", "until": first}, idempotency_key="a1"))
        self.write_s1_board_overage("codex", NOW + 3600)  # the collector pass after the first write (fix R4)
        second = resolve_until("@+3h")
        name, outcome = self.run_one(self.confirmed("approve_overage", {"account": "codex", "until": second},
                                                    idempotency_key="a2"))
        self.assertEqual(outcome["outcome"], "adjusted")
        self.assertEqual(outcome["result"]["replaced_until"], first)
        self.assertEqual(self.mirror()[-1]["outcome"], "adjusted")
        self.assertEqual(self.audit()[-1]["outcome"], "adjusted")
        data = json.loads((self.cfg.approvals_dir / "overage-codex.json").read_text(encoding="utf-8"))
        self.assertEqual(data["until"], second)

    def test_until_that_lapsed_while_waiting_is_refused(self):
        self.write_s1_board()
        rec = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+15m")})
        self.cfg.now = lambda: NOW + 16 * 60
        name, outcome = self.run_one(rec)
        self.assertEqual(outcome["reason"], "until_past")
        self.nothing_happened()

    def test_failed_replace_leaves_no_file_and_reports_unknown(self):
        self.write_s1_board()
        rec = self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")})
        original = runner.os.replace

        def boom(src, dst, *a, **k):
            if "approvals" in str(dst):
                raise OSError("disk full")
            return original(src, dst, *a, **k)

        runner.os.replace = boom
        try:
            name, outcome = self.run_one(rec)
        finally:
            runner.os.replace = original
        self.assertEqual(outcome["outcome"], "unknown")
        self.assertEqual(self.done(name)["state"], "unknown")
        self.assertEqual([p.name for p in self.cfg.approvals_dir.iterdir()], [".overage.lock"])
        self.assertEqual(self.mirror()[-1]["outcome"], "unknown")
        self.assertEqual(self.audit()[-1]["outcome"], "unknown")

    def test_approval_path_that_is_a_symlink_is_refused(self):
        self.write_s1_board()
        self.cfg.approvals_dir.mkdir(parents=True)
        victim = self.tmp / "victim.json"
        victim.write_text("{}", encoding="utf-8")
        os.symlink(victim, self.cfg.approvals_dir / "overage-p2.json")
        name, outcome = self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")}))
        self.assertEqual(outcome["reason"], "approval_not_a_file")
        self.assertEqual(victim.read_text(encoding="utf-8"), "{}")

    def test_revoke_deletes_the_file_without_board_or_armed_probe(self):
        self.cfg.approvals_dir.mkdir(parents=True)
        path = self.cfg.approvals_dir / "overage-p2.json"
        path.write_text("{}", encoding="utf-8")
        name, outcome = self.run_one(self.record("revoke_overage", {"account": "p2"}))
        self.assertTrue(outcome["ok"], outcome)
        self.assertFalse(path.exists())
        self.assertEqual(outcome["result"], {"account": "p2", "revoked": True})
        name, outcome = self.run_one(self.record("revoke_overage", {"account": "p2"}, idempotency_key="k2"))
        self.assertEqual(outcome["result"], {"account": "p2", "revoked": False})
        self.assertEqual(self.armed_calls, [])

    def test_p1_overage_file_is_never_written_even_if_validation_were_bypassed(self):
        with self.assertRaises(runner.Refuse) as ctx:
            runner._overage_path(self.cfg, "p1")
        self.assertEqual(ctx.exception.reason, "never_account")
        with self.assertRaises(runner.Refuse):
            runner._overage_path(self.cfg, "../p2")

    def test_audit_is_written_for_success_refusal_adjustment_and_unknown(self):
        # Success, refusal and adjustment rows exist in the tests above; this
        # checks all four outcomes land in both logs in one pass.
        self.write_s1_board()
        self.cfg.pushdeploy_enabled.parent.mkdir(parents=True)
        recs = [
            self.record("pushdeploy_pause", {}, idempotency_key="o1"),
            self.record("approve_overage", {"account": "p1", "until": resolve_until("@+1h")}, idempotency_key="o2"),
            self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+1h")}, idempotency_key="o3"),
        ]
        for rec in recs:
            self.run_one(rec)
        self.write_s1_board_overage("p2", NOW + 3600)
        self.run_one(self.confirmed("approve_overage", {"account": "p2", "until": resolve_until("@+2h")},
                                    idempotency_key="o4"))
        self.cfg.argv_runner = None
        original = runner._ACTIONS["revoke_overage"]
        runner._ACTIONS["revoke_overage"] = lambda *a: (_ for _ in ()).throw(RuntimeError("x"))
        try:
            self.run_one(self.record("revoke_overage", {"account": "p2"}, idempotency_key="o5"))
        finally:
            runner._ACTIONS["revoke_overage"] = original
        outcomes = [line["outcome"] for line in self.mirror()]
        self.assertEqual(outcomes, ["ok", "refused", "ok", "adjusted", "unknown"])
        # The canonical log also has the fix-R6e "started" line before each approval write.
        self.assertEqual([line["outcome"] for line in self.audit()],
                         ["ok", "refused", "started", "ok", "started", "adjusted", "unknown"])


if __name__ == "__main__":
    unittest.main()
