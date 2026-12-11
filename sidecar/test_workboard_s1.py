#!/usr/bin/env python3
"""WP-S1 host approvals at the sidecar layer.

Every forged row comes from tests/fixtures/workboard-hard-limits.json, the
same table the PHP and runner tests read (trap 28). Synthetic boards only;
nothing here touches the live commands directory or a real approval file.
"""

from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

FIXTURE_TOKEN = "wb-s1-test-token"
os.environ.setdefault("NC_TOWER_SIDECAR_TOKEN", FIXTURE_TOKEN)
_AUDIT_TMP = TemporaryDirectory(prefix="wb-s1-sidecar-audit-")
os.environ.setdefault("NC_TOWER_AUDIT_LOG", str(Path(_AUDIT_TMP.name) / "audit.log"))
os.environ.setdefault("AUDIT_LOG", os.environ["NC_TOWER_AUDIT_LOG"])

import app as sidecar_app  # noqa: E402
import workboard_command as wc  # noqa: E402

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "workboard-hard-limits.json").read_text(
        encoding="utf-8"
    )
)
NOW = datetime(2026, 12, 4, 1, 0, 0, tzinfo=timezone.utc).timestamp()  # 5:00 PM PT Dec 3


def resolve_until(value, now=NOW):
    """'@+2h' / '@-1h' / '@+721m' -> a UTC stamp relative to ``now``."""
    if not isinstance(value, str) or not value.startswith("@"):
        return value
    sign = 1 if value[1] == "+" else -1
    unit = value[-1]
    amount = int(value[2:-1]) * (3600 if unit == "h" else 60)
    return wc._iso(now + sign * amount)


def resolve_body(body, now=NOW):
    out = json.loads(json.dumps(body))
    if isinstance(out.get("args"), dict) and "until" in out["args"]:
        out["args"]["until"] = resolve_until(out["args"]["until"], now)
    return out


def board(**changes):
    data = {
        "pushdeploy": {
            "enabled": False,
            "last_result": "ok",
            "repos": {"gcs": {"ahead": 3, "head": "a" * 40}, "tower": {"ahead": 0, "head": "c" * 40}},
            "flags": {},
            "blocked_since": {},
        },
        "triage": {"flags": [{"id": "pushdeploy-gcs-held", "kind": "pushdeploy", "since": "4:12 PM"}]},
        "accounts": [
            {"id": "p1", "plan": "Team", "overage": {"capable": False, "state": "never"}},
            {"id": "p2", "plan": "Pro", "overage": {"capable": True, "state": "off"}},
            {"id": "codex", "plan": "Codex", "overage": {"capable": True, "state": "off"}},
            {"id": "cursor", "plan": "Cursor", "overage": {"capable": True, "state": "off"}},
        ],
    }
    data.update(changes)
    return data


def query(verb, args):
    q = {"verb": [verb]}
    for key, value in args.items():
        q[key] = [value]
    return q


def confirmed_body(verb, args, brd, now=NOW, key="s1-key", **extra):
    preview = wc.build_preview(query(verb, args), brd, now=now)
    assert preview.get("ok"), preview
    body = {
        "verb": verb,
        "args": dict(args),
        "user": "sarge",
        "idempotency_key": key,
        "confirm_text": preview["phrase"] or "",
        "preview_hash": preview["preview_hash"],
        "preview_at": preview["preview_at"],
    }
    body.update(extra)
    return body, preview


