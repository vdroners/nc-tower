#!/usr/bin/env python3
"""Unit tests for NC Tower sidecar parity helpers (no Docker required)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sidecar"))

import app as sidecar_app  # noqa: E402
from chassis_fan import PROFILE_CURVES, validate_curve  # noqa: E402
from parity import (  # noqa: E402
    apply_recreate_overrides,
    backup_path_contained,
    dedupe_active_alerts,
    parse_container_status,
    parse_wg_dump,
    redact_wg_key,
    validate_container_name,
)


class CurveTests(unittest.TestCase):
    def test_valid_curve(self):
        points, err = validate_curve([[30, 10], [40, 20], [50, 30], [60, 40], [70, 50]])
        self.assertIsNone(err)
        self.assertEqual(len(points), 5)

    def test_non_monotonic(self):
        _, err = validate_curve([[30, 10], [25, 20], [50, 30], [60, 40], [70, 50]])
        self.assertEqual(err, "temps_must_be_monotonic")

    def test_wrong_count(self):
        _, err = validate_curve([[30, 10]])
        self.assertEqual(err, "curve_requires_5_points")

    def test_profiles_exist(self):
        self.assertIn("silent", PROFILE_CURVES)
        self.assertIn("balanced", PROFILE_CURVES)
        self.assertIn("performance", PROFILE_CURVES)


class RenameTests(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(validate_container_name("gcs_sitl"))
        self.assertTrue(validate_container_name("a.b-c_1"))

    def test_invalid(self):
        self.assertFalse(validate_container_name(""))
        self.assertFalse(validate_container_name("../etc"))
        self.assertFalse(validate_container_name("has space"))


class OverrideTests(unittest.TestCase):
    def test_env_merge(self):
        args = ["docker", "run", "-d", "--name", "x", "-e", "FOO=1", "-e", "KEEP=yes", "img"]
        out, err = apply_recreate_overrides(args, {"env_set": ["BAR=2"], "env_unset": ["FOO"]})
        self.assertIsNone(err)
        assert out is not None
        env_pairs = [out[i + 1] for i, t in enumerate(out) if t == "-e"]
        self.assertIn("BAR=2", env_pairs)
        self.assertIn("KEEP=yes", env_pairs)
        self.assertTrue(all(not p.startswith("FOO=") for p in env_pairs))

    def test_memory(self):
        args = ["docker", "run", "-d", "--name", "x", "img"]
        out, err = apply_recreate_overrides(args, {"memory": "512m"})
        self.assertIsNone(err)
        assert out is not None
        self.assertIn("--memory", out)
        self.assertIn("512m", out)


class BackupPathTests(unittest.TestCase):
    def test_containment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.tar").write_text("x", encoding="utf-8")
            self.assertIsNotNone(backup_path_contained(root, "ok.tar"))
            self.assertIsNone(backup_path_contained(root, "../ok.tar"))
            self.assertIsNone(backup_path_contained(root, "missing.tar"))


class WgTests(unittest.TestCase):
    def test_redact(self):
        self.assertTrue(redact_wg_key("abcdefghijklmnopqrstuvwxyz012345").endswith("yz012345"))
        self.assertEqual(redact_wg_key("short"), "********")

    def test_parse_dump(self):
        text = "wg0\tpubkeyiface\t\toff\t\t0\t0\nABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcd\t(none)\t1.2.3.4:51820\t10.0.0.2/32\t1710000000\t100\t200\t\n"
        peers = parse_wg_dump(text)
        self.assertTrue(any(p.get("endpoint") for p in peers))


class ContainerStatusParseTests(unittest.TestCase):
    def test_healthy(self):
        health, uptime = parse_container_status("Up 2 hours (healthy)")
        self.assertEqual(health, "healthy")
        self.assertEqual(uptime, "Up 2 hours")

    def test_unhealthy(self):
        health, uptime = parse_container_status("Up 5 minutes (unhealthy)")
        self.assertEqual(health, "unhealthy")
        self.assertTrue(uptime.startswith("Up"))

    def test_exited(self):
        health, uptime = parse_container_status("Exited (0) 3 days ago")
        self.assertIsNone(health)
        self.assertIn("Exited", uptime or "")

    def test_empty(self):
        self.assertEqual(parse_container_status(""), (None, None))


class InboxActiveTests(unittest.TestCase):
    def test_dedupe_and_window(self):
        now = 1_700_000_000.0
        rows = [
            {"monitor": "base-station-freshness", "status": "warn", "mtime": now - 3600, "name": "a.json"},
            {"monitor": "base-station-freshness", "status": "warn", "mtime": now - 7200, "name": "b.json"},
            {"monitor": "container-watchdog", "status": "warn", "mtime": now - 30 * 3600, "name": "old.json"},
            {"monitor": "x", "status": "ok", "mtime": now - 100, "name": "ok.json"},
        ]
        active = dedupe_active_alerts(
            rows, statuses={"warn", "warning"}, max_age_s=24 * 3600, now=now
        )
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["monitor"], "base-station-freshness")
        self.assertEqual(active[0]["count"], 2)
        self.assertEqual(active[0]["name"], "a.json")


class DiskMountTests(unittest.TestCase):
    """Configured disk paths are labeled with the host mount, not the parent fs."""

    def test_fake_unmounted_media_does_not_inherit_parent_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            six = Path(tmp) / "media" / "6TB"
            six.mkdir(parents=True)
            parent = os.statvfs(six)
            parent_total = parent.f_frsize * parent.f_blocks
            parent_free = parent.f_frsize * parent.f_bavail
            parent_used = parent_total - parent_free
            parent_pct = round(parent_used * 100 / parent_total, 1) if parent_total else 0.0
            row = sidecar_app._statvfs(str(six))
        self.assertFalse(row["mounted"])
        self.assertTrue(row["missing_drive"])
        self.assertIsNone(row["used_pct"])
        self.assertNotIn("total_b", row)
        self.assertNotIn("used_b", row)
        self.assertNotIn("free_b", row)
        self.assertNotEqual(row.get("used_pct"), parent_pct)
        self.assertNotEqual(row.get("used_b"), parent_used)
        self.assertNotEqual(row.get("total_b"), parent_total)
        self.assertTrue(row["real_mount"])
        self.assertNotEqual(os.path.normpath(row["real_mount"]), os.path.normpath(str(six)))
        self.assertTrue(os.path.ismount(row["real_mount"]))
        self.assertTrue(str(row["path"]).endswith("/media/6TB"))

    def test_real_mount_keeps_usage(self):
        # Fixed statvfs values to prevent flakiness from live disk drift between reads.
        fixed_f_frsize = 4096
        fixed_f_blocks = 1000000
        fixed_f_bavail = 500000
        fixed_total = fixed_f_frsize * fixed_f_blocks
        fixed_free = fixed_f_frsize * fixed_f_bavail
        fixed_used = fixed_total - fixed_free
        fixed_st = SimpleNamespace(f_frsize=fixed_f_frsize, f_blocks=fixed_f_blocks, f_bavail=fixed_f_bavail)

        with mock.patch.object(os, "statvfs", return_value=fixed_st):
            st = os.statvfs("/")
            total = st.f_frsize * st.f_blocks
            free = st.f_frsize * st.f_bavail
            row = sidecar_app._statvfs("/")
            self.assertTrue(row["mounted"])
            self.assertEqual(row["path"], "/")
            self.assertEqual(row["real_mount"], "/")
            self.assertNotIn("missing_drive", row)
            self.assertNotIn("error", row)
            # In the test environment (non-container), host /proc/1/root is same device as /.
            # The monkeypatch ensures both statvfs reads see identical values.
            self.assertEqual(row["total_b"], total)
            self.assertEqual(row["free_b"], free)
            self.assertEqual(row["used_b"], total - free)
            self.assertIsInstance(row["used_pct"], float)

    def test_known_real_mount_matches_statvfs(self):
        if not os.path.ismount("/media/4TB"):
            self.skipTest("/media/4TB is not a mount on this host")
        st = os.statvfs("/media/4TB")
        row = sidecar_app._statvfs("/media/4TB")
        self.assertTrue(row["mounted"])
        self.assertEqual(row["real_mount"], "/media/4TB")
        self.assertEqual(row["total_b"], st.f_frsize * st.f_blocks)
        self.assertEqual(row["free_b"], st.f_frsize * st.f_bavail)
        self.assertEqual(row["used_b"], row["total_b"] - row["free_b"])
        self.assertIsNotNone(row["used_pct"])

    def test_missing_path_is_unmounted_error(self):
        row = sidecar_app._statvfs("/media/no-such-drive-wb-disk-mounts")
        self.assertFalse(row["mounted"])
        self.assertIn("error", row)
        self.assertNotIn("used_pct", row)
        self.assertNotIn("total_b", row)

    def test_host_root_reported_once_beside_unmounted_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            six = Path(tmp) / "media" / "6TB"
            six.mkdir(parents=True)
            rows = sidecar_app._disk_rows([str(six), "/"])
        roots = [row for row in rows if row.get("path") == "/"]
        self.assertEqual(len(roots), 1)
        self.assertTrue(roots[0]["mounted"])
        self.assertEqual(roots[0]["real_mount"], "/")
        self.assertIsNotNone(roots[0]["used_pct"])
        six_rows = [row for row in rows if str(row.get("path")).endswith("/media/6TB")]
        self.assertEqual(len(six_rows), 1)
        self.assertFalse(six_rows[0]["mounted"])
        self.assertTrue(six_rows[0]["missing_drive"])
        self.assertIsNone(six_rows[0]["used_pct"])
        self.assertNotEqual(six_rows[0].get("total_b"), roots[0]["total_b"])

    def test_host_root_added_when_config_omits_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            six = Path(tmp) / "media" / "6TB"
            six.mkdir(parents=True)
            rows = sidecar_app._disk_rows([str(six)])
        roots = [row for row in rows if row.get("path") == "/"]
        self.assertEqual(len(roots), 1)
        self.assertTrue(roots[0]["mounted"])
        self.assertIsNotNone(roots[0]["used_pct"])

    def test_container_bind_does_not_label_parent_as_6tb(self):
        """Host findmnt wins when the container mount table calls /media/6TB a mount."""
        parent = os.statvfs("/")
        parent_total = parent.f_frsize * parent.f_blocks

        def fake_run(argv, timeout=30, **kwargs):
            self.assertIn("/usr/bin/findmnt", argv)
            self.assertEqual(argv[0], "/usr/bin/nsenter")
            target = argv[argv.index("-T") + 1]
            if target == "/media/6TB":
                return {"exit": 0, "stdout": "/\n", "stderr": ""}
            if target == "/":
                return {"exit": 0, "stdout": "/\n", "stderr": ""}
            return {"exit": 0, "stdout": target + "\n", "stderr": ""}

        with (
            mock.patch.object(sidecar_app, "_in_container", return_value=True),
            mock.patch.object(sidecar_app, "_nsenter_bin", return_value="/usr/bin/nsenter"),
            mock.patch.object(sidecar_app, "_run", fake_run),
            mock.patch.object(sidecar_app, "_read_host_mountpoints", return_value=["/", "/media/6TB"]),
            mock.patch.object(sidecar_app.os.path, "ismount", return_value=True),
            mock.patch.object(sidecar_app.os, "statvfs", return_value=parent),
            mock.patch.object(sidecar_app, "_path_on_host", return_value=True),
            mock.patch.object(sidecar_app, "_host_root_vfs", return_value=parent),
        ):
            row = sidecar_app._statvfs("/media/6TB")
        self.assertEqual(row["path"], "/media/6TB")
        self.assertFalse(row["mounted"])
        self.assertEqual(row["real_mount"], "/")
        self.assertTrue(row["missing_drive"])
        self.assertIsNone(row["used_pct"])
        self.assertNotIn("total_b", row)
        self.assertNotEqual(row.get("total_b"), parent_total)

    def test_container_slash_reports_host_root_not_overlay(self):
        overlay = SimpleNamespace(f_frsize=4096, f_blocks=100, f_bavail=40)
        host = SimpleNamespace(f_frsize=4096, f_blocks=9000, f_bavail=1000)
        with (
            mock.patch.object(sidecar_app, "_host_root_vfs", return_value=host),
            mock.patch.object(sidecar_app.os, "statvfs", return_value=overlay),
            mock.patch.object(sidecar_app, "_path_on_host", return_value=True),
        ):
            row = sidecar_app._statvfs("/", mountpoints=["/"])
        self.assertTrue(row["mounted"])
        self.assertEqual(row["path"], "/")
        self.assertEqual(row["real_mount"], "/")
        self.assertEqual(row["total_b"], 4096 * 9000)
        self.assertNotEqual(row["total_b"], 4096 * 100)
        self.assertEqual(row["used_pct"], round((9000 - 1000) * 100 / 9000, 1))


if __name__ == "__main__":
    unittest.main()
