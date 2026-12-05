"""WP-S2 fix r1 (gate F6): the active install row for cursorjob is the verified live baseline.

install.sh refuses unless every active SOURCES.md row matches the planted file, so the
row must carry the hash in the "WP-S2 re-sync" table. The dry run below plants files in
a temp install home only; the real home is never the target. Only the cursorjob row is
in scope here; the other six rows are planted from the git blob that carries their
SOURCES hash (they drift on main for unrelated reasons, see the fix-r1 progress file).
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCHER = HERE.parent / "launcher"
REPO = HERE.parents[2]
SOURCES = LAUNCHER / "SOURCES.md"
LIVE_CURSORJOB = "8dacd2ff34a762314ce9e366bd1216e1ba105eb52a501eec36569c83347bb0f5"

ACTIVE_RE = re.compile(r"^\| `tools/workboard/launcher/([^`]+)` \| `([^`]+)` \| `([0-9a-f]{64})` \|$")
RESYNC_RE = re.compile(r"^\| ([A-Za-z0-9._-]+) \| `([^`]+)` \| `([0-9a-f]{64})` \|$")


def _tables():
    text = SOURCES.read_text(encoding="utf-8")
    active, resync = {}, {}
    for line in text.splitlines():
        m = ACTIVE_RE.match(line)
        if m:
            active[m.group(1)] = (m.group(2), m.group(3))
        m = RESYNC_RE.match(line)
        if m:
            resync[m.group(1)] = (m.group(2), m.group(3))
    return active, resync


def _blob_with_hash(rel: str, want: str) -> bytes | None:
    """The first committed version of launcher/<rel> whose sha256 is `want`."""
    path = f"tools/workboard/launcher/{rel}"
    revs = subprocess.run(["git", "-C", str(REPO), "log", "--format=%H", "--", path],
                          capture_output=True, text=True, check=True).stdout.split()
    for rev in ["HEAD", *revs]:
        r = subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{path}"], capture_output=True)
        if r.returncode == 0 and hashlib.sha256(r.stdout).hexdigest() == want:
            return r.stdout
    return None


class SourcesRowTest(unittest.TestCase):
    def test_active_cursorjob_row_is_the_resync_row(self):
        active, resync = _tables()
        self.assertEqual(active["cursorjob"], resync["cursorjob"])
        self.assertEqual(active["cursorjob"], ("~/.local/bin/cursorjob", LIVE_CURSORJOB))

    def test_resync_rows_are_not_install_rows(self):
        active, resync = _tables()
        for name in ("ccprofile.py", "ccguard.py", "codexjob"):
            self.assertNotIn(name, active)
            self.assertIn(name, resync)

    def test_install_dry_run_lists_cursorjob_and_the_reader(self):
        active, _resync = _tables()
        root = tempfile.mkdtemp(prefix="wp-s2r1-install-")  # left in place (trap 33)
        home = os.path.join(root, "home")
        for sub in (".local/bin", "claw/bin", "claude-jobs/reviews", "claw-jobs"):
            os.makedirs(os.path.join(home, sub))
        missing = []
        for rel, (live, want) in active.items():
            data = _blob_with_hash(rel, want)
            if data is None:
                missing.append(rel)
                continue
            dest = os.path.join(home, live[2:]) if live.startswith("~/") else None
            self.assertIsNotNone(dest, live)
            with open(dest, "wb") as fh:
                fh.write(data)
            os.chmod(dest, 0o755)
        # Every active row (cursorjob at its verified live hash) is plantable from history.
        self.assertEqual(missing, [])
        ps = os.path.join(root, "ps-idle")
        with open(ps, "w") as fh:
            fh.write("#!/bin/bash\necho '1 idle'\n")
        os.chmod(ps, 0o755)
        env = dict(os.environ, INSTALL_HOME=home, INSTALL_REPO=str(REPO), INSTALL_PS=ps)
        before = sorted(str(p) for p in Path(home).rglob("*"))
        r = subprocess.run(["bash", str(LAUNCHER / "install.sh"), "--dry-run"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("would install tools/workboard/launcher/cursorjob -> ~/.local/bin/cursorjob", r.stdout)
        self.assertIn(f"would install tools/workboard/launcher/overage_approval.py -> {home}/.local/bin/overage_approval.py",
                      r.stdout)
        self.assertIn("dry-run: no files changed", r.stdout)
        self.assertEqual(sorted(str(p) for p in Path(home).rglob("*")), before)


if __name__ == "__main__":
    unittest.main()