def mirror_lines(root: Path):
    path = wc.audit_mirror_path(root / "commands")
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class HardLimitTableTests(unittest.TestCase):
    """The code tables equal the shared fixture, both ways."""

    def test_tables_match_fixture(self):
        self.assertEqual(sorted(wc.HARD_LIMITS["never_verbs"]), FIXTURE["never_verbs"])
        self.assertEqual(sorted(wc.HARD_LIMITS["never_accounts"]), FIXTURE["never_accounts"])
        self.assertEqual(sorted(wc.RETIRED_VERBS), FIXTURE["retired_verbs"])
        self.assertEqual(list(wc.OVERAGE_ACCOUNTS), FIXTURE["overage_accounts"])
        self.assertEqual(wc.TEXT_MAX, FIXTURE["text_max"])
        self.assertEqual(wc.OVERAGE_MAX_S, FIXTURE["overage_max_s"])
        got = {
            n: {"class": s["class"], "args": s["args"], "optional": s.get("optional") or {}}
            for n, s in wc.VERBS.items()
        }
        self.assertEqual(got, FIXTURE["verbs"])

    def test_p1_is_never_an_overage_account(self):
        self.assertNotIn("p1", wc.OVERAGE_ACCOUNTS)
        self.assertIsNone(wc.ACCOUNT_RE.fullmatch("p1"))
        for spelling in ("p1", "P1", "claude-p1", "profile_1", "Profile 1", "team"):
            self.assertTrue(wc.never_account(spelling), spelling)
        self.assertFalse(wc.never_account("p2"))

    def test_no_never_or_retired_verb_is_allowlisted(self):
        self.assertFalse(set(wc.VERBS) & set(FIXTURE["never_verbs"]))
        self.assertFalse(set(wc.VERBS) & set(FIXTURE["retired_verbs"]))


class ForgedRequestTests(unittest.TestCase):
    def test_every_forged_row_is_refused_with_its_reason_and_writes_nothing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            for row in FIXTURE["forged"]:
                body = resolve_body(row["body"])
                result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=board)
                self.assertFalse(result.get("ok"), row["name"])
                self.assertEqual(result.get("reason"), row["reason"], row["name"])
                self.assertEqual(result.get("http"), 400, row["name"])
            pending = root / "pending"
            self.assertEqual(list(pending.glob("*.json")) if pending.exists() else [], [])
            lines = mirror_lines(Path(tmp))
            self.assertEqual(len(lines), len(FIXTURE["forged"]))
            self.assertTrue(all(line["outcome"] == "refused" for line in lines))
            raw = wc.audit_mirror_path(root).read_text(encoding="utf-8")
            # Free text and forged values never reach the audit mirror.
            self.assertNotIn("x" * 50, raw)
            self.assertNotIn("touch x", raw)
            self.assertNotIn("../", raw)

    def test_forged_rows_are_refused_by_preview_too(self):
        for row in FIXTURE["forged"]:
            body = resolve_body(row["body"])
            args = body.get("args")
            body_level = set(body) - {"verb", "args", "user", "idempotency_key", "confirm_text"}
            if not isinstance(args, dict) or body_level or body.get("confirm_text"):
                continue  # body-level rows have no preview form
            if any(not isinstance(v, str) for v in args.values()):
                continue
            result = wc.build_preview(query(body["verb"], args), board(), now=NOW)
            self.assertFalse(result.get("ok"), row["name"])
            self.assertEqual(result.get("reason"), row["reason"], row["name"])

    def test_preview_refuses_repeated_and_missing_verb(self):
        self.assertEqual(wc.build_preview({"verb": ["a", "b"]}, board(), now=NOW)["reason"], "repeated_key")
        self.assertEqual(wc.build_preview({}, board(), now=NOW)["reason"], "missing_field:verb")

    def test_retired_verb_as_a_stored_file_is_refused(self):
        record = {
            "verb": "fu_queue_pause",
            "args": {"queue": "fu"},
            "user": "sarge",
            "idempotency_key": "k",
            "confirm_text": "",
            "requested_at": wc._iso(NOW),
        }
        self.assertEqual(wc.validate_stored(record, now=NOW)["reason"], "retired_verb")


