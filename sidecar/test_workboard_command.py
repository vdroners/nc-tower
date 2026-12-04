#!/usr/bin/env python3
"""Behavior tests for the work-board command allowlist and the sidecar routes.

The sidecar writes a file. These tests never start a runner and never touch
the live commands directory.
"""

from __future__ import annotations

import json
import os
import stat
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

# Fixture only. Never read sidecar/.env or a live ops token into this suite.
FIXTURE_TOKEN = "wb-e-test-token"
os.environ.setdefault("NC_TOWER_SIDECAR_TOKEN", FIXTURE_TOKEN)
# audit() opens this path at call time. Point it at a private temp file before
# app import so a route test does not try to create /ops.
_AUDIT_TMP = TemporaryDirectory(prefix="wb-e-sidecar-audit-")
os.environ["NC_TOWER_AUDIT_LOG"] = str(Path(_AUDIT_TMP.name) / "audit.log")
os.environ["AUDIT_LOG"] = os.environ["NC_TOWER_AUDIT_LOG"]

import app as sidecar_app  # noqa: E402
import workboard_command as wc  # noqa: E402

EXACT_VERBS = frozenset(
    {
        "ack_problem",
        "fu_queue_pause",
        "fu_queue_resume",
        "reorder_queue",
        "mark_grade",
        "answer_needs_sarge",
        "stop_job",
        "requeue_findings",
        "move_builder",
        "approve_deploy",
    }
)

# Names that must never be verbs. approve_deploy is allowed and is not "deploy".
NEVER_VERBS = frozenset(
    {
        "merge",
        "push",
        "deploy",
        "skip_gate",
        "gate_skip",
        "opus",
        "launch_opus",
        "edit_prompt",
        "run_prompt",
        "restart",
        "restart_service",
        "read_secret",
        "gcs_sitl",
        "gateway",
        "sign",
        "aircraft",
        "shell",
    }
)

VALID_ARGS = {
    "ack_problem": {"item": "w5-fu-1"},
    "fu_queue_pause": {"queue": "fu-queue"},
    "fu_queue_resume": {"queue": "fu-queue"},
    "reorder_queue": {"queue": "fu-queue", "order": ["row-a", "row-b"]},
    "mark_grade": {"item": "w5-fu-1", "grade": "A"},
    "answer_needs_sarge": {"id": "t2078s13681"},
    "stop_job": {"item": "w5-fu-1"},
    "requeue_findings": {"item": "w5-fu-1"},
    "move_builder": {"row": "row-a", "builder": "grok"},
    "approve_deploy": {"item": "w5-fu-1", "version": "5.0.97"},
}


def _body(verb: str, args: dict, **extra) -> dict:
    payload = {
        "verb": verb,
        "args": args,
        "user": "sarge",
        "idempotency_key": extra.pop("idempotency_key", "key-" + verb),
        "confirm_text": extra.pop("confirm_text", "yes"),
    }
    if verb == "stop_job" and "reason" not in extra:
        payload["reason"] = "operator stop"
    if verb == "answer_needs_sarge" and "note" not in extra:
        payload["note"] = "rerun after FU-6"
    if verb == "approve_deploy" and "confirm_text" not in payload:
        payload["confirm_text"] = "DEPLOY " + args.get("version", "0.0.0")
    if verb == "approve_deploy":
        payload["confirm_text"] = "DEPLOY " + str(args.get("version", ""))
    payload.update(extra)
    return payload


