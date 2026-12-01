"""Host runner for the workboard command queue.

Synthetic fixtures only. Launchers, workstage, kill, and the armed probe are
injected. Nothing here talks to systemd, the gateway, or a real jobs directory.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import runner


EXPECTED_VERBS = frozenset({
    "ack_problem",
    "fu_queue_pause",
    "fu_queue_resume",
    "reorder_queue",
    "mark_grade",
    "answer_needs_sarge",
    "stop_job",
    "requeue_findings",
    "move_builder",
    "approve_deploy",
})

FORBIDDEN_VERBS = frozenset({
    "merge",
    "push",
    "deploy",
    "skip_gate",
    "gate_skip",
    "launch_opus",
    "opus",
    "restart",
    "read_secret",
    "gcs_sitl",
    "gateway",
    "sign",
    "aircraft",
    "shell",
})


def _uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


class RunnerTest(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp_obj.name)
        self.jobs = self.tmp / "jobs"
        self.commands = self.tmp / "commands"
        self.board_path = self.tmp / "workboard.json"
        self.reviews = self.tmp / "reviews"
        self.grades = self.tmp / "grades"
        self.merged = self.tmp / "merged"
        self.proc = self.tmp / "proc"
        for path in (self.jobs, self.commands / "pending", self.reviews, self.grades, self.merged, self.proc):
            path.mkdir(parents=True)
        self.launches = []
        self.argvs = []
        self.kills = []
        self.armed_calls = []
        self.live_pids = set()
        self.armed_result = (True, "ok")
        self._seq = 0
        root = self.tmp
        self.cfg = runner.Config(
            commands_dir=self.commands,
            board_path=self.board_path,
            jobs_dir=self.jobs,
            audit_log=self.jobs / "workboard-audit.log",
            kill_switch=self.jobs / ".workboard-controls.off",
            fu_stop=self.jobs / ".fu-queue.stop",
            fu_lock=self.jobs / ".fu-queue.lock",
            queue_dir=self.jobs / "queue",
            needs_sarge=self.jobs / "needs-sarge.jsonl",
            needs_lock=self.jobs / ".needs-sarge.lock",
            answers_log=self.jobs / "sarge-answers.log",
            acks_path=self.jobs / "workboard-acks.json",
            approvals_log=self.jobs / "workboard-approvals.log",
            workstage=str(root / "workstage"),
            fu_runner=str(root / "fu-queue-run"),
            systemd_run="systemd-run",
            reviews_dir=self.reviews,
            grades_dir=self.grades,
            merged_dir=self.merged,
            proc_root=self.proc,
            launcher=self._launch,
            argv_runner=self._argv,
            kill=self._kill,
            alive=self._alive,
            armed_check=self._armed,
            now=lambda: 1700000000.0,
        )
        self.holder = None
        self._release = self.jobs / "holder-release"

    def tearDown(self):
        self._stop_holder()
        self._tmp_obj.cleanup()

    def _launch(self, argv):
        if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
            raise AssertionError("launcher got a non-list argv")
        self.launches.append(list(argv))
        return 5151

    def _argv(self, argv):
        if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
            raise AssertionError("argv_runner got a non-list argv")
        self.argvs.append(list(argv))
        return 0

    def _kill(self, pid, sig):
        self.kills.append((pid, sig))

    def _alive(self, pid):
        return pid in self.live_pids

    def _armed(self, cfg):
        self.armed_calls.append(cfg)
        return self.armed_result

    def record(self, verb, args, **extra):
        body = {
            "verb": verb,
            "args": args,
            "user": extra.pop("user", "sarge"),
            "idempotency_key": extra.pop("idempotency_key", "key-1"),
            "confirm_text": extra.pop("confirm_text", ""),
            "reason": extra.pop("reason", None),
            "note": extra.pop("note", None),
            "requested_at": extra.pop("requested_at", "2026-11-30T18:00:00Z"),
        }
        body.update(extra)
        return body

    def plant(self, record, n=None):
        self._seq += 1
        name = _uid(n if n is not None else self._seq)
        path = self.commands / "pending" / f"{name}.json"
        path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
        return name

    def write_board(self, items=None, queues=None, needs=None):
        payload = {
            "schema": 1,
            "generated_at": "2026-11-30T18:00:00Z",
            "items": items if items is not None else [
                {
                    "id": "wb-item",
                    "builder": "grok",
                    "queue": "fu",
                    "branch": "feat/wb-item",
                    "title": "Work item",
                }
            ],
            "queues": queues if queues is not None else [
                {
                    "id": "fu",
                    "paused": False,
                    "rows": [
                        {"id": "row-a", "state": "queued", "item": "wb-item", "builder": "grok"},
                        {"id": "row-c", "state": "held", "item": "wb-item", "builder": "grok"},
                        {"id": "row-b", "state": "STARTED", "item": "wb-item", "builder": "grok"},
                    ],
                }
            ],
            "needs_sarge": needs if needs is not None else [
                {"id": "q-sarge", "question": "Ship this build?"}
            ],
        }
        self.board_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    def write_manifest(self, queue, rows):
        self.cfg.queue_dir.mkdir(parents=True, exist_ok=True)
        path = self.cfg.queue_dir / f"{queue}.state.json"
        path.write_text(json.dumps({"queue": queue, "rows": rows}), encoding="utf-8")
        return path

    def default_rows(self):
        return [
            {"id": "row-b", "state": "STARTED", "item": "wb-item", "builder": "grok"},
            {"id": "row-a", "state": "queued", "item": "wb-item", "builder": "grok"},
            {"id": "row-c", "state": "held", "item": "wb-item", "builder": "grok"},
        ]

    def run_one(self, record):
        name = self.plant(record)
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["uuid"], name)
        return name, outcomes[0]

    def done(self, name):
        path = self.commands / "done" / f"{name}.json"
        self.assertTrue(path.is_file(), "done file missing")
        mode = os.stat(path).st_mode & 0o777
        self.assertEqual(mode, 0o600)
        return json.loads(path.read_text(encoding="utf-8"))

    def audit(self):
        self.assertTrue(self.cfg.audit_log.is_file())
        lines = []
        for line in self.cfg.audit_log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                lines.append(json.loads(line))
        return lines

    def plant_proc(self, pid, ppid, comm, argv):
        directory = self.proc / str(pid)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "comm").write_text(comm + "\n", encoding="utf-8")
        (directory / "cmdline").write_bytes(b"\0".join(part.encode("utf-8") for part in argv) + b"\0")
        (directory / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0\n", encoding="utf-8")

    def plant_lock(self, pid, job, slot=1):
        if slot == 1:
            lock = self.jobs / ".lock"
            name = self.jobs / ".lock.name"
        else:
            lock = self.jobs / f".lock.s{slot}"
            name = self.jobs / f".lock.s{slot}.name"
        lock.write_text(f"{pid}\n", encoding="utf-8")
        name.write_text(f"grok:{job}\n", encoding="utf-8")
        self.live_pids.add(pid)

    def _start_holder(self):
        script = self.tmp / "hold_lock.py"
        script.write_text(
            "import os, sys, time, fcntl\n"
            "path, ready, release = sys.argv[1:]\n"
            "fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "with open(ready, 'w', encoding='utf-8') as handle:\n"
            "    handle.write('ready\\n')\n"
            "while not os.path.exists(release):\n"
            "    time.sleep(0.05)\n"
            "fcntl.flock(fd, fcntl.LOCK_UN)\n"
            "os.close(fd)\n",
            encoding="utf-8",
        )
        ready = self.jobs / "holder-ready"
        proc = subprocess.Popen(
            [sys.executable, str(script), str(self.cfg.fu_lock), str(ready), str(self._release)]
        )
        self.holder = proc
        deadline = time.time() + 5
        while time.time() < deadline:
            if ready.is_file():
                return proc
            if proc.poll() is not None:
                self.fail(f"lock holder exited early rc={proc.returncode}")
            time.sleep(0.05)
        self._stop_holder()
        self.fail("lock holder did not acquire the flock")

    def _stop_holder(self):
        proc = self.holder
        self.holder = None
        if proc is None:
            return
        try:
            self._release.write_text("go\n", encoding="utf-8")
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    def test_allowlist_is_the_sidecar_verb_set(self):
        mod = runner.allowlist()
        self.assertEqual(set(mod.verb_names()), set(EXPECTED_VERBS))
        self.assertTrue(FORBIDDEN_VERBS.isdisjoint(set(mod.verb_names())))
        dispatched = set(runner._ACTIONS) | {"stop_job"}
        self.assertEqual(dispatched, set(mod.verb_names()))

    def test_units_are_repo_copies_only(self):
        unit_dir = Path(__file__).resolve().parents[1] / "launcher" / "systemd"
        path_unit = (unit_dir / "workboard-runner.path").read_text(encoding="utf-8")
        service = (unit_dir / "workboard-runner.service").read_text(encoding="utf-8")
        self.assertIn("PathExistsGlob=@WORKBOARD_COMMANDS_DIR@/pending/*.json", path_unit)
        self.assertIn("Type=oneshot", service)
        # User unit: User=/Group= fail with 216/GROUP under systemctl --user.
        self.assertNotRegex(service, r"(?m)^(User|Group)=")
        self.assertIn("ExecStart=/usr/bin/python3 @INSTALL_REPO@/tools/workboard/runner.py", service)
        self.assertIn("WorkingDirectory=@INSTALL_HOME@", service)
        # The committed templates stay placeholders; no raw estate path may
        # survive outside a comment.
        for line in (path_unit + service).splitlines():
            if "/media/4TB" in line:
                self.assertTrue(line.lstrip().startswith("#"), line)
        self.assertNotIn("systemctl", path_unit + service)

    def test_no_shell_true_in_runner(self):
        text = Path(runner.__file__).read_text(encoding="utf-8")
        self.assertNotIn("shell=True", text)
        self.assertNotIn("shell = True", text)
        self.assertNotIn("os.system(", text)
        self.assertIn("shell=False", text)

    def test_kill_switch_refuses_and_writes_audit(self):
        self.write_board()
        self.cfg.kill_switch.write_text("off\n", encoding="utf-8")
        name, outcome = self.run_one(self.record(
            "fu_queue_pause",
            {"queue": "fu"},
            reason="leak sk-FAKEtoken99 end",
        ))
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["reason"], "kill_switch")
        body = self.done(name)
        self.assertFalse(body["ok"])
        self.assertEqual(body["reason"], "kill_switch")
        self.assertFalse(self.cfg.fu_stop.exists())
        self.assertEqual(self.launches, [])
        self.assertEqual(self.kills, [])
        line = self.audit()[0]
        self.assertEqual(line["outcome"], "refused")
        self.assertEqual(line["detail"], "kill_switch")
        raw = self.cfg.audit_log.read_text(encoding="utf-8")
        self.assertNotIn("sk-FAKE", raw)
        self.assertIn("[MASKED]", raw)

    def test_missing_board_refuses(self):
        name, outcome = self.run_one(self.record("fu_queue_pause", {"queue": "fu"}))
        self.assertEqual(outcome["reason"], "board_unavailable")
        self.assertFalse(self.cfg.fu_stop.exists())
        self.assertEqual(self.done(name)["reason"], "board_unavailable")

    def test_stale_board_refuses_unknown_item(self):
        self.write_board()
        name, outcome = self.run_one(self.record(
            "ack_problem",
            {"item": "gone-item"},
            reason="leak sk-FAKEtoken99 end",
        ))
        self.assertEqual(outcome["reason"], "stale_board")
        self.assertFalse(self.cfg.acks_path.exists())
        raw = self.cfg.audit_log.read_text(encoding="utf-8")
        self.assertNotIn("sk-FAKE", raw)
        self.assertIn("[MASKED]", raw)
        self.assertEqual(self.done(name)["ok"], False)

    def test_tampered_verb_and_extra_arg_write_nothing(self):
        self.write_board()
        self.plant(self.record("merge", {"item": "wb-item"}))
        self.plant(self.record("fu_queue_pause", {"queue": "fu", "shell": "rm"}))
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual(len(outcomes), 2)
        reasons = {row["reason"] for row in outcomes}
        self.assertIn("unknown_verb", reasons)
        self.assertTrue(any(str(reason).startswith("extra_arg:") for reason in reasons))
        self.assertFalse(self.cfg.fu_stop.exists())
        self.assertEqual(self.launches, [])

    def test_pause_creates_stop_file_and_does_not_arm_or_launch(self):
        self.write_board()
        name, outcome = self.run_one(self.record("fu_queue_pause", {"queue": "fu"}))
        self.assertTrue(outcome["ok"])
        self.assertTrue(self.cfg.fu_stop.is_file())
        self.assertEqual(self.launches, [])
        self.assertEqual(self.kills, [])
        self.assertEqual(self.armed_calls, [])
        body = self.done(name)
        self.assertTrue(body["ok"])
        self.assertIn("finished_at", body)
        self.assertEqual(self.audit()[0]["outcome"], "ok")
        pending = list((self.commands / "pending").glob("*.json"))
        processing = list((self.commands / "processing").glob("*.json"))
        self.assertEqual(pending, [])
        self.assertEqual(processing, [])

    def test_ack_ok_audit_masks_secret_in_reason(self):
        self.write_board()
        name, outcome = self.run_one(self.record(
            "ack_problem",
            {"item": "wb-item"},
            reason="leak sk-FAKEtoken99 end",
            note="seen",
        ))
        self.assertTrue(outcome["ok"])
        acks = json.loads(self.cfg.acks_path.read_text(encoding="utf-8"))
        self.assertIn("wb-item", acks["acks"])
        self.assertEqual(acks["acks"]["wb-item"]["stage"], "")
        self.assertEqual(acks["acks"]["wb-item"]["attempt"], "")
        raw = self.cfg.audit_log.read_text(encoding="utf-8")
        self.assertNotIn("sk-FAKE", raw)
        self.assertIn("[MASKED]", raw)
        self.assertEqual(self.audit()[0]["outcome"], "ok")
        done_raw = (self.commands / "done" / f"{name}.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-FAKE", done_raw)

    def test_ack_records_stage_and_attempt(self):
        self.write_board(items=[{
            "id": "wb-item",
            "stage": "failed",
            "problem": "failed",
            "attempts": [{"run_id": "run-9", "status": "failed"}],
        }])
        _name, outcome = self.run_one(self.record("ack_problem", {"item": "wb-item"}, note="seen"))
        self.assertTrue(outcome["ok"])
        acks = json.loads(self.cfg.acks_path.read_text(encoding="utf-8"))
        saved = acks["acks"]["wb-item"]
        self.assertEqual(saved["stage"], "failed")
        self.assertEqual(saved["problem"], "failed")
        self.assertEqual(saved["attempt"], "run-9")
        self.assertEqual(saved["note"], "seen")

    def test_resume_refuses_when_a_child_holds_the_flock(self):
        self.write_board()
        self.write_manifest("fu", self.default_rows())
        self.cfg.fu_stop.write_text("paused\n", encoding="utf-8")
        self.plant(self.record("fu_queue_resume", {"queue": "fu"}))
        self._start_holder()
        box = {}

        def _run():
            box["outcomes"] = runner.process_pending(self.cfg)

        thread = threading.Thread(target=_run)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive(), "resume blocked instead of refusing the live lock")
        outcomes = box["outcomes"]
        self.assertEqual(outcomes[0]["reason"], "runner_running")
        self.assertTrue(self.cfg.fu_stop.is_file())
        self.assertEqual(self.launches, [])
        self.assertEqual(self.armed_calls, [])

    def test_resume_with_no_holder_launches_once_and_clears_stop(self):
        self.write_board()
        manifest = self.write_manifest("fu", self.default_rows())
        self.cfg.fu_stop.write_text("paused\n", encoding="utf-8")
        name, outcome = self.run_one(self.record("fu_queue_resume", {"queue": "fu"}))
        self.assertTrue(outcome["ok"])
        self.assertFalse(self.cfg.fu_stop.exists())
        self.assertEqual(len(self.launches), 1)
        ts = datetime.fromtimestamp(1700000000, timezone.utc).strftime("%Y%m%d%H%M%S")
        self.assertEqual(self.launches[0], [
            "systemd-run",
            "--user",
            f"--unit=fu-queue-{ts}",
            self.cfg.fu_runner,
            str(manifest),
        ])
        result = self.done(name)["result"]
        self.assertEqual(result["pid"], 5151)
        self.assertEqual(result["waiting"], 2)
        self.assertEqual(result["first"], "row-a")
        self.assertEqual(self.armed_calls, [])

    def test_resume_restores_stop_file_when_launch_fails(self):
        self.write_board()
        self.write_manifest("fu", self.default_rows())
        self.cfg.fu_stop.write_text("paused\n", encoding="utf-8")

        def boom(argv):
            self.launches.append(list(argv))
            raise RuntimeError("systemd-run failed")

        self.cfg.launcher = boom
        _name, outcome = self.run_one(self.record("fu_queue_resume", {"queue": "fu"}))
        self.assertEqual(outcome["reason"], "launch_failed")
        self.assertTrue(self.cfg.fu_stop.is_file())
        self.assertEqual(len(self.launches), 1)

    def test_reorder_of_started_row_is_refused_and_file_unchanged(self):
        self.write_board()
        path = self.write_manifest("fu", self.default_rows())
        before = path.read_bytes()
        _name, outcome = self.run_one(self.record(
            "reorder_queue",
            {"queue": "fu", "order": ["row-b", "row-a", "row-c"]},
        ))
        self.assertEqual(outcome["reason"], "row_started")
        self.assertEqual(path.read_bytes(), before)

    def test_reorder_waiting_rows_only(self):
        self.write_board()
        path = self.write_manifest("fu", self.default_rows())
        _name, outcome = self.run_one(self.record(
            "reorder_queue",
            {"queue": "fu", "order": ["row-c", "row-a"]},
        ))
        self.assertTrue(outcome["ok"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in payload["rows"]], ["row-b", "row-c", "row-a"])

    def test_mark_grade_uses_list_argv_and_masks_the_note(self):
        self.write_board()
        _name, outcome = self.run_one(self.record(
            "mark_grade",
            {"item": "wb-item", "grade": "A"},
            note="see sk-FAKEtoken99 now",
        ))
        self.assertTrue(outcome["ok"])
        self.assertEqual(len(self.argvs), 1)
        argv = self.argvs[0]
        self.assertEqual(argv[:4], [self.cfg.workstage, "wb-item", "grade", "A"])
        self.assertNotIn("sk-FAKE", argv[-1])
        self.assertIn("[MASKED]", argv[-1])
        self.assertNotIn(" ", "".join(argv[:4]))

    def test_mark_grade_failure_refuses(self):
        self.write_board()
        self.cfg.argv_runner = lambda argv: 1
        _name, outcome = self.run_one(self.record(
            "mark_grade",
            {"item": "wb-item", "grade": "B"},
        ))
        self.assertEqual(outcome["reason"], "workstage_failed")

    def test_first_answer_wins_under_two_threads(self):
        self.write_board()
        barrier = threading.Barrier(2)
        results = []
        gate = threading.Lock()

        def attempt(note, key):
            record = self.record(
                "answer_needs_sarge",
                {"id": "q-sarge"},
                note=note,
                idempotency_key=key,
            )
            try:
                barrier.wait(5)
                result = runner._do_answer(self.cfg, record, {})
                with gate:
                    results.append(("ok", result))
            except runner.Refuse as exc:
                with gate:
                    results.append(("refused", exc.reason))
            except Exception as exc:
                with gate:
                    results.append(("error", type(exc).__name__))

        threads = [
            threading.Thread(target=attempt, args=("ship it", "answer-a")),
            threading.Thread(target=attempt, args=("hold it", "answer-b")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        oks = [row for row in results if row[0] == "ok"]
        refused = [row for row in results if row[0] == "refused"]
        self.assertEqual(oks, [("ok", {"id": "q-sarge", "via": "board"})])
        self.assertEqual(refused, [("refused", "already_answered")])
        lines = [
            json.loads(line)
            for line in self.cfg.needs_sarge.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["via"], "board")
        self.assertIn(lines[0]["answer"], {"ship it", "hold it"})

    def test_second_answer_through_the_queue_is_refused(self):
        self.write_board()
        self.plant(self.record(
            "answer_needs_sarge", {"id": "q-sarge"}, note="first wins", idempotency_key="n1",
        ))
        self.plant(self.record(
            "answer_needs_sarge", {"id": "q-sarge"}, note="second loses", idempotency_key="n2",
        ))
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual([row["ok"] for row in outcomes], [True, False])
        self.assertEqual(outcomes[1]["reason"], "already_answered")

    def _arm_stop(self, item="wb-item", job=None, comm="grok", launcher="grokjob"):
        job = item if job is None else job
        parent = 4242
        child = 4243
        self.plant_lock(parent, job)
        self.plant_proc(parent, 1, launcher, [f"/opt/bin/{launcher}", "--name", job])
        self.plant_proc(child, parent, comm, [comm, "--job", job])
        return parent, child

    def test_stop_refuses_a_lock_owned_by_another_item(self):
        self.write_board()
        self.plant_lock(4242, "other-item")
        _name, outcome = self.run_one(self.record(
            "stop_job",
            {"item": "wb-item"},
            reason="operator stop",
        ))
        self.assertEqual(outcome["reason"], "lock_not_for_item")
        self.assertEqual(self.kills, [])
        self.assertEqual(self.armed_calls, [])

    def test_stop_refuses_when_armed_check_is_unknown_or_times_out(self):
        self.write_board()
        for reason in ("unknown", "timeout"):
            with self.subTest(reason=reason):
                self.kills.clear()
                self.armed_calls.clear()
                self.live_pids.clear()
                self._arm_stop()
                self.armed_result = (False, reason)
                _name, outcome = self.run_one(self.record(
                    "stop_job",
                    {"item": "wb-item"},
                    reason="operator stop",
                    idempotency_key=f"stop-{reason}",
                ))
                self.assertEqual(outcome["reason"], reason)
                self.assertEqual(self.kills, [])
                self.assertEqual(len(self.armed_calls), 1)

    def test_stop_signals_the_builder_child_only(self):
        self.write_board()
        _parent, child = self._arm_stop()
        self.armed_result = (True, "ok")
        _name, outcome = self.run_one(self.record(
            "stop_job",
            {"item": "wb-item"},
            reason="operator stop",
        ))
        self.assertTrue(outcome["ok"])
        self.assertEqual(self.kills, [(child, signal.SIGINT)])
        self.assertNotIn(4242, [pid for pid, _sig in self.kills])

    def test_stop_refuses_cmdline_that_is_not_the_launcher(self):
        self.write_board()
        self.plant_lock(4242, "wb-item")
        self.plant_proc(4242, 1, "bash", ["/bin/bash", "-c", "sleep"])
        self.plant_proc(4243, 4242, "grok", ["grok"])
        _name, outcome = self.run_one(self.record(
            "stop_job",
            {"item": "wb-item"},
            reason="operator stop",
        ))
        self.assertEqual(outcome["reason"], "cmdline_mismatch")
        self.assertEqual(self.kills, [])

    def test_requeue_findings_is_held(self):
        self.write_board()
        review = self.reviews / "wb-item.txt"
        review.write_text("finding one\n", encoding="utf-8")
        _name, outcome = self.run_one(self.record("requeue_findings", {"item": "wb-item"}))
        self.assertTrue(outcome["ok"])
        payload = json.loads((self.cfg.queue_dir / "fu.state.json").read_text(encoding="utf-8"))
        row = payload["rows"][-1]
        self.assertEqual(row["id"], "wb-item-r1")
        self.assertEqual(row["state"], "held")
        self.assertEqual(row["review"], str(review))
        self.assertNotEqual(row["state"], "queued")

    def test_requeue_without_findings_refuses(self):
        self.write_board()
        _name, outcome = self.run_one(self.record("requeue_findings", {"item": "wb-item"}))
        self.assertEqual(outcome["reason"], "no_findings")

    def test_move_builder_refuses_started_and_openclaw_security(self):
        items = [{
            "id": "sec-item",
            "builder": "grok",
            "queue": "fu",
            "type": "security",
            "title": "Security",
        }]
        queues = [{
            "id": "fu",
            "paused": False,
            "rows": [
                {"id": "row-sec", "state": "queued", "item": "sec-item", "builder": "grok", "type": "security"},
                {"id": "row-b", "state": "STARTED", "item": "sec-item", "builder": "grok"},
            ],
        }]
        self.write_board(items=items, queues=queues)
        path = self.write_manifest("fu", queues[0]["rows"])
        before = path.read_bytes()
        self.plant(self.record(
            "move_builder",
            {"row": "row-b", "builder": "cursor"},
            idempotency_key="move-started",
        ))
        self.plant(self.record(
            "move_builder",
            {"row": "row-sec", "builder": "openclaw"},
            idempotency_key="move-sec",
        ))
        outcomes = runner.process_pending(self.cfg)
        self.assertEqual(outcomes[0]["reason"], "row_started")
        self.assertEqual(outcomes[1]["reason"], "security_row")
        self.assertEqual(path.read_bytes(), before)

    def test_move_builder_queued_row_drops_opus_model(self):
        self.write_board()
        rows = [{
            "id": "row-a",
            "state": "queued",
            "item": "wb-item",
            "builder": "cursor",
            "model": "claude-opus-x",
        }]
        path = self.write_manifest("fu", rows)
        _name, outcome = self.run_one(self.record(
            "move_builder",
            {"row": "row-a", "builder": "grok"},
        ))
        self.assertTrue(outcome["ok"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["rows"][0]["builder"], "grok")
        self.assertNotIn("model", payload["rows"][0])

    def test_approve_deploy_refuses_unknown_and_timeout(self):
        self.write_board()
        (self.reviews / "wb-item.txt").write_text("VERDICT: PASS\n", encoding="utf-8")
        (self.merged / "wb-item.merged").write_text("merged\n", encoding="utf-8")
        for reason in ("unknown", "timeout"):
            with self.subTest(reason=reason):
                self.armed_result = (False, reason)
                _name, outcome = self.run_one(self.record(
                    "approve_deploy",
                    {"item": "wb-item", "version": "5.0.97"},
                    confirm_text="DEPLOY 5.0.97",
                    idempotency_key=f"dep-{reason}",
                ))
                self.assertEqual(outcome["reason"], reason)
                self.assertFalse(self.cfg.approvals_log.exists())

    def test_approve_deploy_without_pass_or_merged_refuses(self):
        self.write_board()
        self.armed_result = (True, "ok")
        _name, outcome = self.run_one(self.record(
            "approve_deploy",
            {"item": "wb-item", "version": "5.0.97"},
            confirm_text="DEPLOY 5.0.97",
            idempotency_key="dep-none",
        ))
        self.assertEqual(outcome["reason"], "verdict_not_pass")
        (self.reviews / "wb-item.txt").write_text("VERDICT: FAIL\n", encoding="utf-8")
        _name, outcome = self.run_one(self.record(
            "approve_deploy",
            {"item": "wb-item", "version": "5.0.97"},
            confirm_text="DEPLOY 5.0.97",
            idempotency_key="dep-fail",
        ))
        self.assertEqual(outcome["reason"], "verdict_not_pass")
        (self.reviews / "wb-item.txt").write_text("VERDICT: PASS WITH NOTES\n", encoding="utf-8")
        _name, outcome = self.run_one(self.record(
            "approve_deploy",
            {"item": "wb-item", "version": "5.0.97"},
            confirm_text="DEPLOY 5.0.97",
            idempotency_key="dep-nomerge",
        ))
        self.assertEqual(outcome["reason"], "not_merged")
        self.assertFalse(self.cfg.approvals_log.exists())

    def test_approve_deploy_accepts_slash_merged_marker(self):
        self.write_board(items=[{
            "id": "item",
            "builder": "grok",
            "branch": "feat/item",
            "title": "Slash marker",
        }])
        self.armed_result = (True, "ok")
        (self.reviews / "item.txt").write_text("VERDICT: PASS\n", encoding="utf-8")
        (self.merged / "feat__item.merged").write_text("merged\n", encoding="utf-8")
        _name, outcome = self.run_one(self.record(
            "approve_deploy",
            {"item": "item", "version": "1.2.3"},
            confirm_text="DEPLOY 1.2.3",
        ))
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(outcome["result"]["approved"])

    def test_approve_deploy_records_approval_and_does_not_deploy(self):
        self.write_board()
        self.armed_result = (True, "ok")
        (self.reviews / "wb-item.txt").write_text("note\nVERDICT: PASS WITH NOTES\n", encoding="utf-8")
        (self.merged / "wb-item.merged").write_text("merged\n", encoding="utf-8")
        _name, outcome = self.run_one(self.record(
            "approve_deploy",
            {"item": "wb-item", "version": "5.0.97"},
            confirm_text="DEPLOY 5.0.97",
        ))
        self.assertTrue(outcome["ok"])
        self.assertTrue(outcome["result"]["approved"])
        line = self.cfg.approvals_log.read_text(encoding="utf-8").strip()
        self.assertTrue(line.startswith("approved-deploy wb-item 5.0.97 sarge "))
        self.assertEqual(self.launches, [])
        self.assertEqual(self.argvs, [])
        self.assertEqual(self.kills, [])

    def test_main_one_pass_exits_zero(self):
        keys = [
            "WORKBOARD_COMMANDS_DIR",
            "WORKBOARD_JOBS_DIR",
            "WORKBOARD_BOARD_PATH",
            "WORKBOARD_AUDIT_LOG",
        ]
        saved = {key: os.environ.get(key) for key in keys}
        try:
            os.environ["WORKBOARD_COMMANDS_DIR"] = str(self.commands)
            os.environ["WORKBOARD_JOBS_DIR"] = str(self.jobs)
            os.environ["WORKBOARD_BOARD_PATH"] = str(self.board_path)
            os.environ["WORKBOARD_AUDIT_LOG"] = str(self.jobs / "workboard-audit.log")
            self.assertEqual(runner.main([]), 0)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_done_file_uuid_shape(self):
        self.write_board()
        name, _outcome = self.run_one(self.record("ack_problem", {"item": "wb-item"}))
        self.assertIsNotNone(uuid.UUID(name))
        self.assertEqual(uuid.UUID(name).version, 4)


if __name__ == "__main__":
    unittest.main()