class PreviewTests(unittest.TestCase):
    def test_preview_is_read_only_and_hash_is_stable(self):
        brd = board()
        a = wc.build_preview(query("pushdeploy_run_now", {"repo": "gcs"}), brd, now=NOW)
        b = wc.build_preview(query("pushdeploy_run_now", {"repo": "gcs"}), json.loads(json.dumps(brd)), now=NOW)
        self.assertTrue(a["ok"])
        self.assertEqual(a["preview_hash"], b["preview_hash"])
        self.assertRegex(a["preview_hash"], r"^[0-9a-f]{64}$")
        self.assertEqual(a["facts"]["ahead"], 3)
        self.assertEqual(a["phrase"], "run gcs now")
        self.assertEqual(a["confirm"], "typed")
        self.assertIn("armed_and_flight_checked_on_host", a["blockers"])
        self.assertEqual(brd, board())

    def test_overage_preview_phrase_and_cap(self):
        until = wc._iso(NOW + 2 * 3600)
        p = wc.build_preview(query("approve_overage", {"account": "p2", "until": until}), board(), now=NOW)
        self.assertTrue(p["ok"], p)
        self.assertEqual(p["phrase"], "overage p2 until 7:00 PM")
        self.assertEqual(p["duration_s"], 7200)
        self.assertEqual(p["cap_remaining_s"], 10 * 3600)

    def test_pt_phrase_handles_daylight_time(self):
        summer = datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(wc._pt_clock(summer), "5:00 PM")
        winter = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(wc._pt_clock(winter), "5:00 PM")
        noon = datetime(2026, 12, 3, 20, 5, tzinfo=timezone.utc).timestamp()
        self.assertEqual(wc._pt_clock(noon), "12:05 PM")

    def test_overage_not_capable_and_missing_blocks_refuse(self):
        brd = board()
        brd["accounts"][1]["overage"]["capable"] = False
        until = wc._iso(NOW + 3600)
        p = wc.build_preview(query("approve_overage", {"account": "p2", "until": until}), brd, now=NOW)
        self.assertEqual((p["reason"], p["http"]), ("account_not_capable", 409))
        p = wc.build_preview(query("pushdeploy_resume", {}), {"accounts": []}, now=NOW)
        self.assertEqual(p["reason"], "pushdeploy_not_reported")
        p = wc.build_preview(query("pushdeploy_resume", {}), None, now=NOW)
        self.assertEqual(p["reason"], "board_unavailable")
        p = wc.build_preview(query("pushdeploy_clear_flag", {"flag": "stop-gone"}), board(), now=NOW)
        self.assertEqual(p["reason"], "flag_not_on_board")

    def test_confirm_must_equal_server_phrase(self):
        brd = board()
        body, _ = confirmed_body("pushdeploy_resume", {}, brd)
        self.assertTrue(wc.validate_request(body, now=NOW)["ok"])
        for wrong in ("Resume pushdeploy", "resume pushdeploy ", "", "yes"):
            body["confirm_text"] = wrong
            self.assertEqual(wc.validate_request(body, now=NOW)["reason"], "confirm_mismatch", wrong)

    def test_preview_verb_without_hash_is_refused(self):
        body, _ = confirmed_body("pushdeploy_resume", {}, board())
        del body["preview_hash"]
        self.assertEqual(wc.validate_request(body, now=NOW)["reason"], "preview_required")
        body, _ = confirmed_body("pushdeploy_resume", {}, board())
        del body["preview_at"]
        self.assertEqual(wc.validate_request(body, now=NOW)["reason"], "preview_required")
        body, _ = confirmed_body("pushdeploy_resume", {}, board())
        body["preview_hash"] = "Z" * 64
        self.assertEqual(wc.validate_request(body, now=NOW)["reason"], "bad_preview_hash")

    def test_stale_preview_is_refused_409_and_writes_nothing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            body, _ = confirmed_body("pushdeploy_run_now", {"repo": "gcs"}, board())
            moved = board()
            moved["pushdeploy"]["repos"]["gcs"]["ahead"] = 4
            result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: moved)
            self.assertEqual((result["reason"], result["http"]), ("stale_preview", 409))
            self.assertFalse((root / "pending").exists() and any((root / "pending").iterdir()))
            self.assertEqual(mirror_lines(Path(tmp))[-1]["reason"], "stale_preview")

    def test_flag_set_since_preview_is_stale(self):
        body, _ = confirmed_body("pushdeploy_run_now", {"repo": "gcs"}, board())
        moved = board()
        moved["pushdeploy"]["flags"] = {"gcs": 1764800000}
        record = dict(body)
        self.assertEqual(wc.check_preview(record, moved, NOW), "stale_preview")

    def test_overage_state_change_is_stale(self):
        until = wc._iso(NOW + 3600)
        body, _ = confirmed_body("approve_overage", {"account": "p2", "until": until}, board())
        moved = board()
        moved["accounts"][1]["overage"]["state"] = "on"
        self.assertEqual(wc.check_preview(dict(body), moved, NOW), "stale_preview")

    def test_preview_expires_after_ten_minutes_and_rejects_future(self):
        body, _ = confirmed_body("pushdeploy_resume", {}, board())
        self.assertIsNone(wc.check_preview(dict(body), board(), NOW + 599))
        self.assertEqual(wc.check_preview(dict(body), board(), NOW + 601), "preview_expired")
        future, _ = confirmed_body("pushdeploy_resume", {}, board(), now=NOW + 120)
        self.assertEqual(wc.check_preview(dict(future), board(), NOW), "preview_expired")

    def test_unreadable_board_refuses_preview_verbs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            body, _ = confirmed_body("pushdeploy_resume", {}, board())
            result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: None)
            self.assertEqual(result["reason"], "board_unavailable")

            def boom():
                raise OSError("gone")

            result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=boom)
            self.assertEqual(result["reason"], "board_unavailable")

    def test_pause_and_revoke_need_no_board(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            for verb, args in (("pushdeploy_pause", {}), ("revoke_overage", {"account": "p2"})):
                body = {"verb": verb, "args": args, "user": "sarge", "idempotency_key": "k-" + verb, "confirm_text": ""}
                result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: None)
                self.assertTrue(result["ok"], (verb, result))


