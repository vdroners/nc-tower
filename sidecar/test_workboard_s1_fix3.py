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
