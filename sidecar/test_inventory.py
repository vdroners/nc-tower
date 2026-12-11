#!/usr/bin/env python3
"""Unit tests for NC Tower inventory parsers (no host privileges required)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sidecar"))

from inventory import (  # noqa: E402
    collect_posture,
    collect_storage,
    decode_taint,
    parse_dmidecode_memory,
    parse_ethtool,
    parse_ethtool_i,
    parse_mdstat,
    parse_ss_tlnp,
    smart_history_summarize,
    tag_kernel_line,
)


DMIDECODE_MEM = """
# dmidecode 3.5
Memory Device
	Size: No Module Installed
	Locator: DIMM_A1

Memory Device
	Size: 32 GB
	Locator: DIMM_A2
	Type: DDR4
	Speed: 3200 MT/s
	Manufacturer: Samsung
	Part Number: M393A4K40DB3-CWE
	Configured Memory Speed: 3200 MT/s
	Error Correction Type: Multi-bit ECC
"""

MDSTAT = """Personalities : [raid1] [raid6] [raid5]
md0 : active raid1 sdb1[0] sdc1[1]
      976630464 blocks super 1.2 [2/2] [UU]

md1 : active raid5 sdd1[0] sde1[1] sdf1[2]
      1000000 blocks super 1.2 level 5, 512k chunk, algorithm 2 [3/2] [U_U]
unused devices: <none>
"""

SS_TLNP = """State  Recv-Q Send-Q Local Address:Port  Peer Address:Port Process
LISTEN 0      128          0.0.0.0:22         0.0.0.0:*    users:(("sshd",pid=1,fd=3))
LISTEN 0      511        127.0.0.1:8080       0.0.0.0:*    users:(("apache2",pid=2,fd=4))
"""

ETHTOOL = """Settings for enp1s0:
	Speed: 1000Mb/s
	Duplex: Full
	Port: Twisted Pair
	Link detected: yes
"""

ETHTOOL_I = """driver: igb
version: 5.15.0
firmware-version: 1.63, 0x800009fa
bus-info: 0000:01:00.0
"""

# veth interfaces report empty firmware-version / bus-info. `\\s*` used to let
# the capture cross the newline and grab the next line's key.
ETHTOOL_I_VETH = """driver: veth
version: 1.0
firmware-version:
expansion-rom-version:
bus-info:
supports-statistics: yes
"""


class TaintTests(unittest.TestCase):
    def test_mce_bit(self):
        # bit 4 = MCE
        out = decode_taint(1 << 4)
        self.assertTrue(out["hardware_tainted"])
        self.assertIn("mce", out["flags"])

    def test_clean(self):
        out = decode_taint(0)
        self.assertFalse(out["hardware_tainted"])
        self.assertEqual(out["flags"], [])


class DmidecodeTests(unittest.TestCase):
    def test_skips_empty_slots(self):
        dimms = parse_dmidecode_memory(DMIDECODE_MEM)
        self.assertEqual(len(dimms), 1)
        self.assertEqual(dimms[0]["locator"], "DIMM_A2")
        self.assertEqual(dimms[0]["size"], "32 GB")
        self.assertEqual(dimms[0]["part_number"], "M393A4K40DB3-CWE")


class MdstatTests(unittest.TestCase):
    def test_degraded(self):
        raid = parse_mdstat(MDSTAT)
        self.assertTrue(raid["degraded"])
        self.assertEqual(len(raid["arrays"]), 2)
        self.assertEqual(
            [(array["name"], array["degraded"]) for array in raid["arrays"]],
            [("md0", False), ("md1", True)],
        )

    def test_healthy_with_spare_and_underscore_in_member_name(self):
        raid = parse_mdstat("""Personalities : [raid1]
md0 : active raid1 sda1[0] sdb1[1] disk_spare[2](S)
      976630464 blocks super 1.2 [2/2] [UU]
unused devices: <none>
""")
        self.assertFalse(raid["degraded"])
        self.assertFalse(raid["arrays"][0]["degraded"])
        self.assertEqual(raid["arrays"][0]["members"][-1], {"name": "disk_spare", "flag": "S"})

    def test_failed_member_marks_its_array_degraded_even_with_full_bitmap(self):
        raid = parse_mdstat("""Personalities : [raid1]
md0 : active raid1 sda1[0] sdb1[1] sdc1[2](F)
      976630464 blocks super 1.2 [2/2] [UU]