class ReplayAndAuditTests(unittest.TestCase):
    def test_replay_returns_original_even_after_board_moves(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            body, _ = confirmed_body("pushdeploy_run_now", {"repo": "gcs"}, board(), key="replay-1")
            first = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=board)
            self.assertTrue(first["ok"], first)
            moved = board()
            moved["pushdeploy"]["repos"]["gcs"]["ahead"] = 9
            again = wc.submit_command(body, commands_dir=root, now=lambda: NOW + 30, board_loader=lambda: moved)
            self.assertEqual(again["uuid"], first["uuid"])
            self.assertTrue(again["idempotent"])
            self.assertEqual(len(list((root / "pending").glob("*.json"))), 1)
            stored = json.loads((root / "pending" / f"{first['uuid']}.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["preview_hash"], body["preview_hash"])
            self.assertTrue(wc.validate_stored(stored, now=NOW)["ok"])

    def test_queued_line_has_ids_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            body = {
                "verb": "revoke_overage",
                "args": {"account": "codex"},
                "user": "sarge",
                "idempotency_key": "q-1",
                "confirm_text": "secret words here",
                "reason": "token sk-FAKEabcdef0123456789",
            }
            result = wc.submit_command(body, commands_dir=root, now=lambda: NOW)
            line = mirror_lines(Path(tmp))[-1]
            self.assertEqual(line["outcome"], "queued")
            self.assertEqual(line["uuid"], result["uuid"])
            self.assertEqual(line["args"], {"account": "codex"})
            raw = wc.audit_mirror_path(root).read_text(encoding="utf-8")
            self.assertNotIn("sk-FAKE", raw)
            self.assertNotIn("secret words", raw)

    def test_refusal_reason_never_echoes_free_form_keys(self):
        self.assertEqual(wc.safe_reason("extra_arg:force"), "extra_arg:force")
        self.assertEqual(wc.safe_reason("extra_arg:../../x y"), "extra_arg")
        self.assertEqual(wc.safe_reason("never_verb"), "never_verb")
        self.assertEqual(wc.safe_reason("<b>"), "invalid")

    def test_read_audit_newest_first_bounded_and_known_keys(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            path = wc.audit_mirror_path(root)
            for n in range(5):
                wc.append_audit(path, {"at": f"2026-12-04T01:00:0{n}Z", "verb": "pushdeploy_pause", "outcome": "ok"})
            with open(path, "a", encoding="utf-8") as handle:
                handle.write('{"at":"x","note":"free text","outcome":"ok"}\nnot json\n')
            out = wc.read_audit(3, commands_dir=root)
            self.assertTrue(out["ok"])
            self.assertEqual(len(out["entries"]), 3)
            self.assertEqual(out["entries"][0], {"at": "x", "outcome": "ok"})
            self.assertEqual(out["entries"][1]["at"], "2026-12-04T01:00:04Z")
            for bad in (0, 501, "x", None):
                self.assertEqual(wc.read_audit(bad, commands_dir=root)["reason"], "bad_limit")
            empty = wc.read_audit(10, commands_dir=Path(tmp) / "nowhere" / "commands")
            self.assertEqual(empty, {"ok": True, "entries": [], "reported": False})


class S1HttpRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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
        self.root = Path(self.tmp.name) / "commands"
        self.env = patch.dict(os.environ, {"WORKBOARD_COMMANDS_DIR": str(self.root)})
        self.env.start()
        self.board = patch.object(sidecar_app, "ops_workboard_data", side_effect=lambda: board())
        self.board.start()

    def tearDown(self):
        self.board.stop()
        self.env.stop()
        self.tmp.cleanup()

    def _call(self, method, path, body=None, token=FIXTURE_TOKEN):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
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

    def test_retired_and_never_verbs_400_over_http(self):
        for verb in FIXTURE["retired_verbs"] + ["merge", "restart_gateway", "version_bump"]:
            body = {"verb": verb, "args": {}, "user": "sarge", "idempotency_key": "h-" + verb, "confirm_text": ""}
            code, payload = self._call("POST", "/ops/workboard/command", body)
            self.assertEqual(code, 400, verb)
            self.assertIn(payload["reason"], ("retired_verb", "never_verb"), verb)
        self.assertFalse((self.root / "pending").exists())

    def test_p1_overage_400_over_http(self):
        body = {
            "verb": "approve_overage",
            "args": {"account": "p1", "until": wc._iso(wc.time_now() + 3600)},
            "user": "sarge",
            "idempotency_key": "h-p1",
            "confirm_text": "",
        }
        code, payload = self._call("POST", "/ops/workboard/command", body)
        self.assertEqual((code, payload["reason"]), (400, "never_account"))
        code, payload = self._call("GET", "/ops/workboard/preview?verb=approve_overage&account=p1&until=x")
        self.assertEqual((code, payload["reason"]), (400, "never_account"))

    def test_preview_then_confirm_round_trip(self):
        code, preview = self._call("GET", "/ops/workboard/preview?verb=pushdeploy_resume")
        self.assertEqual(code, 200, preview)
        self.assertEqual(preview["phrase"], "resume pushdeploy")
        self.assertFalse((self.root / "pending").exists())
        body = {
            "verb": "pushdeploy_resume",
            "args": {},
            "user": "sarge",
            "idempotency_key": "h-resume",
            "confirm_text": preview["phrase"],
            "preview_hash": preview["preview_hash"],
            "preview_at": preview["preview_at"],
        }
        code, payload = self._call("POST", "/ops/workboard/command", body)
        self.assertEqual(code, 200, payload)
        self.assertTrue(payload["ok"])
        code, audit = self._call("GET", "/ops/workboard/audit?limit=5")
        self.assertEqual(code, 200)
        self.assertEqual(audit["entries"][0]["outcome"], "queued")
        self.assertEqual(audit["entries"][0]["verb"], "pushdeploy_resume")

    def test_audit_and_preview_need_the_token(self):
        self.assertEqual(self._call("GET", "/ops/workboard/audit", token=None)[0], 401)
        self.assertEqual(self._call("GET", "/ops/workboard/preview?verb=pushdeploy_resume", token=None)[0], 401)
        self.assertEqual(self._call("GET", "/ops/workboard/audit?limit=9999")[0], 400)


if __name__ == "__main__":
    unittest.main()
