#!/usr/bin/env python3
"""WP-D5: /ops/workboard?view= over the real handler. 400, 200 + ETag, 304.

No live sidecar, no live token, a temp board file.
"""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import app as sidecar_app
from test_workboard import _d5_board

FIXTURE_TOKEN = "views-http-test-token"


class _NoRedirect(urllib.request.HTTPErrorProcessor):
    def http_response(self, request, response):
        return response

    https_response = http_response


class WorkboardViewsHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved_token = sidecar_app.TOKEN
        cls._saved_root = sidecar_app.OPS_ROOT
        sidecar_app.TOKEN = FIXTURE_TOKEN
        cls.tmp = TemporaryDirectory(prefix="wp-d5-http-")
        root = Path(cls.tmp.name)
        (root / "state").mkdir()
        board = _d5_board()
        board["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        (root / "state" / "workboard.json").write_text(json.dumps(board))
        sidecar_app.OPS_ROOT = root
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), sidecar_app.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=5)
        sidecar_app.TOKEN = cls._saved_token
        sidecar_app.OPS_ROOT = cls._saved_root
        cls.tmp.cleanup()

    def _get(self, query="", inm=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/ops/workboard{query}")
        req.add_header("X-Ops-Token", FIXTURE_TOKEN)
        if inm:
            req.add_header("If-None-Match", inm)
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(req) as resp:
            return resp.status, resp.read(), resp.headers

    def test_unknown_view_400(self):
        status, body, _ = self._get("?view=nope")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"], "bad_view")

    def test_unsliced_document_is_schema_one(self):
        status, body, headers = self._get()
        self.assertEqual(status, 200)
        doc = json.loads(body)
        self.assertEqual(doc["data"]["schema"], 1)
        self.assertEqual(len(doc["data"]["items"]), 346)
        self.assertTrue(headers["ETag"])

    def test_nonfinite_numeric_fields_are_omitted_from_json(self):
        board_path = Path(self.tmp.name) / "state" / "workboard.json"
        original = board_path.read_bytes()
        self.addCleanup(board_path.write_bytes, original)
        board = json.loads(original)
        board["pushdeploy"].update(last_run=float("nan"), last_run_age_s=float("inf"))
        board["accounts"][0]["cost"].update(
            today_usd=float("-inf"), week_usd=12.5, overage_usd=float("nan"),
        )
        board["freetier"]["resets"].append({"provider": "another", "until": "2026-12-03T17:00:00Z"})
        board_path.write_text(json.dumps(board))

        status, body, _ = self._get()
        self.assertEqual(status, 200)
        data = json.loads(body, parse_constant=self.fail)["data"]
        self.assertNotIn("last_run", data["pushdeploy"])
        self.assertNotIn("last_run_age_s", data["pushdeploy"])
        cost = data["accounts"][0]["cost"]
        self.assertNotIn("today_usd", cost)
        self.assertNotIn("overage_usd", cost)
        self.assertEqual(cost["week_usd"], 12.5)
        self.assertIsNone(cost["estimate_usd"])
        self.assertEqual([row["until"] for row in data["freetier"]["resets"]],
                         [1764790000.0, "2026-12-03T17:00:00Z"])

    def test_summary_then_304(self):
        status, body, headers = self._get("?view=summary")
        self.assertEqual(status, 200)
        self.assertLess(len(body), 60 * 1024)
        etag = headers["ETag"]
        status, body, h2 = self._get("?view=summary", inm=etag)
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        self.assertIsNone(h2.get("Content-Length"))
        self.assertEqual(h2["ETag"], etag)
        status, _, _ = self._get("?view=freeroute", inm=etag)
        self.assertEqual(status, 200)

    def test_invalid_query_is_400_even_when_empty_or_unknown(self):
        for q in ("?view=summary&junk=1", "?view=summary&stage=", "?view=pipeline&limit=",
                  "?view=pipeline&limit=9999", "?view=", "?stage=failed", "?view=pipeline&view=summary",
                  "?view=pipeline&stage=gate%0A", "?view=summary&view=summary"):
            try:
                status, _, _ = self._get(q)
            except urllib.error.HTTPError as exc:
                status = exc.code
            self.assertEqual(status, 400, q)

    def test_token_still_required(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/ops/workboard?view=summary")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