unused devices: <none>
""")
        self.assertTrue(raid["degraded"])
        self.assertTrue(raid["arrays"][0]["degraded"])

    def test_no_arrays_is_a_successful_read(self):
        raid = parse_mdstat("Personalities : [raid1]\nunused devices: <none>\n")
        self.assertTrue(raid["raw_present"])
        self.assertFalse(raid["degraded"])
        self.assertEqual(raid["arrays"], [])

    def test_empty_read_is_unknown(self):
        raid = parse_mdstat(" \n")
        self.assertFalse(raid["raw_present"])
        self.assertIsNone(raid["degraded"])
        self.assertEqual(raid["arrays"], [])

    def test_storage_collection_preserves_disk_topology_when_mdstat_cannot_be_read(self):
        def run(argv, timeout):
            self.assertEqual(argv[0], "lsblk")
            return {"exit": 0, "stdout": '{"blockdevices": [{"name": "sda", "type": "disk"}]}'}

        for error in (FileNotFoundError(), PermissionError(), OSError()):
            with self.subTest(error=type(error).__name__):
                with patch.object(Path, "read_text", side_effect=error) as read:
                    storage = collect_storage(run=run, nsenter_bin=lambda: None)
                self.assertEqual(read.call_count, 1)
                self.assertTrue(storage["ok"])
                self.assertFalse(storage["raid"]["raw_present"])
                self.assertIsNone(storage["raid"]["degraded"])
                self.assertEqual(storage["lsblk"]["blockdevices"][0]["name"], "sda")


class SsTests(unittest.TestCase):
    def test_listeners(self):
        rows = parse_ss_tlnp(SS_TLNP)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["local"], "0.0.0.0:22")
        self.assertEqual(rows[0]["process"], "sshd")


class EthtoolTests(unittest.TestCase):
    def test_link(self):
        out = parse_ethtool(ETHTOOL)
        self.assertEqual(out["speed"], "1000Mb/s")
        self.assertEqual(out["duplex"], "Full")
        self.assertEqual(out["link_detected"], "yes")

    def test_driver(self):
        out = parse_ethtool_i(ETHTOOL_I)
        self.assertEqual(out["driver"], "igb")
        self.assertIn("1.63", out["firmware"])
        self.assertEqual(out["bus_info"], "0000:01:00.0")

    def test_empty_fields_do_not_capture_next_line(self):
        out = parse_ethtool_i(ETHTOOL_I_VETH)
        self.assertEqual(out["driver"], "veth")
        self.assertEqual(out["version"], "1.0")
        # firmware-version and bus-info are empty -> omitted, not the next key
        self.assertNotIn("firmware", out)
        self.assertNotIn("bus_info", out)


class KernelTagTests(unittest.TestCase):
    def test_tags(self):
        self.assertIn("mce", tag_kernel_line("mce: Hardware Error"))
        self.assertIn("oom", tag_kernel_line("Out of memory: Killed process 123"))
        self.assertIn("disk_reset", tag_kernel_line("nvme0n1: reset controller"))


class SmartHistoryTests(unittest.TestCase):
    def test_summarize(self):
        samples = [
            {
                "ts": 1,
                "disks": [{"serial": "ABC", "device": "/dev/sda", "temp_c": 30, "reallocated": 0}],
            },
            {
                "ts": 2,
                "disks": [{"serial": "ABC", "device": "/dev/sda", "temp_c": 42, "reallocated": 1}],
            },
        ]
        rows = smart_history_summarize(samples)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["temp_min"], 30)
        self.assertEqual(rows[0]["temp_max"], 42)
        self.assertEqual(rows[0]["temp_now"], 42)
        self.assertEqual(rows[0]["reallocated"], 1)


class PostureTests(unittest.TestCase):
    """`who`'s trailing field is multi-word ("(login screen)"). Guards both the
    join and — implicitly — that the local isn't named `host`, which would
    shadow the command-runner and break every later posture call."""

    def _run_stub(self, who_out):
        def run(argv, timeout=15, **kw):
            joined = " ".join(argv)
            if joined.endswith("who") or joined == "who":
                return {"exit": 0, "stdout": who_out, "stderr": ""}
            # last / any other command: succeed with no output
            return {"exit": 0, "stdout": "", "stderr": ""}
        return run

    def test_multiword_from_field(self):
        who = "vdroners seat0        2026-08-01 10:42 (login screen)\n"
        out = collect_posture(run=self._run_stub(who), nsenter_bin=lambda: None, service_targets=[])
        self.assertTrue(out.get("ok", True) is not False, out.get("reason"))
        self.assertEqual(out["users"][0]["host"], "(login screen)")
        self.assertEqual(out["users"][0]["user"], "vdroners")


if __name__ == "__main__":
    unittest.main()
