#!/usr/bin/env python3
"""Container exec diagnostic policy with mocked Docker and fixture authorization."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import app as sidecar_app

# Fixture only. Never a live ops token or a live container allow list.
FIXTURE_TOKEN = "exec-allow-test-token"
FIXTURE_CONTAINER = "twatest_exec_box"
_STOCK_DENY = ["nc_tower_sidecar", "cloud_*", "portainer", "wg-easy", "talk_*"]

# These must not run. The last group can invoke another program from argv.
_REJECTED = (
    "python3",
    "python",
    "perl",
    "curl",
    "wget",
    "bash",
    "sh",
    "dash",
    "zsh",
    "ash",
    "apt-get",
    "apt",
    "apk",
    "dnf",
    "yum",
    "pacman",
    "pip",
    "pip3",
    "npm",
    "busybox",
    "env",
    "find",
    "xargs",
    "sort",
    "awk",
    "sed",
)


class _AllowPin:
    """Pin the container allow and deny lists for one test, then restore them."""

    def __init__(self, allow: list[str]):
        self.allow = allow
        self.saved_allow = None
        self.saved_deny = None

    def __enter__(self):
        self.saved_allow = sidecar_app.CONTAINER_ALLOW
        self.saved_deny = sidecar_app.CONTAINER_DENY
        sidecar_app.CONTAINER_ALLOW = list(self.allow)
        sidecar_app.CONTAINER_DENY = list(_STOCK_DENY)
        return self

    def __exit__(self, exc_type, exc, tb):
        sidecar_app.CONTAINER_ALLOW = self.saved_allow
        sidecar_app.CONTAINER_DENY = self.saved_deny
        return False


class ContainerExecDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="twa09-audit-")
        self._saved_audit = sidecar_app.AUDIT_LOG
        sidecar_app.AUDIT_LOG = Path(self.tmp.name) / "audit.log"

    def tearDown(self):
        sidecar_app.AUDIT_LOG = self._saved_audit
        self.tmp.cleanup()

    def _exec(self, cmd, name: str = FIXTURE_CONTAINER):
        with mock.patch.object(
            sidecar_app,
            "_run",
            return_value={"exit": 0, "stdout": "ok\n", "stderr": ""},
        ) as run:
            result = sidecar_app.container_exec(name, {"cmd": cmd})
        return result, run

    def test_interpreters_fetchers_shells_and_package_managers_rejected(self):
        with _AllowPin(["twatest_exec_*"]):
            for argv0 in _REJECTED:
                with self.subTest(argv0=argv0):
                    result, run = self._exec([argv0, "-c", "print(1)"])
                    self.assertFalse(result.get("ok"))
                    self.assertEqual(result.get("http"), 403)
                    self.assertEqual(result.get("error"), "forbidden_command")
                    run.assert_not_called()

    def test_interpreter_and_fetcher_paths_rejected(self):
        with _AllowPin(["twatest_exec_*"]):
            for cmd in (
                ["/usr/bin/python3", "-c", "print(1)"],
                ["/usr/bin/curl", "http://127.0.0.1/"],
                ["/usr/bin/wget", "http://127.0.0.1/"],
                ["/usr/bin/perl", "-e", "print 1"],
            ):
                with self.subTest(cmd=cmd[0]):
                    result, run = self._exec(cmd)
                    self.assertEqual(result.get("error"), "forbidden_command")
                    self.assertEqual(result.get("http"), 403)
                    run.assert_not_called()

    def test_approved_diagnostic_runs(self):
        with _AllowPin(["twatest_exec_*"]):
            result, run = self._exec(["ls", "-la"])
            self.assertTrue(result.get("ok"), result)
            self.assertEqual(result.get("exit"), 0)
            self.assertEqual(result.get("stdout"), "ok\n")
            self.assertEqual(result.get("cmd"), ["ls", "-la"])
            called = run.call_args.args[0]
            self.assertEqual(called[1:], ["exec", FIXTURE_CONTAINER, "ls", "-la"])

    def test_unapproved_diagnostic_argv_is_refused_before_exec(self):
        with _AllowPin(["twatest_exec_*"]):
            for cmd in (["ls"], ["ls", "-l"], ["ls", "-la", "."], ["pwd"], ["/bin/ls", "-la"]):
                with self.subTest(cmd=cmd):
                    result, run = self._exec(cmd)
                    run.assert_not_called()
                    self.assertEqual(result.get("http"), 403)
                    self.assertEqual(result.get("error"), "forbidden_command")

    def test_container_outside_allow_list_stays_forbidden(self):
        with _AllowPin(["twatest_exec_*"]):
            result, run = self._exec(["ls", "-la"], name="other_box")
            self.assertEqual(result.get("http"), 403)
            self.assertEqual(result.get("error"), "forbidden")
            run.assert_not_called()

    def test_empty_container_allow_blocks_diagnostic(self):
        with _AllowPin([]):
            result, run = self._exec(["ls", "-la"])
            self.assertEqual(result.get("http"), 403)
            self.assertEqual(result.get("error"), "forbidden")
            run.assert_not_called()

    def test_metacharacters_still_rejected(self):
        with _AllowPin(["twatest_exec_*"]):
            for arg in ("a;b", "a|b", "a&b", "a$b", "a`b"):
                with self.subTest(arg=arg):
                    result, run = self._exec(["ls", arg])
                    self.assertEqual(result.get("http"), 400)
                    self.assertEqual(result.get("error"), "unsafe_argument")
                    run.assert_not_called()

    def test_cmd_must_be_an_argv_list(self):
        with _AllowPin(["twatest_exec_*"]):
            with mock.patch.object(sidecar_app, "_run") as run:
                result = sidecar_app.container_exec(FIXTURE_CONTAINER, {"cmd": "ls"})
                self.assertEqual(result.get("error"), "cmd_must_be_nonempty_argv_list")
                self.assertEqual(result.get("http"), 400)
                result = sidecar_app.container_exec(FIXTURE_CONTAINER, {"cmd": []})
                self.assertEqual(result.get("error"), "cmd_must_be_nonempty_argv_list")
                run.assert_not_called()


class ExecRouteAuthTests(unittest.TestCase):
    """POST /containers/{name}/exec still requires X-Ops-Token."""

    @classmethod
    def setUpClass(cls):
        # app.TOKEN is captured at import. Pin a fixture for this handler
        # and restore it so other modules keep 401 vs 403 token_required.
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
        self.tmp = TemporaryDirectory(prefix="twa09-http-")
        self._saved_audit = sidecar_app.AUDIT_LOG
        self._saved_allow = sidecar_app.CONTAINER_ALLOW
        self._saved_deny = sidecar_app.CONTAINER_DENY
        sidecar_app.AUDIT_LOG = Path(self.tmp.name) / "audit.log"
        sidecar_app.CONTAINER_ALLOW = ["twatest_exec_*"]
        sidecar_app.CONTAINER_DENY = list(_STOCK_DENY)

    def tearDown(self):
        sidecar_app.AUDIT_LOG = self._saved_audit
        sidecar_app.CONTAINER_ALLOW = self._saved_allow
        sidecar_app.CONTAINER_DENY = self._saved_deny
        self.tmp.cleanup()

    def _call(self, body: dict, token: str | None = FIXTURE_TOKEN):
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/containers/{FIXTURE_CONTAINER}/exec",
            data=data,
            method="POST",
        )
        if token is not None:
            req.add_header("X-Ops-Token", token)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw) if raw else {}

    def test_missing_or_wrong_token_does_not_run(self):
        with mock.patch.object(sidecar_app, "_run") as run:
            code, payload = self._call({"cmd": ["ls", "-la"]}, token=None)
            self.assertEqual(code, 401)
            self.assertEqual(payload.get("error"), "unauthorized")
            code, payload = self._call({"cmd": ["ls", "-la"]}, token="wrong-token")
            self.assertEqual(code, 401)
            self.assertEqual(payload.get("error"), "unauthorized")
            run.assert_not_called()

    def test_post_with_no_configured_token_is_token_required(self):
        saved = sidecar_app.TOKEN
        sidecar_app.TOKEN = ""
        try:
            with mock.patch.object(sidecar_app, "_run") as run:
                code, payload = self._call({"cmd": ["ls"]}, token=FIXTURE_TOKEN)
                self.assertEqual(code, 403)
                self.assertEqual(payload.get("error"), "token_required")
                run.assert_not_called()
        finally:
            sidecar_app.TOKEN = saved

    def test_token_still_rejects_python3_and_runs_ls(self):
        with mock.patch.object(
            sidecar_app,
            "_run",
            return_value={"exit": 0, "stdout": "bin\n", "stderr": ""},
        ) as run:
            code, payload = self._call({"cmd": ["python3", "-c", "print(1)"]})
            self.assertEqual(code, 403)
            self.assertEqual(payload.get("error"), "forbidden_command")
            run.assert_not_called()
            code, payload = self._call({"cmd": ["ls", "-la"]})
            self.assertEqual(code, 200, payload)
            self.assertTrue(payload.get("ok"))
            self.assertEqual(payload.get("stdout"), "bin\n")
            called = run.call_args.args[0]
            self.assertEqual(called[1:3], ["exec", FIXTURE_CONTAINER])
            self.assertEqual(called[3:], ["ls", "-la"])


if __name__ == "__main__":
    unittest.main()
