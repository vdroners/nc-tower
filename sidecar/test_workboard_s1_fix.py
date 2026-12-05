#!/usr/bin/env python3
"""WP-S1 fix round 1 at the sidecar layer (rev-wp-s1 F1, F5-F7; line review X1).

Synthetic boards and temp dirs only. Nothing here touches the live commands
directory, the real audit log or a real approval file.
"""

from __future__ import annotations

import json
import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_workboard_s1 as s1  # noqa: E402  (module import: its classes are not re-collected)
import workboard_command as wc  # noqa: E402

NOW = s1.NOW
HEAD_A = "a" * 40
HEAD_B = "b" * 40


def board(**changes):
    data = s1.board(**changes)
    data["pushdeploy"]["repos"]["gcs"]["head"] = HEAD_A
    data["pushdeploy"]["repos"]["tower"]["head"] = "c" * 40
    return data


def on_board(until_epoch, account="p2"):
    data = board()
    for row in data["accounts"]:
        if row["id"] == account:
            row["overage"] = {"capable": True, "state": "on", "until": wc._iso(until_epoch)}
    return data


def group_rw(path):
    mode = os.stat(path).st_mode
    return bool(mode & stat.S_IRGRP) and bool(mode & stat.S_IWGRP) and not mode & stat.S_IROTH


class R1HeadPreviewTests(unittest.TestCase):
    def test_r1_same_ahead_different_head_gives_a_different_hash(self):
        a = wc.build_preview(s1.query("pushdeploy_run_now", {"repo": "gcs"}), board(), now=NOW)
        moved = board()
        moved["pushdeploy"]["repos"]["gcs"]["head"] = HEAD_B
        b = wc.build_preview(s1.query("pushdeploy_run_now", {"repo": "gcs"}), moved, now=NOW)
        self.assertTrue(a["ok"] and b["ok"], (a, b))
        self.assertEqual(a["facts"]["ahead"], b["facts"]["ahead"])
        self.assertEqual(a["facts"]["head"], HEAD_A)
        self.assertNotEqual(a["preview_hash"], b["preview_hash"])
        body, _ = s1.confirmed_body("pushdeploy_run_now", {"repo": "gcs"}, board())
        self.assertEqual(wc.check_preview(dict(body), moved, NOW), "stale_preview")

    def test_r1_missing_or_null_head_is_409_at_preview_and_confirm(self):
        for head in ("absent", None, "short"):
            brd = board()
            if head == "absent":
                del brd["pushdeploy"]["repos"]["gcs"]["head"]
            else:
                brd["pushdeploy"]["repos"]["gcs"]["head"] = head
            p = wc.build_preview(s1.query("pushdeploy_run_now", {"repo": "gcs"}), brd, now=NOW)
            self.assertEqual((p["reason"], p["http"]), ("head_not_reported", 409), head)
            body, _ = s1.confirmed_body("pushdeploy_run_now", {"repo": "gcs"}, board())
            with TemporaryDirectory() as tmp:
                root = Path(tmp) / "commands"
                result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: brd)
                self.assertEqual((result["reason"], result["http"]), ("head_not_reported", 409))
                self.assertFalse((root / "pending").exists() and any((root / "pending").iterdir()))


class R5FlightFlagTests(unittest.TestCase):
    def test_r5_flight_check_on_every_new_c2_c3_write_only(self):
        flagged = {name for name, spec in wc.VERBS.items() if spec.get("flight_check")}
        self.assertEqual(flagged, {"pushdeploy_resume", "pushdeploy_run_now", "pushdeploy_clear_flag",
                                   "approve_overage"})