class AllowlistTests(unittest.TestCase):
    def test_verb_set_is_exact(self):
        self.assertEqual(wc.verb_names(), EXACT_VERBS)
        self.assertEqual(set(wc.VERBS), EXACT_VERBS)
        self.assertTrue(NEVER_VERBS.isdisjoint(wc.VERBS))

    def test_classes(self):
        self.assertEqual(wc.verb_class("ack_problem"), "C0")
        self.assertEqual(wc.verb_class("fu_queue_pause"), "C1")
        self.assertEqual(wc.verb_class("stop_job"), "C2")
        self.assertEqual(wc.verb_class("approve_deploy"), "C3")
        self.assertIsNone(wc.verb_class("deploy"))
        self.assertTrue(wc.touches_running("stop_job"))
        self.assertTrue(wc.touches_running("approve_deploy"))
        self.assertFalse(wc.touches_running("fu_queue_pause"))
        self.assertFalse(wc.touches_running("mark_grade"))

    def test_unknown_verb_writes_nothing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = wc.submit_command(
                _body("deploy", {"item": "w5-fu-1"}),
                commands_dir=root,
                now=lambda: 1_700_000_000.0,
            )
            self.assertEqual(result["http"], 400)
            self.assertEqual(result["reason"], "unknown_verb")
            self.assertFalse((root / "pending").exists())

    def test_every_verb_accepts_its_schema(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stamp = 1_700_000_000.0
            for verb, args in VALID_ARGS.items():
                result = wc.submit_command(
                    _body(verb, args, idempotency_key="ok-" + verb),
                    commands_dir=root,
                    now=lambda stamp=stamp: stamp,
                )
                self.assertTrue(result.get("ok"), verb)
                self.assertRegex(result["uuid"], wc.UUID_RE)
                path = root / "pending" / f"{result['uuid']}.json"
                self.assertTrue(path.is_file(), verb)
                stored = json.loads(path.read_text(encoding="utf-8"))
                again = wc.validate_stored(stored)
                self.assertTrue(again.get("ok"), verb)

    def test_every_verb_rejects_bad_args(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for verb, args in VALID_ARGS.items():
                missing = dict(args)
                drop = next(iter(missing))
                del missing[drop]
                result = wc.submit_command(
                    _body(verb, missing, idempotency_key="miss-" + verb),
                    commands_dir=root,
                )
                self.assertEqual(result.get("reason"), f"missing_arg:{drop}", verb)
                self.assertEqual(result.get("http"), 400, verb)

                extra = dict(args)
                extra["injected"] = "nope"
                result = wc.submit_command(
                    _body(verb, extra, idempotency_key="extra-" + verb),
                    commands_dir=root,
                )
                self.assertEqual(result.get("reason"), "extra_arg:injected", verb)

                wrong = dict(args)
                wrong[drop] = 1
                result = wc.submit_command(
                    _body(verb, wrong, idempotency_key="type-" + verb),
                    commands_dir=root,
                )
                self.assertTrue(str(result.get("reason", "")).startswith("bad_type:"), verb)

                bad = dict(args)
                sample = bad[drop]
                if isinstance(sample, str):
                    bad[drop] = "../etc/passwd"
                elif isinstance(sample, list):
                    bad[drop] = ["../etc/passwd"]
                result = wc.submit_command(
                    _body(verb, bad, idempotency_key="re-" + verb),
                    commands_dir=root,
                )
                self.assertEqual(result.get("http"), 400, verb)
                self.assertFalse(result.get("ok"), verb)
        pending = root / "pending"
        if pending.exists():
            self.assertEqual(list(pending.glob("*.json")), [])

    def test_grade_builder_version_and_order_limits(self):
        cases = [
            ("mark_grade", {"item": "w5-fu-1", "grade": "E"}, "bad_arg:grade"),
            ("mark_grade", {"item": "w5-fu-1", "grade": "a"}, "bad_arg:grade"),
            ("move_builder", {"row": "row-a", "builder": "claude"}, "bad_arg:builder"),
            ("move_builder", {"row": "row-a", "builder": "opus"}, "bad_arg:builder"),
            ("move_builder", {"row": "row-a", "builder": "OpenClaw"}, "bad_arg:builder"),
            ("approve_deploy", {"item": "w5-fu-1", "version": "5.0"}, "bad_arg:version"),
            ("approve_deploy", {"item": "w5-fu-1", "version": "v5.0.97"}, "bad_arg:version"),
            ("ack_problem", {"item": "HasUpper"}, "bad_arg:item"),
            ("ack_problem", {"item": ""}, "bad_arg:item"),
            ("reorder_queue", {"queue": "fu-queue", "order": ["row-a", "row-a"]}, "duplicate_row"),
        ]
        for verb, args, reason in cases:
            result = wc.validate_request(_body(verb, args))
            self.assertEqual(result.get("reason"), reason, (verb, args))
        long_order = ["row-%02d" % n for n in range(51)]
        result = wc.validate_request(_body("reorder_queue", {"queue": "fu-queue", "order": long_order}))
        self.assertEqual(result.get("reason"), "order_too_long")
        ok_order = ["row-%02d" % n for n in range(50)]
        result = wc.validate_request(
            _body("reorder_queue", {"queue": "fu-queue", "order": ok_order}, idempotency_key="order-50")
        )
        self.assertTrue(result.get("ok"))

    def test_free_text_is_capped_and_required_where_ruled(self):
        long_text = "x" * 501
        result = wc.validate_request(_body("ack_problem", {"item": "w5-fu-1"}, note=long_text))
        self.assertEqual(result.get("reason"), "text_too_long:note")
        result = wc.validate_request(_body("stop_job", {"item": "w5-fu-1"}, reason="   "))
        self.assertEqual(result.get("reason"), "reason_required")
        result = wc.validate_request(_body("stop_job", {"item": "w5-fu-1"}))
        # _body adds a reason; drop it
        payload = _body("stop_job", {"item": "w5-fu-1"})
        del payload["reason"]
        result = wc.validate_request(payload)
        self.assertEqual(result.get("reason"), "reason_required")
        payload = _body("answer_needs_sarge", {"id": "t1"})
        del payload["note"]
        result = wc.validate_request(payload)
        self.assertEqual(result.get("reason"), "note_required")
        result = wc.validate_request(
            _body("ack_problem", {"item": "w5-fu-1"}, note="x" * 500, reason="y" * 500)
        )
        self.assertTrue(result.get("ok"))

    def test_approve_confirm_must_equal_deploy_version(self):
        args = {"item": "w5-fu-1", "version": "5.0.97"}
        result = wc.validate_request(_body("approve_deploy", args, confirm_text="DEPLOY 5.0.97 "))
        # _body overwrites confirm_text for approve_deploy, so set it after
        payload = _body("approve_deploy", args)
        payload["confirm_text"] = "deploy 5.0.97"
        self.assertEqual(wc.validate_request(payload).get("reason"), "confirm_mismatch")
        payload["confirm_text"] = "DEPLOY 5.0.98"
        self.assertEqual(wc.validate_request(payload).get("reason"), "confirm_mismatch")
        payload["confirm_text"] = "DEPLOY 5.0.97"
        self.assertTrue(wc.validate_request(payload).get("ok"))

    def test_stored_record_rejects_extra_keys(self):
        payload = _body("ack_problem", {"item": "w5-fu-1"})
        checked = wc.validate_request(payload)
        record = dict(checked["record"])
        record["requested_at"] = "2026-11-30T18:00:00Z"
        record["shell"] = "nope"
        result = wc.validate_stored(record)
        self.assertEqual(result.get("reason"), "extra_field:shell")


class SubmitTests(unittest.TestCase):
    def test_atomic_write_mode_and_failed_replace_publishes_nothing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stamp = 1_700_000_000.0
            result = wc.submit_command(
                _body("fu_queue_pause", {"queue": "fu-queue"}, idempotency_key="pause-1"),
                commands_dir=root,
                now=lambda: stamp,
            )
            path = root / "pending" / f"{result['uuid']}.json"
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["verb"], "fu_queue_pause")
            self.assertEqual(stored["requested_at"], wc._iso(stamp))
            self.assertFalse(any((root / "tmp").glob("*.tmp")) if (root / "tmp").exists() else True)
            self.assertNotIn("http", stored)

            original = wc.os.replace

            def boom(*_args, **_kwargs):
                raise OSError("replace failed")

            wc.os.replace = boom
            try:
                with self.assertRaises(OSError):
                    wc.submit_command(
                        _body("fu_queue_pause", {"queue": "fu-queue"}, idempotency_key="pause-2"),
                        commands_dir=root,
                        now=lambda: stamp,
                    )
            finally:
                wc.os.replace = original
            names = sorted(p.name for p in (root / "pending").glob("*.json"))
            self.assertEqual(names, [f"{result['uuid']}.json"])

    def test_idempotency_window_and_future_stamp(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            start = 1_700_000_000.0
            first = wc.submit_command(
                _body("ack_problem", {"item": "item-a"}, idempotency_key="same-key"),
                commands_dir=root,
                now=lambda: start,
            )
            replay = wc.submit_command(
                _body("ack_problem", {"item": "item-a"}, idempotency_key="same-key"),
                commands_dir=root,
                now=lambda: start + wc.IDEMPOTENCY_WINDOW_S,
            )
            self.assertEqual(replay["uuid"], first["uuid"])
            self.assertTrue(replay["idempotent"])
            self.assertEqual(len(list((root / "pending").glob("*.json"))), 1)
            later = wc.submit_command(
                _body("ack_problem", {"item": "item-a"}, idempotency_key="same-key"),
                commands_dir=root,
                now=lambda: start + wc.IDEMPOTENCY_WINDOW_S + 1,
            )
            self.assertNotEqual(later["uuid"], first["uuid"])
            self.assertFalse(later["idempotent"])

            future = start + 3600
            planted_id = "11111111-1111-4111-8111-111111111111"
            planted = {
                "verb": "ack_problem",
                "args": {"item": "item-a"},
                "user": "sarge",
                "idempotency_key": "future-key",
                "confirm_text": "yes",
                "reason": None,
                "note": None,
                "requested_at": wc._iso(future),
            }
            (root / "pending" / f"{planted_id}.json").write_text(
                json.dumps(planted), encoding="utf-8"
            )
            replay_future = wc.submit_command(
                _body("ack_problem", {"item": "item-a"}, idempotency_key="future-key"),
                commands_dir=root,
                now=lambda: start,
            )
            self.assertEqual(replay_future["uuid"], planted_id)
            self.assertTrue(replay_future["idempotent"])

    def test_concurrent_same_key_writes_one_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stamp = 1_700_000_100.0
            barrier = threading.Barrier(8)
            results: list[dict] = []
            lock = threading.Lock()

            def worker():
                barrier.wait()
                result = wc.submit_command(
                    _body("mark_grade", {"item": "item-a", "grade": "B"}, idempotency_key="race-key"),
                    commands_dir=root,
                    now=lambda: stamp,
                )
                with lock:
                    results.append(result)

            threads = [threading.Thread(target=worker) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            self.assertEqual(len(results), 8)
            uuids = {row["uuid"] for row in results}
            self.assertEqual(len(uuids), 1)
            self.assertEqual(len(list((root / "pending").glob("*.json"))), 1)
            self.assertTrue(any(row["idempotent"] for row in results))
            self.assertTrue(any(not row["idempotent"] for row in results))


class StatusTests(unittest.TestCase):
    def test_published_result_wins_over_processing_for_same_id(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            command_id = wc.submit_command(
                _body("ack_problem", {"item": "item-a"}), commands_dir=root
            )["uuid"]
            (root / "processing").mkdir()
            (root / "pending" / f"{command_id}.json").rename(root / "processing" / f"{command_id}.json")
            self.assertEqual(wc.command_status(command_id, commands_dir=root)["state"], "pending")

            # The runner publishes done before removing the processing file.
            (root / "done").mkdir()
            (root / "done" / f"{command_id}.json").write_text(
                json.dumps({"ok": True, "result": {"item": "item-a"}}), encoding="utf-8"
            )
            self.assertEqual(
                wc.command_status(command_id, commands_dir=root),
                {"ok": True, "state": "done", "uuid": command_id, "result": {"item": "item-a"}},
            )

    def test_path_jail_and_states(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root.parent / "outside-secret.json"
            for bad in ("../etc/passwd", "..", "foo/bar", "not-a-uuid", "..%2F..", "abcd", ""):
                result = wc.command_status(bad, commands_dir=root)
                self.assertEqual(result.get("http"), 400, bad)
                self.assertEqual(result.get("reason"), "bad_id", bad)
            missing = "22222222-2222-4222-8222-222222222222"
            result = wc.command_status(missing, commands_dir=root)
            self.assertEqual(result["state"], "unknown")
            self.assertNotIn("http", result)

            pending_id = "33333333-3333-4333-8333-333333333333"
            (root / "pending").mkdir()
            (root / "pending" / f"{pending_id}.json").write_text("{}", encoding="utf-8")
            result = wc.command_status(pending_id, commands_dir=root)
            self.assertEqual(result["state"], "pending")

            done_id = "44444444-4444-4444-8444-444444444444"
            (root / "done").mkdir()
            (root / "done" / f"{done_id}.json").write_text(
                json.dumps({"ok": True, "result": {"waiting": 2}, "finished_at": "2026-11-30T18:00:00Z"}),
                encoding="utf-8",
            )
            result = wc.command_status(done_id, commands_dir=root)
            self.assertEqual(result["state"], "done")
            self.assertEqual(result["result"], {"waiting": 2})
            self.assertEqual(result["finished_at"], "2026-11-30T18:00:00Z")

            refused_id = "55555555-5555-4555-8555-555555555555"
            (root / "done" / f"{refused_id}.json").write_text(
                json.dumps({"ok": False, "reason": "kill_switch", "finished_at": "2026-11-30T18:01:00Z"}),
                encoding="utf-8",
            )
            result = wc.command_status(refused_id, commands_dir=root)
            self.assertEqual(result["state"], "refused")
            self.assertEqual(result["reason"], "kill_switch")

            # A symlink inside pending that points outside must not be treated as a path escape
            # via the id itself. The id is still a uuid; the file is whatever that name is.
            link_id = "66666666-6666-4666-8666-666666666666"
            outside.write_text('{"secret":"nope"}', encoding="utf-8")
            try:
                (root / "pending" / f"{link_id}.json").symlink_to(outside)
            except OSError:
                self.skipTest("symlink not permitted")
            result = wc.command_status(link_id, commands_dir=root)
            # Resolved path leaves the commands dir, so the id is refused before a read.
            self.assertEqual(result.get("http"), 400)
            self.assertEqual(result.get("reason"), "bad_id")
            self.assertNotIn("secret", json.dumps(result))
            self.assertNotIn("nope", json.dumps(result))


class HttpRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # app.TOKEN is bound at import. The suite imports test_parity (which
        # imports app) before this module's setdefault runs, so the handler
        # would otherwise see an empty token and answer 403 token_required.
        # Pin the fixture for these routes, then restore whatever was there.
        cls._saved_token = sidecar_app.TOKEN
        sidecar_app.TOKEN = FIXTURE_TOKEN
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), sidecar_app.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=5)
        sidecar_app.TOKEN = cls._saved_token

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old = os.environ.get("WORKBOARD_COMMANDS_DIR")
        os.environ["WORKBOARD_COMMANDS_DIR"] = str(self.root)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("WORKBOARD_COMMANDS_DIR", None)
        else:
            os.environ["WORKBOARD_COMMANDS_DIR"] = self._old
        self.tmp.cleanup()

    def _call(self, method: str, path: str, body: dict | None = None, token: str | None = FIXTURE_TOKEN):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
        )
        if token is not None:
            req.add_header("X-Ops-Token", token)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw) if raw else {}

    def test_auth_matches_other_ops_routes(self):
        # Token is configured, so a missing or wrong header is 401, the same as
        # the other /ops routes. 403 token_required is only when no token is set.
        code, payload = self._call("POST", "/ops/workboard/command", _body("ack_problem", {"item": "a"}), token=None)
        self.assertEqual(code, 401)
        self.assertEqual(payload.get("error"), "unauthorized")
        code, payload = self._call(
            "POST", "/ops/workboard/command", _body("ack_problem", {"item": "a"}), token="wrong"
        )
        self.assertEqual(code, 401)
        code, payload = self._call("GET", "/ops/workboard/command/11111111-1111-4111-8111-111111111111", token=None)
        self.assertEqual(code, 401)
        code, _payload = self._call("GET", "/ops/workboard", token=None)
        self.assertEqual(code, 401)

    def test_post_with_no_configured_token_is_token_required(self):
        # 403 token_required only when nothing is configured. A presented
        # header must not turn that into 401 or 200.
        saved = sidecar_app.TOKEN
        sidecar_app.TOKEN = ""
        try:
            code, payload = self._call(
                "POST",
                "/ops/workboard/command",
                _body("ack_problem", {"item": "a"}),
                token=FIXTURE_TOKEN,
            )
            self.assertEqual(code, 403)
            self.assertEqual(payload.get("error"), "token_required")
        finally:
            sidecar_app.TOKEN = saved

    def test_post_then_get_round_trip(self):
        code, payload = self._call(
            "POST",
            "/ops/workboard/command",
            _body("fu_queue_pause", {"queue": "fu-queue"}, idempotency_key="http-1"),
        )
        self.assertEqual(code, 200, payload)
        self.assertTrue(payload.get("ok"))
        command_id = payload["uuid"]
        path = self.root / "pending" / f"{command_id}.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        code, status = self._call("GET", f"/ops/workboard/command/{command_id}")
        self.assertEqual(code, 200)
        self.assertEqual(status["state"], "pending")
        code, status = self._call("GET", "/ops/workboard/command/..%2F..%2Fetc%2Fpasswd")
        self.assertEqual(code, 400)
        code, again = self._call(
            "POST",
            "/ops/workboard/command",
            _body("fu_queue_pause", {"queue": "fu-queue"}, idempotency_key="http-1"),
        )
        self.assertEqual(code, 200)
        self.assertEqual(again["uuid"], command_id)
        self.assertTrue(again["idempotent"])
        self.assertEqual(len(list((self.root / "pending").glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
