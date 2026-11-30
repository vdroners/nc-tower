"""Armed-check tests. Fake scripts live in a temp directory. The real probe is never run."""

import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import armed
import runner


class ArmedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_script(self, name: str, body: str, mode: int = 0o700) -> Path:
        path = self.root / name
        path.write_text(body, encoding="utf-8")
        path.chmod(mode)
        return path

    def cfg(self, script: Path | str, timeout: float = 5):
        return SimpleNamespace(armed_script=str(script), armed_timeout=timeout)

    def test_default_script_matches_the_runner(self):
        self.assertEqual(armed.DEFAULT_ARMED_SCRIPT, runner.DEFAULT_ARMED_SCRIPT)
        self.assertEqual(
            armed.DEFAULT_ARMED_SCRIPT,
            "/media/4TB/nc-gcs/scripts/assert-safe-to-rebuild.sh",
        )
        text = Path(armed.__file__).read_text(encoding="utf-8")
        self.assertNotIn("shell=True", text)
        self.assertIn("shell=False", text)

    def test_exit_zero_is_safe(self):
        script = self.write_script(
            "ok.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
        )
        self.assertEqual(armed.is_safe(self.cfg(script)), (True, "ok"))

    def test_exit_one_is_not_safe_and_hides_output(self):
        script = self.write_script(
            "bad.py",
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "sys.stdout.write('sk-FAKEtoken99 vehicle armed\\n')\n"
            "sys.stderr.write('detail sk-FAKEtoken99\\n')\n"
            "sys.exit(1)\n",
        )
        ok, reason = armed.is_safe(self.cfg(script))
        self.assertFalse(ok)
        self.assertEqual(reason, "not_safe")
        self.assertNotIn("sk-FAKE", reason)
        self.assertNotIn("vehicle", reason)

    def test_timeout_is_not_safe(self):
        script = self.write_script(
            "slow.py",
            "#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n",
        )
        started = time.monotonic()
        ok, reason = armed.is_safe(self.cfg(script, timeout=1))
        elapsed = time.monotonic() - started
        self.assertEqual((ok, reason), (False, "timeout"))
        self.assertLess(elapsed, 8)

    def test_missing_script_is_not_safe(self):
        missing = self.root / "missing.sh"
        self.assertEqual(armed.is_safe(self.cfg(missing)), (False, "missing"))

    def test_not_executable_is_not_safe(self):
        script = self.write_script(
            "locked.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
            mode=0o600,
        )
        mode = os.stat(script).st_mode
        self.assertFalse(mode & stat.S_IXUSR)
        self.assertEqual(armed.is_safe(self.cfg(script)), (False, "not_executable"))

    def test_exception_is_unknown_and_hides_the_message(self):
        script = self.write_script(
            "ok.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
        )

        def boom(*_args, **_kwargs):
            raise RuntimeError("sk-FAKEtoken99")

        original = subprocess.run
        subprocess.run = boom
        try:
            ok, reason = armed.is_safe(self.cfg(script))
        finally:
            subprocess.run = original
        self.assertEqual((ok, reason), (False, "unknown"))
        self.assertNotIn("sk-FAKE", reason)

    def test_bad_timeout_is_unknown(self):
        script = self.write_script(
            "ok.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
        )
        cfg = SimpleNamespace(armed_script=str(script), armed_timeout="nope")
        self.assertEqual(armed.is_safe(cfg), (False, "unknown"))

    def test_runner_uses_the_module_when_no_check_is_injected(self):
        script = self.write_script(
            "ok.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
        )
        cfg = SimpleNamespace(armed_check=None, armed_script=str(script), armed_timeout=5)
        self.assertEqual(runner._run_armed(cfg), (True, "ok"))
        script_bad = self.write_script(
            "bad.py",
            "#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n",
        )
        cfg.armed_script = str(script_bad)
        self.assertEqual(runner._run_armed(cfg), (False, "not_safe"))


if __name__ == "__main__":
    unittest.main()