class R6FileModeTests(unittest.TestCase):
    def test_r6a_every_sidecar_file_is_group_rw_under_umask_077(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            tmp_modes = []
            original = os.replace

            def spy(src, dst, *a, **k):
                tmp_modes.append((src, os.stat(src).st_mode))
                return original(src, dst, *a, **k)

            old = os.umask(0o077)
            try:
                with patch.object(wc.os, "replace", side_effect=spy):
                    result = wc.submit_command({"verb": "pushdeploy_pause", "args": {}, "user": "sarge",
                                                "idempotency_key": "m-1", "confirm_text": ""},
                                               commands_dir=root, now=lambda: NOW)
                wc.submit_command({"verb": "merge", "args": {}, "user": "sarge", "idempotency_key": "m-2",
                                   "confirm_text": ""}, commands_dir=root, now=lambda: NOW)
            finally:
                os.umask(old)
            pending = root / "pending" / f"{result['uuid']}.json"
            self.assertTrue(group_rw(pending), oct(os.stat(pending).st_mode))
            self.assertTrue(tmp_modes)
            for _src, mode in tmp_modes:
                self.assertTrue(mode & stat.S_IRGRP and mode & stat.S_IWGRP and not mode & stat.S_IROTH, oct(mode))
            self.assertTrue(group_rw(wc.audit_mirror_path(root)))
            self.assertTrue(group_rw(root / ".lock"))
            for folder in (root / "pending", root / "tmp"):
                mode = os.stat(folder).st_mode
                self.assertTrue(mode & stat.S_IRWXG == stat.S_IRWXG, oct(mode))
                self.assertEqual(os.stat(pending).st_gid, os.stat(folder.parent).st_gid)

    def test_r6a_audit_append_refuses_a_symlink(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "victim"
            target.write_text("keep\n", encoding="utf-8")
            link = Path(tmp) / "audit.jsonl"
            os.symlink(target, link)
            self.assertIs(wc.append_audit(link, {"outcome": "ok"}), False)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")

    def test_r6b_append_audit_reports_success(self):
        with TemporaryDirectory() as tmp:
            self.assertIs(wc.append_audit(Path(tmp) / "a.jsonl", {"outcome": "ok"}), True)


class R6PhpRefusalTests(unittest.TestCase):
    def test_r6d_php_refusal_is_audited_with_safe_tokens_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            out = wc.record_php_refusal({"verb": "approve_overage", "user": "sarge", "reason": "never_account",
                                         "note": "free text", "args": {"account": "p1"}},
                                        commands_dir=root, now=lambda: NOW)
            self.assertEqual(out, {"ok": True})
            wc.record_php_refusal({"verb": "<script>alert(1)</script>", "user": "bad user!",
                                   "reason": "extra_arg:../../x y"}, commands_dir=root, now=lambda: NOW)
            wc.record_php_refusal("not a dict", commands_dir=root, now=lambda: NOW)
            lines = s1.mirror_lines(Path(tmp))
            self.assertEqual(len(lines), 3)
            self.assertEqual(
                {k: lines[0][k] for k in ("source", "verb", "user", "outcome", "reason", "detail")},
                {"source": "sidecar", "verb": "approve_overage", "user": "sarge", "outcome": "refused",
                 "reason": "never_account", "detail": "php"},
            )
            self.assertEqual((lines[1]["verb"], lines[1]["user"], lines[1]["reason"]), ("invalid", None, "extra_arg"))
            self.assertEqual((lines[2]["verb"], lines[2]["reason"]), ("invalid", "invalid"))
            raw = wc.audit_mirror_path(root).read_text(encoding="utf-8")
            for text in ("free text", "script", "../", "p1"):
                self.assertNotIn(text, raw)


class R6PhpRefusalHttpTests(s1.S1HttpRouteTests):
    def test_r6d_refusal_endpoint_needs_the_token_and_writes_one_line(self):
        code, _ = self._call("POST", "/ops/workboard/refusal", {"verb": "merge", "user": "sarge",
                                                                "reason": "never_verb"}, token=None)
        self.assertEqual(code, 401)
        code, payload = self._call("POST", "/ops/workboard/refusal", {"verb": "merge<b>", "user": "sarge",
                                                                      "reason": "never_verb", "x": "y"})
        self.assertEqual((code, payload), (200, {"ok": True}))
        lines = s1.mirror_lines(Path(self.tmp.name))
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["verb"], lines[0]["reason"], lines[0]["detail"]), ("invalid", "never_verb", "php"))

    # The inherited route tests are already run by test_workboard_s1.
    test_retired_and_never_verbs_400_over_http = None
    test_p1_overage_400_over_http = None
    test_preview_then_confirm_round_trip = None
    test_audit_and_preview_need_the_token = None


class R7ShortenTests(unittest.TestCase):
    def test_r7_shorten_is_c1_single_confirm_with_a_preview(self):
        spec = wc.VERBS["shorten_overage"]
        self.assertEqual((spec["class"], spec["args"]), ("C1", {"account": "account", "until": "until"}))
        self.assertTrue(spec.get("preview"))
        self.assertNotIn("confirm", spec)
        self.assertFalse(spec.get("flight_check"))
        self.assertTrue(spec.get("needs_board", True))
        self.assertFalse(wc.touches_running("shorten_overage"))
        until = wc._iso(NOW + 3600)
        p = wc.build_preview(s1.query("shorten_overage", {"account": "p2", "until": until}),
                             on_board(NOW + 3 * 3600), now=NOW)
        self.assertTrue(p["ok"], p)
        self.assertEqual((p["class"], p["confirm"], p["phrase"]), ("C1", "single", None))
        self.assertEqual(set(p["facts"]), {"account", "state", "current_until", "requested_until", "direction"})
        self.assertEqual(p["facts"]["direction"], "shorter")
        body, _ = s1.confirmed_body("shorten_overage", {"account": "p2", "until": until}, on_board(NOW + 3 * 3600))
        self.assertEqual(body["confirm_text"], "")
        self.assertTrue(wc.validate_request(body, now=NOW)["ok"])

    def test_r7_extension_or_new_approval_is_not_a_shortening(self):
        until = wc._iso(NOW + 2 * 3600)
        for brd in (on_board(NOW + 3600), on_board(NOW + 2 * 3600), board()):
            p = wc.build_preview(s1.query("shorten_overage", {"account": "p2", "until": until}), brd, now=NOW)
            self.assertEqual((p.get("reason"), p.get("http")), ("not_a_shortening", 409))

    def test_r7_missing_hash_and_p1_refused(self):
        until = wc._iso(NOW + 3600)
        body, _ = s1.confirmed_body("shorten_overage", {"account": "p2", "until": until}, on_board(NOW + 3 * 3600))
        del body["preview_hash"]
        self.assertEqual(wc.validate_request(body, now=NOW)["reason"], "preview_required")
        for account in ("p1", "P1", "claude-p1"):
            bad = {"verb": "shorten_overage", "args": {"account": account, "until": until}, "user": "sarge",
                   "idempotency_key": "k", "confirm_text": ""}
            self.assertEqual(wc.validate_request(bad, now=NOW)["reason"], "never_account")
            p = wc.build_preview(s1.query("shorten_overage", {"account": account, "until": until}), board(), now=NOW)
            self.assertEqual(p["reason"], "never_account")

    def test_r7_stale_shorten_is_409_at_confirm(self):
        until = wc._iso(NOW + 3600)
        body, _ = s1.confirmed_body("shorten_overage", {"account": "p2", "until": until}, on_board(NOW + 3 * 3600))
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            moved = on_board(NOW + 2 * 3600)
            result = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: moved)
            self.assertEqual((result["reason"], result["http"]), ("stale_preview", 409))


if __name__ == "__main__":
    unittest.main()
