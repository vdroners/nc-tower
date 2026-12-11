#!/usr/bin/env python3
"""WP-S1 fix round 2 at the sidecar layer (rev-wp-s1 re-review F1, F4; F5 ruling pin).

Synthetic boards and temp dirs only. Nothing here touches the live commands
directory, the real audit log or a real approval file.
"""

from __future__ import annotations

import errno
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_workboard_s1 as s1  # noqa: E402  (module import: its classes are not re-collected)
import workboard_command as wc  # noqa: E402

NOW = s1.NOW
REAL_WRITE = os.write
REAL_READ_TEXT = Path.read_text


def one_byte_writes(fd, data):
    return REAL_WRITE(fd, bytes(data)[:1])


def zero_writes(fd, data):
    return 0


def short_then_error(fd, data):
    if bytes(data)[:1] == b"{":
        return REAL_WRITE(fd, bytes(data)[:1])
    raise OSError(errno.EIO, "injected")


class S1ShortWriteTests(unittest.TestCase):
    def test_s1_append_audit_and_atomic_write_complete_on_one_byte_writes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = {"at": "2026-12-04T01:00:00Z", "source": "sidecar", "verb": "pushdeploy_pause",
                     "outcome": "queued", "user": "sarge"}
            with patch("os.write", one_byte_writes):
                self.assertIs(wc.append_audit(root / "audit.jsonl", entry), True)
                wc._atomic_write(root / "commands" / "pending" / "a.json", {"k": "v" * 200})
            self.assertEqual(json.loads((root / "audit.jsonl").read_text(encoding="utf-8")), entry)
            self.assertEqual(json.loads((root / "commands" / "pending" / "a.json").read_text(encoding="utf-8")),
                             {"k": "v" * 200})

    def test_s1_append_audit_false_on_zero_or_short_then_error(self):
        for writer in (zero_writes, short_then_error):
            with TemporaryDirectory() as tmp:
                with patch("os.write", writer):
                    ok = wc.append_audit(Path(tmp) / "audit.jsonl", {"outcome": "queued", "source": "sidecar"})
                self.assertIs(ok, False, writer.__name__)

    def test_s1_atomic_write_raises_and_never_publishes_a_partial_file(self):
        for writer in (zero_writes, short_then_error):
            with TemporaryDirectory() as tmp:
                final = Path(tmp) / "commands" / "pending" / "a.json"
                with patch("os.write", writer):
                    with self.assertRaises(OSError):
                        wc._atomic_write(final, {"k": "v"})
                self.assertFalse(final.exists(), writer.__name__)

    def test_s1_write_all_is_the_one_helper(self):
        src = Path(wc.__file__).read_text(encoding="utf-8")
        self.assertEqual(src.count("os.write("), 1, "only write_all calls os.write")
        runner_src = (Path(wc.__file__).resolve().parents[1] / "tools" / "workboard" / "runner.py").read_text(
            encoding="utf-8")
        self.assertNotIn("os.write(", runner_src)


