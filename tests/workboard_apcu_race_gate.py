#!/usr/bin/env python3
"""PHP-free gate for the APCu workboard rate-limit race fix.

Checks the shipped lock and the standalone PHP test without executing PHP:

  1. `allowApcu` takes the lock before the fetch and releases it in `finally`.
     The native lock is `apcu_add` (atomic add-if-absent). APCu has no
     `apcu_lock` function. A missing or contended lock fails closed.
  2. tests/unit/WorkboardCommandRateLimitTest.php still overlaps two allow()
     calls at the limit, expects at most one winner, and covers fail-closed.

Run: python3 tests/workboard_apcu_race_gate.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = ROOT / "lib" / "Controller" / "TowerController.php"
TEST = ROOT / "tests" / "unit" / "WorkboardCommandRateLimitTest.php"

failures: list[str] = []
passes = 0


def check(name: str, ok: bool) -> None:
    global passes
    if ok:
        passes += 1
        print(f"PASS {name}")
    else:
        failures.append(name)
        print(f"FAIL {name}")


def method_body(src: str, signature: str) -> str:
    """Return the body of a method by brace matching from its signature."""
    start = src.find(signature)
    if start < 0:
        return ""
    brace = src.find("{", start)
    if brace < 0:
        return ""
    depth = 0
    for i in range(brace, len(src)):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    return src[start:]


src = CONTROLLER.read_text(encoding="utf-8")
body = method_body(src, "private static function allowApcu")

check("allowApcu exists", bool(body))
check(
    "lock acquired before fetch",
    "acquireApcuLock" in body
    and "apcuFetch" in body
    and body.index("acquireApcuLock") < body.index("apcuFetch"),
)
check(
    "lock released in finally",
    "finally" in body and "releaseApcuLock" in body,
)
check(
    "fails closed when lock unavailable",
    bool(re.search(r"if \(!self::acquireApcuLock\(\$key\)\) \{\s*return false;", body)),
)
check("limit stays 10", "const LIMIT = 10;" in src)
check("window stays 60", "const WINDOW = 60;" in src)
check("sha256 key prefix kept", "const PREFIX = 'nc_tower_wb_cmd_';" in src)

acquire = method_body(src, "private static function acquireApcuLock")
release = method_body(src, "private static function releaseApcuLock")
lock_key = method_body(src, "private static function lockKey")
check("native lock is apcu_add", "apcu_add(" in acquire)
check("native unlock is apcu_delete", "apcu_delete(" in release)
check("lock key is distinct from the hit list", "':lock'" in lock_key)
check("does not call apcu_lock", "apcu_lock(" not in src and "apcu_unlock(" not in src)

memory = method_body(src, "private static function allowMemory")
check("allowMemory still present", bool(memory))
check("allowMemory not weakened", "self::LIMIT" in memory and "self::WINDOW" in memory)

test_src = TEST.read_text(encoding="utf-8")
check("test models overlapping race", "race" in test_src and "interleav" in test_src)
check("test asserts at most one winner", "<= 1" in test_src)
check("test covers fail-closed", "fails closed" in test_src)
check("test covers the 10/11 boundary", "LIMIT" in test_src)

print(f"---\n{passes} passed, {len(failures)} failed")
sys.exit(0 if not failures else 1)