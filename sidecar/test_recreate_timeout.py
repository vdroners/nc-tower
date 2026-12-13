"""Test that Tower PHP recreate timeout is at least the sidecar's worst case + 30s margin."""

from __future__ import annotations

from pathlib import Path
import re
import unittest


class RecreateTimeoutTest(unittest.TestCase):
    def test_tower_recreate_timeout_exceeds_sidecar_budget(self):
        root = Path(__file__).resolve().parent.parent
        php_path = root / "lib" / "Controller" / "TowerController.php"
        self.assertTrue(php_path.exists(), f"TowerController.php missing at {php_path}")

        php_content = php_path.read_text(encoding="utf-8")

        # Sidecar worst case without pull (Compose path):
        # compose up (240s, line 1668) + settle (3s, line 1465) + rollback [rm -f (30s, line 1526) + rename (30s, line 1530) + start (75s, line 1535)] = 378s
        # (Reconstructed path: stop 75s + rename 30s + run 120s + settle 3s + rollback 135s = 363s)
        worst_case = 240 + 3 + 30 + 30 + 75  # 378s
        required_timeout = worst_case + 30  # 408s

        # Find the recreate call timeout in TowerController.php
        match = re.search(
            r"requestJson\(\s*'POST'\s*,\s*'/containers/'\s*\.\s*rawurlencode\(\$name\)\s*\.\s*'/recreate'\s*,\s*\$payload\s*,\s*([A-Za-z0-9_:]+)\s*\)",
            php_content,
        )
        self.assertIsNotNone(match, "Could not find requestJson call for recreate in TowerController.php")

        timeout_arg = match.group(1).strip()
        if timeout_arg.isdigit():
            timeout_val = int(timeout_arg)
        elif "::" in timeout_arg:
            const_name = timeout_arg.split("::")[1]
            const_match = re.search(fr"const\s+{const_name}\s*=\s*(\d+)\s*;", php_content)
            self.assertIsNotNone(const_match, f"Could not find constant {const_name} in TowerController.php")
            timeout_val = int(const_match.group(1))
        else:
            self.fail(f"Unexpected timeout argument format: {timeout_arg}")

        self.assertGreaterEqual(
            timeout_val,
            required_timeout,
            f"PHP recreate timeout ({timeout_val}s) must be >= worst case ({worst_case}s) + 30s margin ({required_timeout}s)",
        )


if __name__ == "__main__":
    unittest.main()