class S4ReplayDuringMoveTests(unittest.TestCase):
    """The runner moves pending -> processing -> done (done is written before
    processing is removed) without the submit lock. A lookup must not miss."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name) / "commands"
        self.body = {"verb": "pushdeploy_pause", "args": {}, "user": "sarge", "idempotency_key": "move-k1",
                     "confirm_text": ""}

    def tearDown(self):
        self._tmp.cleanup()

    def submit(self, body, at=NOW):
        return wc.submit_command(body, commands_dir=self.root, now=lambda: at)

    def json_names(self, folder):
        directory = self.root / folder
        return sorted(p.name for p in directory.glob("*.json")) if directory.is_dir() else []

    def before_read(self, action):
        """Run ``action(path)`` once per path, just before its first read."""
        fired = set()

        def read_text(path, *args, **kwargs):
            if str(path) not in fired:
                fired.add(str(path))
                action(Path(path))
            return REAL_READ_TEXT(path, *args, **kwargs)

        return patch.object(Path, "read_text", read_text)

    def finish(self, command_id):
        """What the runner's _finish does: done/ first, then remove processing/."""
        processing = self.root / "processing" / f"{command_id}.json"
        record = json.loads(REAL_READ_TEXT(processing, encoding="utf-8"))
        wc._atomic_write(self.root / "done" / f"{command_id}.json",
                         {"ok": True, "result": {}, "finished_at": wc._iso(NOW + 5),
                          "idempotency_key": record["idempotency_key"], "requested_at": record["requested_at"]})
        processing.unlink()

    def test_s4_pending_to_processing_between_list_and_read_still_replays(self):
        first = self.submit(self.body)
        uid = first["uuid"]
        wc.ensure_shared_dir(self.root / "processing")

        def claim(path):
            if path.parent.name == "pending" and path.stem == uid:
                os.rename(path, self.root / "processing" / path.name)

        with self.before_read(claim):
            again = self.submit(self.body, at=NOW + 60)
        self.assertEqual((again["uuid"], again["idempotent"]), (uid, True))
        self.assertEqual(self.json_names("pending"), [])
        self.assertEqual(self.json_names("processing"), [f"{uid}.json"])

    def test_s4_processing_to_done_between_list_and_read_still_replays(self):
        first = self.submit(self.body)
        uid = first["uuid"]
        wc.ensure_shared_dir(self.root / "processing")
        os.rename(self.root / "pending" / f"{uid}.json", self.root / "processing" / f"{uid}.json")

        def complete(path):
            if path.parent.name == "processing" and path.stem == uid:
                self.finish(uid)

        with self.before_read(complete):
            again = self.submit(self.body, at=NOW + 60)
        self.assertEqual((again["uuid"], again["idempotent"]), (uid, True))
        self.assertEqual(self.json_names("pending"), [])
        self.assertEqual(self.json_names("done"), [f"{uid}.json"])

    def test_s4_both_moves_in_one_lookup_still_replay(self):
        first = self.submit(self.body)
        uid = first["uuid"]
        wc.ensure_shared_dir(self.root / "processing")

        def runner_pass(path):
            if path.parent.name == "pending" and path.stem == uid:
                os.rename(path, self.root / "processing" / path.name)
            elif path.parent.name == "processing" and path.stem == uid:
                self.finish(uid)

        with self.before_read(runner_pass):
            again = self.submit(self.body, at=NOW + 60)
        self.assertEqual((again["uuid"], again["idempotent"]), (uid, True))
        self.assertEqual(self.json_names("pending"), [])

    def test_s4_unrelated_vanished_files_are_ignored(self):
        target = self.submit(self.body)["uuid"]
        wc.ensure_shared_dir(self.root / "processing")
        os.rename(self.root / "pending" / f"{target}.json", self.root / "processing" / f"{target}.json")
        self.finish(target)
        other = self.submit(dict(self.body, idempotency_key="other-k"))["uuid"]

        def vanish(path):
            if path.stem == other:
                path.unlink()

        with self.before_read(vanish):
            again = self.submit(self.body, at=NOW + 60)
        self.assertEqual((again["uuid"], again["idempotent"]), (target, True))
        fresh_other = self.submit(dict(self.body, idempotency_key="third-k"), at=NOW + 61)
        self.assertTrue(fresh_other["ok"], fresh_other)
        self.assertFalse(fresh_other["idempotent"])

    def test_s4_lookup_lists_lazily_in_movement_order(self):
        order = []
        real = wc._list_folder

        def spy(root, folder):
            order.append(("list", folder))
            return real(root, folder)

        self.submit(self.body)
        wc.ensure_shared_dir(self.root / "processing")
        wc.ensure_shared_dir(self.root / "done")

        def read(path):
            order.append(("read", path.parent.name))

        with patch.object(wc, "_list_folder", spy), self.before_read(read):
            wc._matching_uuid(self.root, "no-such-key", NOW)
        self.assertEqual(order, [("list", "pending"), ("read", "pending"), ("list", "processing"),
                                 ("list", "done")])


class F5RulingPinTests(unittest.TestCase):
    """Ruling (Alfred r2, gate F5 rejected): an exact overage retry whose until
    has passed is refused until_past before the replay lookup. Fail-safe:
    nothing is queued a second time."""

    def test_f5_expired_retry_refuses_until_past_and_writes_nothing(self):
        brd = s1.board()
        until = wc._iso(NOW + 300)
        body, _ = s1.confirmed_body("approve_overage", {"account": "p2", "until": until}, brd, key="f5-key")
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "commands"
            first = wc.submit_command(body, commands_dir=root, now=lambda: NOW, board_loader=lambda: brd)
            self.assertTrue(first["ok"], first)
            pending_before = sorted(p.name for p in (root / "pending").glob("*.json"))
            again = wc.submit_command(body, commands_dir=root, now=lambda: NOW + 400, board_loader=lambda: brd)
            self.assertEqual((again["ok"], again["reason"]), (False, "until_past"))
            self.assertEqual(sorted(p.name for p in (root / "pending").glob("*.json")), pending_before)
            self.assertEqual(len(pending_before), 1)
            fresh = wc.submit_command(dict(body, idempotency_key="f5-new"), commands_dir=root,
                                      now=lambda: NOW + 400, board_loader=lambda: brd)
            self.assertEqual(fresh["reason"], "until_past")
            self.assertEqual(sorted(p.name for p in (root / "pending").glob("*.json")), pending_before)


if __name__ == "__main__":
    unittest.main()
