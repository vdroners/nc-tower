#!/usr/bin/env python3
"""POST handler errors stay generic. The exception text is audited, not returned.

No live sidecar, no docker, no live token.
"""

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

# Fixture only. Never a live ops token.
FIXTURE_TOKEN = "post-error-test-token"
LEAK = "leak-marker-/var/lib/nc-tower/not-a-real-path"


class PostErrorRedactionTests(unittest.TestCase):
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
        self.tmp = TemporaryDirectory(prefix="twa-post-audit-")
        self._saved_audit = sidecar_app.AUDIT_LOG
        sidecar_app.AUDIT_LOG = Path(self.tmp.name) / "audit.log"

    def tearDown(self):
        sidecar_app.AUDIT_LOG = self._saved_audit
        self.tmp.cleanup()

    def _call(self, path: str, body: dict | None = None, token: str | None = FIXTURE_TOKEN):
        data = json.dumps({} if body is None else body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method="POST",
        )
        req.add_header("Content-Type", "application/json")
        if token is not None:
            req.add_header("X-Ops-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw), raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            payload = json.loads(raw) if raw else {}
            return exc.code, payload, raw

    def test_post_exception_body_is_internal_and_audit_keeps_the_text(self):
        def boom(_body):
            raise RuntimeError(LEAK)

        with mock.patch.object(sidecar_app, "host_fan_set", side_effect=boom):
            code, payload, raw = self._call("/host/fan", {"mode": "auto"})
        self.assertEqual(code, 500)
        self.assertEqual(payload, {"ok": False, "error": "internal"})
        self.assertNotIn(LEAK, raw)
        self.assertNotIn("RuntimeError", raw)
        self.assertNotIn("not-a-real-path", raw)
        log = sidecar_app.AUDIT_LOG.read_text(encoding="utf-8")
        self.assertIn("POST path=/host/fan", log)
        self.assertIn("RuntimeError", log)
        self.assertIn(LEAK, log)

    def test_missing_or_wrong_token_stays_unauthorized(self):
        code, payload, raw = self._call("/host/fan", token=None)
        self.assertEqual(code, 401)
        self.assertEqual(payload.get("error"), "unauthorized")
        self.assertNotIn("internal", payload.get("error", ""))
        self.assertNotIn(LEAK, raw)
        code, payload, raw = self._call("/host/fan", token="wrong-token")
        self.assertEqual(code, 401)
        self.assertEqual(payload.get("error"), "unauthorized")
        self.assertNotIn(LEAK, raw)

    def test_post_with_no_configured_token_is_token_required(self):
        # POST with no token configured is 403 token_required, including
        # when a header is presented. 401 token_not_configured is the GET rule.
        saved = sidecar_app.TOKEN
        sidecar_app.TOKEN = ""
        try:
            code, payload, raw = self._call("/host/fan", token=FIXTURE_TOKEN)
            self.assertEqual(code, 403)
            self.assertEqual(payload.get("error"), "token_required")
            self.assertNotIn(LEAK, raw)
            self.assertNotIn("internal", raw)
        finally:
            sidecar_app.TOKEN = saved


if __name__ == "__main__":
    unittest.main()
