#!/usr/bin/env python3
"""Synthetic end-to-end tests for the Work Board collector assembler."""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT))
import collect


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.ops = self.root / "ops"
        self.jobs = self.home / "claude-jobs"
        self.jobs.mkdir(parents=True)
        self.ops.mkdir()
        self.old_env = os.environ.copy()
        os.environ.update({"HOME": str(self.home), "WORKBOARD_OPS_ROOT": str(self.ops)})
        self.now = datetime(2026, 11, 30, 14, 55).astimezone().timestamp()
        # Host /proc and live pids must not leak into a temp HOME/ops run.
        self.pids = mock.patch.object(collect.locks, "pid_alive", return_value=False)
        self.claw = mock.patch.object(collect.locks, "running_claw_jobs", return_value=[])
        self.pids.start()
        self.claw.start()

    def tearDown(self):
        self.claw.stop()
        self.pids.stop()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def config(self):
        return collect.Config.from_env()

    def fixture(self, status="failed", log_text="RATE-LIMITED attempt 2 waited 4 of 30 s\n"):
        stamp = "2026-11-30 14:55:00"
        log = self.home / "claw-jobs" / "demo.log"
        log.parent.mkdir(parents=True)
        log.write_text(log_text)
        (self.jobs / "done.log").write_text(
            f"{stamp} openclaw demo-kimi-a2 {log} status={status} reason=rate_limited\n")
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "fu.state.json").write_text(json.dumps({
            "id": "fu", "rows": [
                {"id": "running-demo", "state": "STARTED"},
                {"id": "waiting-demo", "state": "held", "title": "Synthetic queued item"},
            ]}))
        (self.jobs / ".lock").write_text("999999\n")
        (self.jobs / ".lock.name").write_text("openclaw:orphan-demo\n")
        return log

    def test_schema_window_and_helpers(self):
        log = self.fixture()
        with mock.patch.object(collect.stage, "stage_for", wraps=collect.stage.stage_for) as stage_for, \
             mock.patch.object(collect.percent, "percent_for", wraps=collect.percent.percent_for) as percent_for:
            board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["schema"], 1)
        # ALF-28 TU-hook (trap 23): routes always attach; reason_groups attaches
        # because the failed demo item is a real problem row. grades, held_batches,
        # and cli_cost stay off this fixture (no lanes file, no notify dir, and the
        # queue state "held" is not hold_ready).
        self.assertEqual(set(board), {"schema", "generated_at", "collector", "claude", "slots",
                                      "queues", "pools", "items", "providers", "needs_sarge", "ledger",
                                      "freetier", "accounts", "pushdeploy", "routes", "reason_groups",
                                      "stage_counts"})
        self.assertEqual(board["freetier"]["lanes"], [])
        demo = next(item for item in board["items"] if item["id"] == "demo")
        self.assertEqual(demo["stage"], "failed")
        self.assertEqual(demo["problem"], "failed")
        self.assertEqual(demo["reason"], "rate_limited")
        self.assertTrue(any(item["stage"] == "orphaned" for item in board["items"]))
        self.assertTrue(any(item["stage"] == "held" for item in board["items"]))
        self.assertEqual(board["queues"][0]["remaining"], 1)
        queue_rows = board["queues"][0]["rows"]
        self.assertIsInstance(queue_rows, list)
        by_id = {row["id"]: row for row in queue_rows}
        self.assertEqual(set(by_id["waiting-demo"]), {"id", "title", "state"})
        self.assertEqual(by_id["waiting-demo"]["title"], "Synthetic queued item")
        self.assertEqual(by_id["waiting-demo"]["state"], "held")
        self.assertEqual(by_id["running-demo"]["state"], "STARTED")
        reorderable = [row["id"] for row in queue_rows if str(row["state"]).upper() != "STARTED"]
        self.assertEqual(reorderable, ["waiting-demo"])
        self.assertEqual(board["queues"][0]["first"], "Synthetic queued item")
        self.assertTrue(stage_for.called)
        self.assertTrue(percent_for.called)
        self.assertLessEqual(log.stat().st_size, collect.TAIL_BYTES)
        old_log = self.home / "claw-jobs/old-ok.log"
        old_log.write_text("")
        with (self.jobs / "done.log").open("a") as handle:
            handle.write(f"2026-11-29 14:00:00 openclaw old-ok {old_log} status=ok\n")
            handle.write(f"2026-11-29 14:00:00 openclaw old-failed {old_log} status=failed\n")
        board = collect.collect_board(self.config(), now=self.now)
        ids = {item["id"] for item in board["items"]}
        self.assertIn("old-failed", ids)
        self.assertNotIn("old-ok", ids)

    def test_claude_profiles_from_probe_logs(self):
        queue = self.jobs / "queue"
        queue.mkdir()
        def reading(kind, five, seven):
            return {"type": kind, "rate_limit_info": {
                "status": "allowed", "overageInUse": False,
                "unifiedWindows": {
                    "five_hour": {"utilization": five, "resetsAt": self.now + 3600},
                    "seven_day": {"utilization": seven, "resetsAt": self.now + 86400},
                },
            }}
        p1 = queue / "usage-probe-p1.log"
        p1.write_text("\n".join(map(json.dumps, [
            reading("result", 0.1, 0.1),
            reading("result", 0.2, 0.95),
            reading("rate_limit_event", 0.3, 0.3),
        ])) + "\n{incomplete")
        p2 = queue / "usage-probe-p2.log"
        p2.write_text(json.dumps(reading("rate_limit_event", 0.8, 0.5)))
        os.utime(p1, (self.now - 12, self.now - 12))
        os.utime(p2, (self.now - 30, self.now - 30))
        (self.jobs / ".cc-profile1-hold-until").write_text(collect._iso(self.now + 600))

        claude = collect.collect_board(self.config(), now=self.now)["claude"]
        self.assertEqual((claude["five_hour"], claude["seven_day"]), (0.8, 0.95))
        self.assertEqual(claude["resets"]["five_hour"], collect._iso(self.now + 3600))
        self.assertEqual(claude["profiles"]["p1"]["age_s"], 12)
        self.assertEqual(claude["profiles"]["p1"]["hold_until"], collect._iso(self.now + 600))
        self.assertFalse(claude["profiles"]["p2"]["overage"])

        os.utime(p2, (self.now - 1801, self.now - 1801))
        claude = collect.collect_board(self.config(), now=self.now)["claude"]
        self.assertTrue(claude["profiles"]["p2"]["stale"])
        self.assertEqual(claude["five_hour"], 0.2)

        p1.unlink()
        claude = collect.collect_board(self.config(), now=self.now)["claude"]
        self.assertIsNone(claude["five_hour"])
        self.assertTrue(claude["stale"])
        self.assertEqual(claude["profiles"]["p1"]["status"], "unknown")

        (self.jobs / "claude-usage.json").write_text(json.dumps({
            "five_hour": 0, "read_at": collect._iso(self.now - 10),
        }))
        claude = collect.collect_board(self.config(), now=self.now)["claude"]
        self.assertEqual(claude["five_hour"], 0)
        self.assertIn("p2", claude["profiles"])

    def test_launcher_queue_and_pools(self):
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "queue.json").write_text(json.dumps({
            "settings": {"padding": "x" * collect.TAIL_BYTES, "name": "settings"},
            "jobs": [{"name": "active", "status": "launched"},
                     {"name": "ready", "status": "queued"},
                     {"name": "later", "status": "held"},
                     {"name": "finished", "status": "finished"}],
        }))
        fixture = {
            "cursor-pool": {"pct": 76.5, "resets": "Monday", "as_of_epoch": self.now - 60},
            "composer-trial": {"count": 0, "limit": 5, "jobs": []},
            "grok-paid-wait": {"reason": "Usage balance exhausted", "at": collect._iso(self.now - 300),
                               "first_at": collect._iso(self.now - 600)},
        }
        for name, value in fixture.items():
            (queue / f"{name}.json").write_text(json.dumps(value))

        board = collect.collect_board(self.config(), now=self.now)
        manifest, = board["queues"]
        self.assertEqual(manifest["current"], "active")
        self.assertEqual(manifest["remaining"], 2)
        self.assertEqual({row["id"]: row["state"] for row in manifest["rows"]},
                         {"active": "STARTED", "ready": "queued", "later": "held"})
        pools = {row["id"]: row for row in board["pools"]}
        self.assertEqual(pools["cursor-pool"], {"id": "cursor-pool", "pct": 76.5,
                                                "resets": "Monday", "stale": False})
        self.assertEqual(pools["composer-trial"], {"id": "composer-trial", "count": 0, "limit": 5})
        self.assertEqual(pools["grok-paid-wait"]["since"], collect._iso(self.now - 600))
        self.assertEqual(pools["grok-paid-wait"]["reason"], "Usage balance exhausted")
        stale = collect.collect_board(self.config(), now=self.now + collect.DAY_S)["pools"][0]
        self.assertTrue(stale["stale"])
        self.assertIsNone(stale["pct"])

    def test_accounts_block_wired_with_overage_and_null_sources(self):
        approvals = self.jobs / "approvals"
        approvals.mkdir(mode=0o700)
        until = collect._iso(self.now + 3600)
        (approvals / "overage-p1.json").write_text(json.dumps({"account": "p1", "until": until}))
        # The exact runner payload: the board asks the guards' reader (WP-S2 fix r1).
        stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        (approvals / "overage-p2.json").write_text(json.dumps(
            {"account": "p2", "user": "admin", "at": stamp(self.now), "until": stamp(self.now + 3600),
             "duration_s": 3600, "reason": ""}))
        os.chmod(approvals / "overage-p2.json", 0o600)
        board = collect.collect_board(self.config(), now=self.now)
        rows = {row["id"]: row for row in board["accounts"]}
        self.assertEqual(list(rows), ["p1", "p2", "codex", "cursor", "supergrok", "free"])
        self.assertEqual(rows["p1"]["overage"]["state"], "never")
        self.assertEqual(rows["p2"]["overage"]["state"], "on")
        self.assertIsNone(rows["codex"]["windows"][0]["pct"])
        self.assertTrue(rows["codex"]["windows"][0]["stale"])
        self.assertIsNone(rows["codex"]["cost"]["estimate_usd"])

    def test_running_accounts_counts_live_locks_per_account(self):
        slots = [{"alive": True, "builder": "claude", "profile": "p1", "job": "a"},
                 {"alive": True, "builder": "cc", "profile": "2", "job": "b"},
                 {"alive": True, "builder": "cursor", "job": "c"},
                 {"alive": True, "builder": "cursor", "job": "d"},
                 {"alive": True, "builder": "codex", "job": "e"},
                 {"alive": True, "builder": "claw", "job": "f"},
                 {"alive": False, "builder": "cursor", "job": "g"}]
        self.assertEqual(collect._running_accounts(slots, ["f", "h"]),
                         {"p1": 1, "p2": 1, "cursor": 2, "codex": 1, "free": 2})

    def test_ledger_reconciles_csv_and_run_costs_in_pacific_time(self):
        now = datetime.fromisoformat("2026-12-01T02:30:00+00:00").timestamp()
        (self.jobs / "usage.csv").write_text(
            "time,job,model,turns,in_tok,out_tok,cache_read,est_cost_usd,result\n"
            "2026-11-29T18:00,demo,opus,1,2,3,4,1.00,ok\n"
            "2026-11-25T18:00,earlier,opus,1,2,3,4,3.00,ok\n"
            "2026-11-23T00:00,monday,opus,1,2,3,4,4.00,ok\n"
            "2026-11-22T23:59,prior-week,opus,1,2,3,4,8.00,ok\n"
            "2026-11-29T17:00,csv-only,opus,1,2,3,4,0.50,ok\n"
            "2026-11-29T16:00,unknown,opus,1,2,3,4,,ok\n"
        )
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "queue.json").write_text('{"jobs":[{"name":"csv-only","status":"held"},'
                                           '{"name":"unknown","status":"held"}]}')
        runs = self.jobs / "runs"
        runs.mkdir()
        for name, cost, ended in [
            ("demo", 1.25, "2026-11-30T02:00:12+00:00"),
            ("run-only", 2.00, "2026-11-30T00:00:00+00:00"),
            ("record-earlier", 0.75, "2026-11-26T02:00:00+00:00"),
            ("same-job-retry", 0.25, "2026-11-29T22:00:00+00:00"),
        ]:
            path = runs / f"{name}.json"
            path.write_text(json.dumps({
                "run_id": name, "item": "demo" if name == "same-job-retry" else name,
                "builder": "claude", "kind": "build", "status": "ok",
                "ended_at": ended, "cost_usd": cost,
            }))
            stamp = datetime.fromisoformat(ended).timestamp()
            os.utime(path, (stamp, stamp))

        board = collect.collect_board(self.config(), now=now - 86400)
        self.assertEqual(board["ledger"], {"today_usd": 4.0, "week_usd": 11.75,
                                           "saved_usd": None, "saved_basis": "unknown", "partial": True})
        items = {item["id"]: item for item in board["items"]}
        self.assertEqual(items["demo"]["usage"], "$1.25")
        self.assertEqual(items["csv-only"]["usage"], "$0.50")
        self.assertIsNone(items["unknown"]["usage"])

    def test_ledger_without_sources_keeps_amounts_unknown(self):
        board = collect.collect_board(self.config(), now=self.now)
        self.assertIsNone(board["ledger"]["today_usd"])
        self.assertIsNone(board["ledger"]["week_usd"])
        self.assertIsNone(board["ledger"]["saved_usd"])
        self.assertTrue(board["ledger"]["partial"])

    def test_needs_sarge_uses_host_signals_without_echoing_source_text(self):
        queue = self.jobs / "queue"
        queue.mkdir()
        secret = "sk-ant-api03-" + "a" * 48
        (queue / "grok-paid-wait.json").write_text(json.dumps({"reason": secret}))
        (self.jobs / ".cc-profile1-hold-until").write_text(collect._iso(self.now + 3600))
        for name, weekly, short, age in [("p1", 0.95, 0.90, 10), ("p2", 1, 1, 1801)]:
            probe = queue / f"usage-probe-{name}.log"
            probe.write_text(json.dumps({"type": "result", "unifiedWindows": {
                "five_hour": {"utilization": short}, "seven_day": {"utilization": weekly},
            }}))
            os.utime(probe, (self.now - age, self.now - age))
        (self.jobs / ".lock.s2").write_text("12345\n")
        (self.jobs / ".lock.s2.name").write_text("claude:p2:" + secret)
        (self.jobs / ".lock.s3").write_text("invalid")
        (self.jobs / ".lock.s4").write_text("12346")
        (self.jobs / ".fu-queue.stop").touch()
        daemon = self.home / "claw" / "freetier" / "daemon.pid"
        daemon.parent.mkdir(parents=True)
        daemon.write_text("12347\n")
        os.utime(daemon, (self.now - 100, self.now - 100))
        (self.jobs / "needs-sarge.jsonl").write_text(
            '{"id":"operator-ask","type":"ask","question":"Pick a lane"}\n')

        with mock.patch.object(collect.locks, "pid_alive", side_effect=lambda pid: pid == 12346):
            board = collect.collect_board(self.config(), now=self.now)
        rows = {row["id"]: row for row in board["needs_sarge"]}
        self.assertEqual(set(rows), {"grok-paid-wait", "claude-p1-hold", "claude-p1-weekly",
                                     "claude-p1-five-hour", "orphaned-slot-2", "ftq-daemon-dead",
                                     "operator-ask"})
        # Sarge r2 ruling (WP-D2): the retired FU queue raises no item, even with .fu-queue.stop present.
        self.assertNotIn("fu-queue-stopped", rows)
        self.assertEqual(rows["ftq-daemon-dead"]["since"], collect._iso(self.now - 100))
        self.assertEqual(rows["claude-p1-five-hour"]["since"], collect._iso(self.now - 10))
        self.assertEqual(rows["ftq-daemon-dead"]["severity"], "error")
        self.assertNotIn(secret, json.dumps(rows))

    def test_provider_cards_include_paid_runs_and_resolve_legacy_ids(self):
        runs = self.jobs / "runs"
        runs.mkdir()
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "grok-paid-wait.json").write_text('{"reason":"Usage balance exhausted"}')
        reset = self.now + 900
        probe = queue / "usage-probe-p2.log"
        probe.write_text(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "unifiedWindows": {
                "five_hour": {"utilization": 1, "resetsAt": reset},
            },
        }}))
        os.utime(probe, (self.now - 10, self.now - 10))
        cc_log = self.jobs / "cc-example.log"
        cc_log.write_text("===== ccjob profile=2 config_dir=fixture =====\n")
        chain_log = self.home / "claw-jobs" / "legacy-chain.log"
        chain_log.parent.mkdir()
        chain_log.write_text('{"result":{"meta":{"agentMeta":{"provider":"zai"}}}}')
        cache = collect.FileCache(self.config().cache)
        collect._tail_text(cc_log, cache)
        collect._tail_text(chain_log, cache)
        cache.save()

        def run(name, builder, **values):
            record = dict(run_id=name, item=name, builder=builder, kind="build", status="ok",
                          ended_at=collect._iso(self.now - 20))
            record.update(values)
            (runs / f"{name}.json").write_text(json.dumps(record))
        run("cc-a", "claude", profile="p1")
        run("cc-b", "claude", log=str(cc_log), status="throttled")
        run("grok-a", "grok", provider="xai")
        run("codex-a", "codex", provider="openai", status="failed",
            reason={"category":"provider","detail":"timeout"})
        run("legacy", "openclaw", provider="nvidia", model="nvidia/moonshotai/kimi")
        run("model-chain", "openclaw", provider="chain", model="chain", tokens={"zai":{"in":4}})
        run("legacy-with-log", "openclaw", provider="chain", model="chain", log=str(chain_log))
        run("unresolved-chain", "openclaw", provider="chain", model="chain")
        run("unknown-profile", "claude", provider="anthropic")

        providers = {row["id"]: row for row in collect.collect_board(self.config(), now=self.now)["providers"]}
        self.assertEqual(set(providers), {"claude-p1", "claude-p2", "grok", "codex", "cursor",
                                          "nvidia-trial", "zai"})
        self.assertEqual((providers["claude-p1"]["runs"], providers["claude-p1"]["ok"]), (1, 1))
        self.assertEqual(providers["claude-p2"]["rate_limits"], 1)
        self.assertEqual(providers["claude-p2"]["state"], "amber")
        self.assertEqual(providers["claude-p2"]["reset_at"], collect._iso(reset))
        self.assertEqual(providers["claude-p2"]["backoff_s"], 900)
        self.assertEqual(providers["grok"]["blocked_reason"], "Usage balance exhausted")
        self.assertEqual(providers["grok"]["state"], "amber")
        self.assertEqual(providers["codex"]["timeouts"], 1)
        self.assertEqual(providers["cursor"]["state"], "unknown")
        self.assertIsNone(providers["cursor"]["runs"])
        self.assertEqual(providers["nvidia-trial"]["runs"], 1)
        self.assertEqual(providers["zai"]["runs"], 2)

    def test_atomic_replace_mode_and_stdout(self):
        self.fixture()
        target = self.ops / "state" / "workboard.json"
        target.parent.mkdir()
        target.write_text("old")
        target.chmod(0o600)
        board = collect.collect_board(self.config(), now=self.now)
        with mock.patch("os.replace", wraps=os.replace) as replace:
            collect.write_board(board, target)
        self.assertTrue(replace.called)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(json.loads(target.read_text())["schema"], 1)
        self.assertEqual(list(target.parent.glob("*.tmp")), [])
        bad_ops = self.root / "missing" / "read-only"
        os.environ["WORKBOARD_OPS_ROOT"] = str(bad_ops)
        os.environ.pop("WORKBOARD_BOARD_PATH", None)
        with mock.patch("sys.stdout", new=io.StringIO()) as stdout:
            self.assertEqual(collect.main(["--once", "--stdout"]), 0)
            self.assertEqual(json.loads(stdout.getvalue())["schema"], 1)
        self.assertFalse(bad_ops.exists())

    def test_nonfinite_pushdeploy_state_cannot_block_snapshot(self):
        state = self.home / ".local" / "state" / "pushdeploy" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text('{"last_run": -1e999, "flags": {"finite": 12.5, "too_large": 1e999},'
                         ' "blocked_since": {"tower": NaN}}')
        target = self.ops / "state" / "workboard.json"

        with mock.patch("pushdeploy_state.DEFAULT_REPOS", {}):
            board = collect.collect_board(self.config(), now=self.now)
        collect.write_board(board, target)

        snapshot = json.loads(target.read_text())
        self.assertEqual(snapshot["schema"], 1)
        pushdeploy = snapshot["pushdeploy"]
        self.assertIsNone(pushdeploy["last_run"])
        self.assertIsNone(pushdeploy["last_run_age_s"])
        self.assertEqual(pushdeploy["flags"], {"finite": 12.5})
        self.assertEqual(pushdeploy["blocked_since"], {})

    def test_run_record_and_cache_reuse(self):
        self.fixture(status="ok")
        runs = self.jobs / "runs"
        runs.mkdir()
        record = {"run_id": "run-1", "item": "demo-kimi-a2", "kind": "build",
                  "builder": "openclaw", "model": "synthetic/model", "provider": "synthetic",
                  "branch": "claw/demo", "status": "ok", "started_at": "2026-11-30T22:30:00+00:00",
                  "ended_at": "2026-11-30T22:55:00+00:00", "commits_on_branch": 1}
        (runs / "run-1.json").write_text(json.dumps(record))
        first = collect.collect_board(self.config(), now=self.now)
        demo = next(item for item in first["items"] if item["id"] == "demo")
        self.assertEqual(demo["model"], "synthetic/model")
        self.assertEqual(demo["branch"], "claw/demo")
        self.assertTrue((self.home / ".cache/workboard/state.json").is_file())
        with mock.patch.object(collect.donelog, "read_tail", side_effect=AssertionError("cache miss")):
            second = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(second["items"], first["items"])

    def test_slot_classes_and_free_tier_pause(self):
        for slot, name in enumerate(("codex:build", "claude:revc2-build",
                                     "codex:chain-build", "openclaw:free", "cursor:rev-build"), 1):
            lock = self.jobs / (".lock" if slot == 1 else f".lock.s{slot}")
            lock.write_text(str(slot))
            lock.with_name(lock.name + ".name").write_text(name)
        freetier = self.home / "claw/freetier"
        freetier.mkdir(parents=True)
        (freetier / "PAUSE").touch()
        with mock.patch.object(collect.locks, "pid_alive", side_effect=lambda pid: pid in range(1, 5)):
            with mock.patch.object(collect.locks, "running_claw_jobs", return_value=["free"]):
                board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["slots"], {
            "used": 1, "max": 3, "builders_used": 1, "builders_max": 3,
            "reviews": 1, "merge_tests": 1, "free_lanes_running": 1, "paid_slots_used": 3,
        })
        self.assertEqual(board["freetier"]["paid_slots"], 3)
        self.assertIs(board["freetier"]["paused"], True)
        (freetier / "PAUSE").unlink()
        (freetier / "queue.json").write_text('{"paused": true}')
        self.assertIs(collect.collect_board(self.config(), now=self.now)["freetier"]["paused"], True)

    def test_claude_profile_lock_and_usage_model(self):
        lock = self.jobs / ".lock.s2"
        lock.write_text("22")
        os.utime(lock, (self.now - 90, self.now - 90))
        (self.jobs / ".lock.s2.name").write_text("claude:p2:mdu-s2")
        (self.jobs / ".lock.s1").write_text("11")
        (self.jobs / ".lock.s1.name").write_text("claude:p1:ccjob-p1-overage")
        (self.jobs / "usage.csv").write_text(
            "2026-11-30 14:52:00,mdu-s2,sonnet,2,1,2,0,0.05,ok\n"
            "2026-11-30 14:53:00,mdu-s2,opus,2,1,2,0,0.05,ok\n")
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual([item["id"] for item in board["items"]], ["mdu-s2"])
        item = board["items"][0]
        self.assertEqual((item["builder"], item["profile"], item["model"]), ("cc", "p2", "opus"))
        self.assertEqual(item["started_at"], collect._iso(self.now - 90))

    def test_item_usage_and_latest_review(self):
        runs = self.jobs / "runs"
        runs.mkdir()
        for name, offset, cost in [("old", 500, 2.50), ("new", 200, 0.375)]:
            (runs / f"{name}.json").write_text(json.dumps({
                "item": "alpha", "run_id": name, "builder": "claude", "profile": 2,
                "family": "claude", "effort": "high", "cost_usd": cost,
                "tokens": {"anthropic": {"in": 123, "out": 45}, "other": {"in": 10}},
                "started_at": self.now - offset,
            }))
        (self.jobs / "done.log").write_text(
            "2026-11-30 14:52:00 cursor legacy /missing status=ok model=composer effort=high family=cursor\n")
        reviews = self.jobs / "reviews"
        reviews.mkdir()
        older = reviews / "rev-alpha.md"
        older.write_text("VERDICT: PASS\n")
        os.utime(older, (self.now - 100, self.now - 100))
        latest = reviews / "rev-alpha-r2.md"
        latest.write_text("# Review\n**VERDICT:** FIX NEEDED\nVERDICT: PASS\nBearer fake-secret\n")
        os.utime(latest, (self.now - 30, self.now - 30))
        foreign = reviews / "rev-alphabet.md"
        foreign.write_text("VERDICT: PASS\n")
        os.utime(foreign, (self.now - 10, self.now - 10))
        items = {item["id"]: item for item in collect.collect_board(self.config(), now=self.now)["items"]}
        alpha = items["alpha"]
        self.assertEqual((alpha["family"], alpha["effort"], alpha["account"]), ("claude", "high", "claude p2"))
        self.assertEqual((alpha["cost_usd"], alpha["usage"], alpha["tokens"]), (0.375, "$0.38", {"in": 133, "out": None}))
        self.assertEqual((alpha["verdict"], alpha["review_age_s"]), ("FIX NEEDED", 30))
        self.assertNotIn("fake-secret", json.dumps(alpha))
        legacy = items["legacy"]
        self.assertEqual((legacy["model"], legacy["family"], legacy["effort"], legacy["account"]),
                         ("composer", "cursor", "high", "cursor"))
        self.assertEqual((legacy["cost_usd"], legacy["tokens"], legacy["verdict"], legacy["review_age_s"]),
                         (None, {"in": None, "out": None}, "pending", None))
        findings = reviews / "rev-alpha.findings.json"
        findings.write_text("[]")
        os.utime(findings, (self.now - 5, self.now - 5))
        alpha = next(item for item in collect.collect_board(self.config(), now=self.now)["items"] if item["id"] == "alpha")
        self.assertEqual((alpha["verdict"], alpha["review_age_s"]), ("PASS", 5))

    def test_builder_labels_from_live_locks_and_records(self):
        (self.jobs / ".lock").write_text("123")
        (self.jobs / ".lock.name").write_text("codex:live-build")
        runs = self.jobs / "runs"
        runs.mkdir()
        (runs / "live.json").write_text(json.dumps({
            "item": "live-build", "builder": "claude", "started_at": self.now - 300,
        }))
        (runs / "bot.json").write_text(json.dumps({"item": "bot-build", "builder": "grokbot"}))
        (runs / "family.json").write_text(json.dumps({"item": "family-build", "family": "openai"}))
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            with mock.patch.object(collect.locks, "running_claw_jobs", return_value=["free-build"]):
                board = collect.collect_board(self.config(), now=self.now)
        items = {item["id"]: (item["builder"], item["builder_label"]) for item in board["items"]}
        self.assertEqual(items, {"live-build": ("codex", "Codex"), "bot-build": ("grokbot", "Grok Bot"),
                                 "family-build": ("codex", "Codex"), "free-build": ("openclaw", "OpenClaw")})

    def test_completed_stage_from_branch_ancestry_gate_and_activity(self):
        repo = self.root / "fixture-repo"
        repo.mkdir()

        def git(*args):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

        git("init", "-b", "main")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.test")
        git("commit", "--allow-empty", "-m", "Base")
        git("switch", "-c", "feat/landed")
        git("commit", "--allow-empty", "-m", "Build")
        git("switch", "main")
        git("merge", "--ff-only", "feat/landed")
        git("switch", "-c", "feat/unmerged")
        git("commit", "--allow-empty", "-m", "Unmerged")
        runs = self.jobs / "runs"
        runs.mkdir()
        for name, branch, commits, kind in [
            ("landed", "feat/landed", 1, "build"), ("unmerged", "feat/unmerged", 1, "build"),
            ("rev-check-only", "feat/unmerged", 0, None),
            ("empty", "feat/unmerged", 0, "build"),
        ]:
            (runs / f"{name}.json").write_text(json.dumps({
                "item": name, "status": "ok", "builder": "cursor", "kind": kind,
                "branch": branch, "worktree": str(repo), "commits_on_branch": commits,
                "ended_at": self.now - 7 * 3600,
            }))
        (self.jobs / "done.log").write_text(
            "2026-11-30 07:55:00 cursor rev-check-only /missing status=ok\n")
        items = {row["id"]: row for row in collect.collect_board(self.config(), now=self.now)["items"]}
        self.assertEqual(items["landed"]["stage"], "merged")
        self.assertEqual(items["unmerged"]["stage"], "verifying")
        self.assertEqual(items["unmerged"]["reason"], "waiting for merge/gate")
        self.assertEqual(items["unmerged"]["last_activity_s"], 7 * 3600)
        self.assertEqual(items["check-only"]["stage"], "verifying")
        self.assertIsNone(items["check-only"]["problem"])
        self.assertEqual(items["empty"]["stage"], "failed")

    def test_live_item_uses_scrubbed_log_then_queue_metadata(self):
        log = self.jobs / "live.log"
        log.write_text("Fetched inputs\nWorking through check 2 (Bearer ghp_FAKE123456789ABCDE)\n")
        os.utime(log, (self.now - 5, self.now - 5))
        (self.jobs / ".lock").write_text("222")
        (self.jobs / ".lock.name").write_text("codex:live-task")
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({"id": "q", "rows": [{
            "id": "live-task", "state": "STARTED", "title": "Queue title", "why": "Queue why",
            "now": "Queue activity", "reason": "Queue reason",
        }]}))
        runs = self.jobs / "runs"
        runs.mkdir()
        (runs / "run.json").write_text(json.dumps({"item": "live-task", "builder": "codex",
                                                  "log": str(log), "title": "Run title"}))
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            item = collect.collect_board(self.config(), now=self.now)["items"][0]
            self.assertIn("Working through check 2", item["now"])
            self.assertNotIn("FAKE123456789ABCDE", item["now"])
            self.assertEqual((item["title"], item["why"], item["reason"]),
                             ("Run title", "Queue why", "Queue reason"))
            log.unlink()
            item = collect.collect_board(self.config(), now=self.now)["items"][0]
            self.assertEqual(item["now"], "Queue activity")
            lock = self.jobs / ".lock"
            os.utime(lock, (self.now - 15, self.now - 15))
            minute = datetime.fromtimestamp(self.now - 15, collect.PT).strftime("%Y%m%d-%H%M")
            launcher = self.jobs / f"{minute}-live-task.log"
            launcher.write_text("Launcher activity\n")
            os.utime(launcher, (self.now - 10, self.now - 10))
            item = collect.collect_board(self.config(), now=self.now)["items"][0]
            self.assertEqual(item["now"], "Launcher activity")

    def test_bad_fixtures_do_not_abort(self):
        (self.jobs / "done.log").write_text("not a done row\n")
        (self.jobs / "queue.json").write_text("[]")
        (self.jobs / "needs-sarge.jsonl").write_text("not-json\n")
        board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["items"], [])
        self.assertEqual(board["slots"], {
            "used": 0, "max": 3, "builders_used": 0, "builders_max": 3,
            "reviews": 0, "merge_tests": 0, "free_lanes_running": 0, "paid_slots_used": 0,
        })
        self.assertIsNone(board["freetier"]["paused"])

    def test_once_writes_schema_v1(self):
        self.fixture()
        target = self.ops / "state" / "workboard.json"
        self.assertFalse(target.exists())
        self.assertEqual(collect.main(["--once"]), 0)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        written = json.loads(target.read_text())
        self.assertEqual(written["schema"], 1)
        self.assertNotIn("_ended", json.dumps(written))
        self.assertNotIn("_active", json.dumps(written))

    def _deploy_record(self, item, deployed, live, marker=None):
        runs = self.jobs / "runs"
        runs.mkdir(exist_ok=True)
        record = {
            "run_id": "run-" + item,
            "item": item,
            "kind": "review",
            "builder": "grok",
            "status": "ok",
            "started_at": "2026-11-30T22:30:00+00:00",
            "ended_at": "2026-11-30T22:50:00+00:00",
            "commits_on_branch": 2,
            "deployed_version": deployed,
            "live_version": live,
        }
        if marker is not None:
            record["stage_marker"] = marker
        (runs / ("run-" + item + ".json")).write_text(json.dumps(record))

    def test_deployed_stage_emits_version(self):
        self._deploy_record("deploy-item", "1.2.3", "1.2.3", "deployed 1.2.3")
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "deploy-item")
        self.assertEqual(item["stage"], "deployed")
        self.assertEqual(item["version"], "1.2.3")

    def test_deploy_marker_emits_version_before_live_catches_up(self):
        self._deploy_record("marker-item", "2.0.0", "1.9.0", "deployed 2.0.0")
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "marker-item")
        self.assertNotEqual(item["stage"], "deployed")
        self.assertEqual(item["version"], "2.0.0")

    def test_marker_text_version_and_no_invented_version(self):
        self._deploy_record("text-item", "soon", "soon", "deployed 3.4.5")
        self.fixture()
        board = collect.collect_board(self.config(), now=self.now)
        text_item = next(row for row in board["items"] if row["id"] == "text-item")
        self.assertEqual(text_item["version"], "3.4.5")
        demo = next(row for row in board["items"] if row["id"] == "demo")
        self.assertNotIn("version", demo)

    def test_ack_hides_problem_until_attempt_or_stage_changes(self):
        self.fixture(status="failed")
        first = collect.collect_board(self.config(), now=self.now)
        demo = next(row for row in first["items"] if row["id"] == "demo")
        self.assertEqual(demo["problem"], "failed")
        ack = {
            "user": "sarge",
            "at": "2026-11-30T22:00:00+00:00",
            "note": "",
            "stage": demo["stage"],
            "attempt": collect._attempt_token(demo),
        }
        (self.jobs / "workboard-acks.json").write_text(json.dumps({"acks": {"demo": ack}}))
        hidden = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("demo", {row["id"] for row in hidden["items"]})

        runs = self.jobs / "runs"
        runs.mkdir()
        (runs / "run-new.json").write_text(json.dumps({
            "run_id": "run-new",
            "item": "demo-kimi-a2",
            "kind": "build",
            "builder": "openclaw",
            "status": "failed",
            "started_at": "2026-11-30T23:00:00+00:00",
            "ended_at": "2026-11-30T23:10:00+00:00",
            "commits_on_branch": 1,
        }))
        again = collect.collect_board(self.config(), now=self.now)
        demo_again = next(row for row in again["items"] if row["id"] == "demo")
        self.assertEqual(demo_again["problem"], "failed")

        ack["stage"] = "stalled"
        ack["attempt"] = collect._attempt_token(demo_again)
        (self.jobs / "workboard-acks.json").write_text(json.dumps({"acks": {"demo": ack}}))
        restaged = collect.collect_board(self.config(), now=self.now)
        self.assertIn("demo", {row["id"] for row in restaged["items"]})

    def test_legacy_ack_hides_until_a_newer_attempt(self):
        self.fixture(status="failed")
        (self.jobs / "workboard-acks.json").write_text(json.dumps({
            "acks": {"demo": {"user": "sarge", "at": "2099-01-01T00:00:00+00:00", "note": ""}}
        }))
        hidden = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("demo", {row["id"] for row in hidden["items"]})
        (self.jobs / "workboard-acks.json").write_text(json.dumps({
            "acks": {"demo": {"user": "sarge", "at": "2000-01-01T00:00:00+00:00", "note": ""}}
        }))
        shown = collect.collect_board(self.config(), now=self.now)
        demo = next(row for row in shown["items"] if row["id"] == "demo")
        self.assertEqual(demo["problem"], "failed")

    def test_ack_does_not_drop_a_non_problem(self):
        self.fixture(status="ok")
        first = collect.collect_board(self.config(), now=self.now)
        demo = next(row for row in first["items"] if row["id"] == "demo")
        self.assertFalse(demo.get("problem"))
        self.assertNotIn(demo["stage"], ("failed", "fix_needed", "stalled", "orphaned"))
        (self.jobs / "workboard-acks.json").write_text(json.dumps({
            "acks": {"demo": {
                "user": "sarge",
                "at": "2099-01-01T00:00:00+00:00",
                "note": "",
                "stage": demo["stage"],
                "attempt": collect._attempt_token(demo),
            }}
        }))
        board = collect.collect_board(self.config(), now=self.now)
        self.assertIn("demo", {row["id"] for row in board["items"]})

    def test_stale_started_loses_to_done_log(self):
        stamp = "2026-11-30 14:50:00"
        log = self.home / "claw-jobs" / "stale.log"
        log.parent.mkdir(parents=True)
        log.write_text("finished\n")
        (self.jobs / "done.log").write_text(
            "%s grok grok-stale-item %s status=ok\n" % (stamp, log))
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({
            "id": "q", "rows": [{"id": "grok-stale-item", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "stale-item")
        self.assertEqual(item["stage"], "verifying")
        self.assertNotEqual(item["stage"], "building")

    def test_started_without_status_is_not_running(self):
        self.assertTrue(collect._terminal_status(None))
        self.assertTrue(collect._terminal_status("ok"))
        self.assertFalse(collect._terminal_status("requeued"))
        stamp = "2026-11-30 14:50:00"
        log = self.home / "claw-jobs" / "cursor-done.log"
        log.parent.mkdir(parents=True)
        log.write_text("finished\n")
        (self.jobs / "done.log").write_text("%s cursor nostatus-item %s\n" % (stamp, log))
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({
            "id": "q", "rows": [{"id": "nostatus-item", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "nostatus-item")
        self.assertNotEqual(item["stage"], "building")
        self.assertNotEqual(item["stage"], "gate")

    def test_started_stays_finished_when_done_line_scrolls_away(self):
        (self.jobs / "done.log").write_text("")
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({
            "id": "q", "rows": [{"id": "scrolled-item", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "scrolled-item")
        self.assertNotEqual(item["stage"], "building")

    def test_live_requeue_loop_keeps_started_running(self):
        stamp = "2026-11-30 14:50:00"
        log = self.home / "claw-jobs" / "rq.log"
        log.parent.mkdir(parents=True)
        log.write_text("done\n")
        (self.jobs / "done.log").write_text(
            "%s openclaw rq-item %s status=requeued reason=rate_limited\n" % (stamp, log))
        (self.jobs / "launch-rq-item.log").write_text("armed 2026-11-30 14:40:00 pid 4242\n")
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "q.state.json").write_text(json.dumps({
            "id": "q", "rows": [{"id": "rq-item", "state": "STARTED"}]}))
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "rq-item")
        self.assertEqual(item["stage"], "building")

    def test_building_eta_uses_verified_commit_times(self):
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)

        def commit(name, epoch):
            (repo / name).write_text(name + "\n")
            env = os.environ.copy()
            stamp = "@%d" % int(epoch)
            env["GIT_AUTHOR_DATE"] = stamp
            env["GIT_COMMITTER_DATE"] = stamp
            subprocess.run(["git", "-C", str(repo), "add", name], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", name], check=True, capture_output=True, env=env)
            return subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True, capture_output=True, text=True,
            ).stdout.strip()

        first = commit("a.txt", self.now - 3600)
        second = commit("b.txt", self.now - 60)
        log = self.home / "claw-jobs" / "eta.log"
        log.parent.mkdir(parents=True)
        log.write_text("working\n")
        (self.jobs / ".lock").write_text("4242\n")
        (self.jobs / ".lock.name").write_text("grok:eta-item\n")
        runs = self.jobs / "runs"
        runs.mkdir()
        (runs / "run-eta.json").write_text(json.dumps({
            "run_id": "run-eta",
            "item": "eta-item",
            "kind": "build",
            "builder": "grok",
            "status": "running",
            "worktree": str(repo),
            "branch": "main",
            "started_at": self.now - 7200,
            "log": str(log),
            "checklist": {"rows": [
                {"label": "S1", "state": "done", "commit": first},
                {"label": "S2", "state": "done", "commit": second},
                {"label": "S3", "state": "pending"},
            ]},
        }))
        (runs / "run-gate.json").write_text(json.dumps({
            "run_id": "run-gate",
            "item": "older-gate",
            "kind": "gate",
            "builder": "grok",
            "status": "ok",
            "started_at": self.now - 1200,
            "ended_at": self.now - 600,
        }))
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "eta-item")
        self.assertEqual(item["stage"], "building")
        self.assertIn("min to built", item["queue"])
        self.assertIn("then ~10 min gate", item["queue"])

    def test_stall_uses_the_newer_of_job_and_run_logs(self):
        job_log = self.home / "claw-jobs" / "stall-job.log"
        run_log = self.jobs / "stall-run.log"
        job_log.parent.mkdir(parents=True)
        job_log.write_text("job\n")
        run_log.write_text("run\n")
        (self.jobs / ".lock").write_text("4242\n")
        (self.jobs / ".lock.name").write_text("grok:stall-item\n")
        runs = self.jobs / "runs"
        runs.mkdir()

        def write_run(log):
            (runs / "run-stall.json").write_text(json.dumps({
                "run_id": "run-stall",
                "item": "stall-item",
                "kind": "build",
                "builder": "grok",
                "status": "running",
                "started_at": self.now - 7200,
                "log": log,
            }))

        def write_done(log):
            if log is None:
                (self.jobs / "done.log").write_text("")
                return
            (self.jobs / "done.log").write_text(
                "2026-11-30 14:00:00 grok stall-item %s\n" % log)

        def stage():
            with mock.patch.object(collect.locks, "pid_alive", return_value=True):
                board = collect.collect_board(self.config(), now=self.now)
            item = next(row for row in board["items"] if row["id"] == "stall-item")
            return item["stage"]

        def age(path, seconds):
            os.utime(path, (self.now - seconds, self.now - seconds))

        write_run(str(run_log))
        write_done(str(job_log))
        age(run_log, 2000)
        age(job_log, 30)
        self.assertEqual(stage(), "building")

        age(run_log, 30)
        age(job_log, 2000)
        self.assertEqual(stage(), "building")

        age(run_log, 2000)
        age(job_log, 900)
        self.assertEqual(stage(), "stalled")

        write_done(None)
        age(run_log, 2000)
        self.assertEqual(stage(), "stalled")

        write_done(str(job_log))
        write_run(str(self.jobs / "missing-run.log"))
        age(job_log, 30)
        self.assertEqual(stage(), "building")

    def test_slash_merged_marker_is_stage_merged(self):
        merged = self.jobs / "merged"
        merged.mkdir()
        (merged / "feat__item.merged").write_text("merged\n")
        runs = self.jobs / "runs"
        runs.mkdir()
        (runs / "run-item.json").write_text(json.dumps({
            "run_id": "run-item",
            "item": "item",
            "kind": "build",
            "builder": "grok",
            "status": "ok",
            "branch": "feat/item",
            "started_at": "2026-11-30T22:00:00+00:00",
            "ended_at": "2026-11-30T22:30:00+00:00",
            "commits_on_branch": 0,
        }))
        board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "item")
        self.assertEqual(item["stage"], "merged")

    def test_gate_name_is_not_building(self):
        with mock.patch.object(collect.locks, "pid_alive", return_value=True):
            (self.jobs / ".lock").write_text("4242\n")
            (self.jobs / ".lock.name").write_text("cursor:revc1-demo-gate\n")
            board = collect.collect_board(self.config(), now=self.now)
        item = next(row for row in board["items"] if row["id"] == "demo-gate")
        self.assertEqual(item["stage"], "gate")
        self.assertEqual(item["builder_label"], "Cursor")

    def test_secret_paths_are_not_opened(self):
        secret = self.home / ".secrets" / "key"
        secret.parent.mkdir()
        secret.write_text("RATE-LIMITED attempt 1 waited 1 of 9 s\nsk-supersecretvalue\n")
        stamp = "2026-11-30 14:55:00"
        (self.jobs / "done.log").write_text(
            "%s openclaw secret-job %s status=requeued reason=rate_limited\n" % (stamp, secret))
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "fu.state.json").write_text(json.dumps({
            "id": "fu", "rows": [{"id": "secret-job", "state": "STARTED"}]}))
        board = collect.collect_board(self.config(), now=self.now)
        blob = json.dumps(board)
        self.assertNotIn("sk-supersecretvalue", blob)
        self.assertNotIn("supersecret", blob)
        item = next(row for row in board["items"] if row["id"] == "secret-job")
        self.assertNotEqual(item["stage"], "building")
        self.assertIsNone(item["now"])
        self.assertNotEqual(item["now"], "Waiting on rate limit (1/9 s)")

    def _freetier_tree(self):
        claw = self.home / "claw" / "freetier"
        state = claw / "state"
        state.mkdir(parents=True)
        digests = self.jobs / "freetier" / "digests"
        digests.mkdir(parents=True)
        return claw, state, digests

    def test_freetier_lanes_from_fixtures(self):
        claw, state, digests = self._freetier_tree()
        (claw / "lanes.json").write_text(json.dumps({
            "lanes": [{
                "lane": "glm53",
                "model": "example/glm",
                "provider": "nvidia",
                "family": "glm",
                "max_jobs_per_day": 4,
            }],
            "providers": {"openrouter": {"daily_floor": 80}},
        }))
        (claw / "queue.json").write_text(json.dumps({
            "jobs": [{
                "id": "job-glm",
                "state": "building",
                "run": {"lane": "glm53", "kind": "build"},
            }],
        }))
        (state / "cooldown.json").write_text("{}\n")
        (state / "or-quota.json").write_text(json.dumps({"remaining": 808, "limit": 1000}))
        (state / "lane-day.json").write_text(json.dumps({"glm53": 1}))
        (state / "catalog.json").write_text(json.dumps({"added": ["flint"]}))
        (self.jobs / "freetier-grades.csv").write_text(
            "ts,job,step,lane,model,provider,family,attempt,outcome\n"
            "2026-11-30 08:00:00,demo,build,glm53,example/glm,nvidia,glm,1,built\n"
        )
        older = digests / "digest-20261130-1200.md"
        newer = digests / "digest-20261130-1455.md"
        older.write_text("## One-line for Sarge\nolder line that must not win\n")
        newer.write_text(
            "# Free-tier digest\n\n## Failures\n- RAW-JOB-LOG should not be copied\n\n"
            "## One-line for Sarge (draft)\nFree tier, last 30 min: 1 built.\n"
        )
        os.utime(older, (self.now - 3600, self.now - 3600))
        os.utime(newer, (self.now, self.now))
        board = collect.collect_board(self.config(), now=self.now)
        lanes = board["freetier"]["lanes"]
        self.assertTrue(lanes)
        row = next(item for item in lanes if item["id"] == "glm53")
        self.assertEqual(row["status"], "building")
        self.assertEqual(row["job"], "job-glm")
        self.assertEqual(row["built"], 1)
        self.assertEqual(row["day_used"], 1)
        self.assertEqual(row["day_cap"], 4)
        self.assertEqual(board["freetier"]["or_remaining"], 808)
        self.assertEqual(board["freetier"]["or_limit"], 1000)
        self.assertEqual(board["freetier"]["or_floor"], 80)
        self.assertEqual(board["freetier"]["catalog"]["new"], ["flint"])
        self.assertEqual(board["freetier"]["digest"]["line"], "Free tier, last 30 min: 1 built.")
        self.assertEqual(board["freetier"]["digest"]["at"], "2026-11-30 14:55")
        blob = json.dumps(board)
        self.assertNotIn("RAW-JOB-LOG", blob)
        self.assertNotIn("older line that must not win", blob)

    def test_freetier_digest_status_summary(self):
        _, _, digests = self._freetier_tree()
        path = digests / "digest-20261130-1455.md"
        path.write_text("# Free-tier digest\n\n## Failures\n- RAW-JOB-LOG line\n")
        (self.jobs / "done.log").write_text(
            "2026-11-30 14:55:00 openclaw ft-digest-1455 %s status=digest merged=1 built=2 failed=0\n" % path)
        board = collect.collect_board(self.config(), now=self.now)
        self.assertEqual(board["freetier"]["lanes"], [])
        self.assertEqual(board["freetier"]["digest"]["line"], "merged=1 built=2 failed=0")
        self.assertNotIn("RAW-JOB-LOG", json.dumps(board["freetier"]))

    def test_freetier_digest_daemon_and_jobtools_from_live_file_fixtures(self):
        claw, state, _ = self._freetier_tree()
        reports = self.jobs / "digests"
        reports.mkdir()
        report = reports / "digest-20261130-1450.md"
        report.write_text("## One-line for Sarge\nMarkdown summary\n")
        os.utime(report, (self.now - 300, self.now - 300))
        digest = state / "digest.json"
        digest.write_text(json.dumps({"last": self.now - 240, "line": "State summary Bearer ghp_FAKE123456789ABCDE"}))
        os.utime(digest, (self.now - 240, self.now - 240))
        daemon = claw / "daemon.pid"
        daemon.write_text("123\n")
        os.utime(daemon, (self.now - 900, self.now - 900))
        jobtools = self.home / ".local/bin"
        jobtools.mkdir(parents=True)
        (jobtools / "wakegate.py").touch()
        os.utime(jobtools / "wakegate.py", (self.now - 120, self.now - 120))
        (jobtools / "pregate.py").touch()
        os.utime(jobtools / "pregate.py", (self.now - 180, self.now - 180))
        with mock.patch.object(collect.locks, "pid_alive", side_effect=lambda pid: pid == 123):
            ft = collect.collect_board(self.config(), now=self.now)["freetier"]
        self.assertEqual(ft["digest"]["at"], collect._iso(self.now - 240))
        self.assertIn("State summary", ft["digest"]["line"])
        self.assertNotIn("FAKE123456789ABCDE", ft["digest"]["line"])
        self.assertEqual(ft["daemon"], {"alive": True, "pid_alive": True, "since": collect._iso(self.now - 900)})
        self.assertEqual(ft["jobtools"], {"wakegate": {"present": True, "age_s": 120},
                                          "pregate": {"present": True, "age_s": 180},
                                          "poll_precheck": {"present": False, "age_s": None}})
        os.utime(report, (self.now - 60, self.now - 60))
        ft = collect.collect_board(self.config(), now=self.now)["freetier"]
        self.assertEqual(ft["digest"]["line"], "Markdown summary")
        self.assertIs(ft["daemon"]["pid_alive"], False)
        daemon.unlink()
        digest.write_text(json.dumps({"last": self.now}))
        os.utime(digest, (self.now, self.now))
        ft = collect.collect_board(self.config(), now=self.now)["freetier"]
        self.assertEqual(ft["digest"], {"at": collect._iso(self.now), "line": None})
        self.assertEqual(ft["daemon"], {"alive": None, "pid_alive": None, "since": None})

    def test_freetier_call_error_omits_key(self):
        self.fixture()
        with mock.patch("tools.workboard.freetier.build_freetier", side_effect=RuntimeError("boom")), \
             mock.patch("sys.stderr", new=io.StringIO()) as stderr:
            board = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("freetier", board)
        self.assertEqual(board["schema"], 1)
        self.assertIn("freetier skipped", stderr.getvalue())
        self.assertTrue(any(item["id"] == "demo" for item in board["items"]))

    def test_freetier_secret_symlink_is_not_opened(self):
        secret = self.home / ".secrets" / "lanes.json"
        secret.parent.mkdir(parents=True)
        secret.write_text(json.dumps({
            "lanes": [{"lane": "hidden-lane", "model": "secret-model", "provider": "nvidia", "family": "x"}],
        }))
        openclaw = self.home / ".openclaw" / "queue.json"
        openclaw.parent.mkdir(parents=True)
        openclaw.write_text(json.dumps({
            "jobs": [{"id": "openclaw-secret-job", "state": "paid_wait"}],
        }))
        env = self.home / ".env"
        env.write_text(json.dumps({"ENV-SECRET-TOKEN": 9999999999}))
        claw, state, _digests = self._freetier_tree()
        (claw / "lanes.json").symlink_to(secret)
        (claw / "queue.json").symlink_to(openclaw)
        (state / "cooldown.json").symlink_to(env)
        board = collect.collect_board(self.config(), now=self.now)
        blob = json.dumps(board)
        self.assertNotIn("hidden-lane", blob)
        self.assertNotIn("secret-model", blob)
        self.assertNotIn("openclaw-secret-job", blob)
        self.assertNotIn("ENV-SECRET-TOKEN", blob)
        self.assertEqual(board["freetier"]["lanes"], [])
        self.assertEqual(board["freetier"]["escalations"], [])
        self.assertEqual(board["freetier"]["cooldowns"], [])
        self.assertNotIn("grades", board)


def _pt_when(now, offset_s=60):
    return datetime.fromtimestamp(now - offset_s, collect.PT).strftime("%Y-%m-%d %H:%M:%S PT")


class TuHookTest(unittest.TestCase):
    """ALF-28 collector hooks. These call collect_board; they do not grep source.

    The fixture harness is reused without subclassing CollectorTest, so the
    existing collector tests are not collected twice.
    """

    setUp = CollectorTest.setUp
    tearDown = CollectorTest.tearDown
    config = CollectorTest.config
    fixture = CollectorTest.fixture
    _freetier_tree = CollectorTest._freetier_tree

    def test_hooks_read_routes_grades_holds_reasons_and_cost(self):
        self.fixture()
        claw, _state, _digests = self._freetier_tree()
        (claw / "lanes.json").write_text(json.dumps({
            "lanes": [{
                "lane": "glm53", "model": "example/glm", "provider": "nvidia", "enabled": True,
            }],
        }))
        grade_ts = datetime.fromtimestamp(self.now - 60, collect.PT).strftime("%Y-%m-%d %H:%M:%S")
        (self.jobs / "freetier-grades.csv").write_text(
            "ts,job,step,lane,model,provider,family,attempt,outcome,reason\n"
            "%s,demo,build,glm53,example/glm,nvidia,glm,1,built,\n" % grade_ts
        )
        (claw / "queue.json").write_text(json.dumps({"jobs": [{
            "id": "alf28-merge-1", "state": "hold_ready", "title": "Ready one",
            "gate_verdict": "pass", "repo": "nc-tower",
        }]}))
        launcher = self.jobs / "queue"
        launcher.mkdir(exist_ok=True)
        (launcher / "queue.json").write_text(json.dumps({"jobs": [
            {"id": "alf28-merge-2", "state": "held", "title": "Still held"},
        ]}))
        notify = self.jobs / "notify"
        notify.mkdir()
        name = "rev-demo-cc"
        when = _pt_when(self.now)
        (notify / (name + ".md")).write_text(
            "# %s finished (cc)\n- When: %s\n- Status: ok\n- CLI cost: $5.28\n"
            "- Note: sk-SECRETKEY12345678\n" % (name, when)
        )
        board = collect.collect_board(self.config(), now=self.now)
        ids = [row["id"] for row in board["routes"]]
        self.assertEqual(ids[:3], ["supergrok", "cursor", "claude"])
        self.assertIn("nvidia", ids)
        grades = {row["id"]: row for row in board["grades"]}
        self.assertIn("glm53", grades)
        self.assertTrue(grades["glm53"]["grade"])
        self.assertIs(grades["glm53"]["disabled"], False)
        batches = board["held_batches"]["batches"]
        held_ids = [job["id"] for batch in batches for job in batch["jobs"]]
        self.assertIn("alf28-merge-1", held_ids)
        self.assertNotIn("alf28-merge-2", held_ids)
        self.assertIn("PT", board["held_batches"]["as_of"])
        causes = [group["cause"] for group in board["reason_groups"]]
        self.assertIn("rate_limit", causes)
        self.assertEqual(board["cli_cost"]["label"], "CLI-reported, not cash")
        self.assertAlmostEqual(board["cli_cost"]["routes"]["claude"]["today"]["cost"], 5.28)
        blob = json.dumps(board)
        self.assertNotIn("SECRETKEY12345678", blob)
        self.assertNotIn("sk-", blob)
        claude = next(row for row in board["routes"] if row["id"] == "claude")
        self.assertIn("5.28", claude["cost_text"])
        self.assertIn("CLI-reported", claude["cost_text"])
        from sidecar.workboard import sanitize_workboard
        again = sanitize_workboard(board)
        self.assertEqual([row["id"] for row in again["routes"]], ids)
        self.assertEqual(again["cli_cost"]["label"], "CLI-reported, not cash")
        self.assertAlmostEqual(again["cli_cost"]["routes"]["claude"]["today"]["cost"], 5.28)
        self.assertIn("glm53", [row["id"] for row in again["grades"]])
        self.assertIn("alf28-merge-1", [job["id"] for batch in again["held_batches"]["batches"] for job in batch["jobs"]])
        self.assertIn("rate_limit", [group["cause"] for group in again["reason_groups"]])

    def test_missing_routes_module_omits_that_key_only(self):
        self.fixture()
        notify = self.jobs / "notify"
        notify.mkdir()
        name = "rev-demo-cc"
        (notify / (name + ".md")).write_text(
            "# %s finished (cc)\n- When: %s\n- Status: ok\n- CLI cost: $1.00\n" % (name, _pt_when(self.now))
        )
        with mock.patch.dict(sys.modules, {"tools.workboard.routes": None}), \
             mock.patch("sys.stderr", new=io.StringIO()) as stderr:
            board = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("routes", board)
        self.assertEqual(board["schema"], 1)
        self.assertIn("reason_groups", board)
        self.assertEqual(board["cli_cost"]["label"], "CLI-reported, not cash")
        self.assertTrue(any(item["id"] == "demo" for item in board["items"]))
        self.assertIn("routes skipped", stderr.getvalue())
        self.assertIn("ImportError", stderr.getvalue())

    def test_routes_error_omits_the_key_and_not_the_message(self):
        self.fixture()
        claw, _state, _digests = self._freetier_tree()
        (claw / "lanes.json").write_text(json.dumps({
            "lanes": [{"lane": "glm53", "model": "m", "provider": "nvidia", "enabled": True}],
        }))
        with mock.patch("tools.workboard.routes.build_routes", side_effect=RuntimeError("boom-secret")), \
             mock.patch("sys.stderr", new=io.StringIO()) as stderr:
            board = collect.collect_board(self.config(), now=self.now)
        text = stderr.getvalue()
        self.assertIn("routes skipped", text)
        self.assertIn("RuntimeError", text)
        self.assertNotIn("boom-secret", text)
        blob = json.dumps(board)
        self.assertNotIn("boom-secret", blob)
        self.assertNotIn("routes", board)
        self.assertEqual(board["schema"], 1)
        self.assertIn("grades", board)
        self.assertIn("reason_groups", board)

    def test_secret_cost_line_is_unknown_not_zero(self):
        notify = self.jobs / "notify"
        notify.mkdir()
        name = "job-cc"
        (notify / (name + ".md")).write_text(
            "# %s finished (cc)\n- When: %s\n- Status: ok\n"
            "- CLI cost: $5.28 token sk-SECRETKEY12345678\n" % (name, _pt_when(self.now))
        )
        board = collect.collect_board(self.config(), now=self.now)
        blob = json.dumps(board)
        self.assertNotIn("SECRETKEY12345678", blob)
        self.assertNotIn("sk-", blob)
        claude = next(row for row in board["routes"] if row["id"] == "claude")
        self.assertNotIn("0.00", claude["cost_text"])
        self.assertNotIn("$", claude["cost_text"])
        rolled = board["cli_cost"]["routes"].get("claude")
        if rolled is not None:
            self.assertEqual(rolled["today"]["costed_runs"], 0)

    def test_unread_sources_are_omitted(self):
        self.fixture()
        board = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("grades", board)
        self.assertNotIn("cli_cost", board)
        self.assertNotIn("held_batches", board)
        free = next(row for row in board["routes"] if row["id"] == "openrouter")
        self.assertEqual(free["state"], "unknown")
        self.assertEqual(free["used_text"], "unknown")
        self.assertEqual(free["limit_text"], "unknown")
        paid = next(row for row in board["routes"] if row["id"] == "supergrok")
        self.assertEqual(paid["used_text"], "0")
        self.assertEqual(paid["limit_text"], "unknown")
        self.assertNotEqual(paid["limit_text"], "3")

    def test_held_state_is_not_hold_ready(self):
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "queue.json").write_text(json.dumps({"jobs": [
            {"id": "alf28-merge-2", "state": "held", "title": "Not a hold_ready row"},
        ]}))
        board = collect.collect_board(self.config(), now=self.now)
        self.assertNotIn("held_batches", board)
        held = next(item for item in board["items"] if item["id"] == "alf28-merge-2")
        self.assertEqual(held["stage"], "held")
        self.assertNotIn("hold_ready", json.dumps(board["routes"]))

    def test_old_lane_day_is_not_counted_as_today(self):
        claw, state, _digests = self._freetier_tree()
        (claw / "lanes.json").write_text(json.dumps({
            "lanes": [{
                "lane": "glm53", "provider": "nvidia", "enabled": True, "max_jobs_per_day": 4,
            }],
        }))
        (state / "lane-day.json").write_text(json.dumps({"2020-01-01": {"glm53": 4}}))
        board = collect.collect_board(self.config(), now=self.now)
        nvidia = next(row for row in board["routes"] if row["id"] == "nvidia")
        self.assertEqual(nvidia["used_text"], "unknown")
        self.assertNotIn("day cap reached", nvidia["reason"])

    def test_cursor_pool_stamp_is_kept(self):
        queue = self.jobs / "queue"
        queue.mkdir()
        (queue / "cursor-pool.json").write_text(json.dumps({
            "pct": 76.5, "as_of_epoch": self.now - 60,
        }))
        board = collect.collect_board(self.config(), now=self.now)
        cursor = next(row for row in board["routes"] if row["id"] == "cursor")
        self.assertFalse(cursor["stale"])
        self.assertNotIn("unknown age", cursor["as_of_text"])
        self.assertIn("PT", cursor["as_of_text"])

    def test_hook_specs_drop_wrong_types(self):
        from sidecar.workboard import sanitize_workboard
        out = sanitize_workboard({
            "schema": 1, "routes": "nope", "grades": {}, "held_batches": [],
            "reason_groups": "x", "cli_cost": [],
        })
        for key in ("routes", "grades", "held_batches", "reason_groups", "cli_cost"):
            self.assertNotIn(key, out)


class CollectorStaleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.ops = self.root / "ops"
        self.jobs = self.home / "claude-jobs"
        self.jobs.mkdir(parents=True)
        self.ops.mkdir()
        self.old_env = os.environ.copy()
        os.environ.update({"HOME": str(self.home), "WORKBOARD_OPS_ROOT": str(self.ops)})
        self.now = datetime(2026, 12, 17, 23, 0).astimezone().timestamp()
        self.pids = mock.patch.object(collect.locks, "pid_alive", return_value=False)
        self.claw = mock.patch.object(collect.locks, "running_claw_jobs", return_value=[])
        self.pids.start()
        self.claw.start()

    def tearDown(self):
        self.claw.stop()
        self.pids.stop()
        os.environ.clear()
        os.environ.update(self.old_env)
        self.temp.cleanup()

    def test_collector_info_identical_is_not_stale(self):
        repo_wb = self.root / "repo" / "tools" / "workboard"
        repo_wb.mkdir(parents=True)
        repo_copy = repo_wb / "collect.py"
        installed_copy = self.root / "installed" / "workboard-collect"
        installed_copy.parent.mkdir(parents=True)
        body = b"#!/usr/bin/env python3\n# same collector\n"
        repo_copy.write_bytes(body)
        installed_copy.write_bytes(body)
        os.environ["PYTHONPATH"] = f"{repo_wb}{os.pathsep}{self.root / 'repo'}"
        with mock.patch.object(collect, "__file__", str(installed_copy)):
            board = collect.collect_board(collect.Config.from_env(), now=self.now)
        info = board["collector"]
        self.assertIsInstance(info, dict)
        self.assertEqual(info["version"], collect.VERSION)
        self.assertIs(info["stale"], False)
        self.assertEqual(len(info["running_sha256"]), 64)
        self.assertEqual(info["running_sha256"], info["repo_sha256"])

    def test_collector_info_differs_from_repo_is_stale(self):
        repo_wb = self.root / "repo" / "tools" / "workboard"
        repo_wb.mkdir(parents=True)
        repo_copy = repo_wb / "collect.py"
        installed_copy = self.root / "installed" / "workboard-collect"
        installed_copy.parent.mkdir(parents=True)
        repo_copy.write_bytes(b"#!/usr/bin/env python3\n# newer repo collector\n")
        installed_copy.write_bytes(b"#!/usr/bin/env python3\n# older installed collector\n")
        os.environ["PYTHONPATH"] = f"{repo_wb}{os.pathsep}{self.root / 'repo'}"
        with mock.patch.object(collect, "__file__", str(installed_copy)):
            board = collect.collect_board(collect.Config.from_env(), now=self.now)
        info = board["collector"]
        self.assertIsInstance(info, dict)
        self.assertIs(info["stale"], True)
        self.assertEqual(len(info["running_sha256"]), 64)
        self.assertEqual(len(info["repo_sha256"]), 64)
        self.assertNotEqual(info["running_sha256"], info["repo_sha256"])

    def test_collector_info_unreadable_repo_is_null_never_false(self):
        installed_copy = self.root / "installed" / "workboard-collect"
        installed_copy.parent.mkdir(parents=True)
        installed_copy.write_bytes(b"#!/usr/bin/env python3\n# installed collector\n")
        missing_dir = self.root / "missing-repo" / "tools" / "workboard"
        os.environ["PYTHONPATH"] = str(missing_dir)
        with mock.patch.object(collect, "__file__", str(installed_copy)), \
             mock.patch.object(collect.dispatch_snapshot, "__file__", str(missing_dir / "dispatch_snapshot.py")):
            board = collect.collect_board(collect.Config.from_env(), now=self.now)
        info = board["collector"]
        self.assertIsInstance(info, dict)
        self.assertIsNone(info["stale"])
        self.assertIsNone(info["repo_sha256"])
        self.assertEqual(len(info["running_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
