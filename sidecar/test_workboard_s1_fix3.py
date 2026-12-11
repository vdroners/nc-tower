"""WP-S1 round 3 sidecar regressions. All writes go to temporary fixtures."""

import errno
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import workboard_command as wc


class AuditAppendTest(unittest.TestCase):
    def test_t1_failed_append_does_not_corrupt_the_next_line(self):
        write = os.write
        first = {"outcome": "queued"}
        following = {"outcome": "refused"}

        def fail_after_five(fd, data):
            if bytes(data).startswith(b"{"):
                return write(fd, data[:5])
            raise OSError(errno.EIO, "injected")

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            self.assertTrue(wc.append_audit(path, first))
            with patch("os.write", fail_after_five):
                self.assertFalse(wc.append_audit(path, first))
            self.assertTrue(wc.append_audit(path, following))
            self.assertEqual([json.loads(line) for line in path.read_bytes().splitlines()], [first, following])


class StoredJsonTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.commands = Path(tmp.name) / "commands"
        (self.commands / "processing").mkdir(parents=True)
        self.now = 1700000000.0
        self.deep = "[" * 30000 + "0" + "]" * 30000

    def tearDown(self):
        self.assertEqual(list((self.commands / "processing").iterdir()), [])

    def plant_deep_done(self):
        uid = "00000000-0000-4000-8000-000000000001"
        done = self.commands / "done"
        done.mkdir()
        (done / f"{uid}.json").write_text(
            '{"ok":true,"result":' + self.deep + '}', encoding="utf-8"
        )
        return uid

    def test_t3_replay_lookup_skips_a_deeply_nested_done_file(self):
        self.plant_deep_done()
        uid = "00000000-0000-4000-8000-000000000002"
        wc._atomic_write(self.commands / "done" / f"{uid}.json", {
            "ok": True, "idempotency_key": "replay", "requested_at": wc._iso(self.now),
        })
        result = wc.submit_command(
            {"verb": "pushdeploy_pause", "args": {}, "user": "sarge",
             "idempotency_key": "replay", "confirm_text": ""},
            commands_dir=self.commands, now=lambda: self.now,
        )
        self.assertEqual((result["ok"], result["idempotent"], result["uuid"]), (True, True, uid))
        self.assertEqual(list((self.commands / "pending").glob("*.json")), [])

    def test_t3_command_status_refuses_a_deeply_nested_done_file(self):
        uid = self.plant_deep_done()
        result = wc.command_status(uid, commands_dir=self.commands)
        self.assertEqual((result["ok"], result["state"], result["reason"]),
                         (False, "refused", "invalid_result"))

    def test_t3_read_audit_skips_a_deeply_nested_mirror_line(self):
        path = wc.audit_mirror_path(self.commands)
        path.write_text('{"source":"sidecar","args":' + self.deep + '}\n', encoding="utf-8")
        good = {"source": "sidecar", "verb": "pushdeploy_pause"}
        self.assertTrue(wc.append_audit(path, good))
        result = wc.read_audit(commands_dir=self.commands)
        self.assertEqual(result["entries"], [good])
