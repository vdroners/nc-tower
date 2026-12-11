"""Long Ops POSTs submit host jobs and expose their disk-backed status."""

import io
import json
import shlex
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import app


class OpsJobsTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp)
        self.compose = self.root / "compose.yaml"
        self.compose.write_text("services: {}\n")
        self.backup = self.root / "bin" / "backup.sh"
        self.backup.parent.mkdir()
        self.backup.write_text("#!/bin/bash\n")
        self.jobs = self.root / "jobs"
        self.enterContext(patch.multiple(
            app, TOKEN="fixture-ops-token", JOBS_DIR=self.jobs, OPS_ROOT=self.root,
            COMPOSE_FILES=[str(self.compose)], IMAGE_PULL_ALLOW=["fixture/*"], BACKUP_SCRIPT=str(self.backup),
        ))
        self.enterContext(patch.dict("os.environ", {"HOST_JOBS_DIR": "/srv/fixture/jobs"}))
        self.enterContext(patch.object(app, "audit"))
        self.enterContext(patch.object(app, "_nsenter_bin", return_value="/usr/bin/nsenter"))
        self.enterContext(patch.object(app, "_docker_bin", return_value="/usr/bin/docker"))
        self.run = self.enterContext(patch.object(app, "_run", return_value={
            "exit": 0, "stdout": "", "stderr": "",
        }))

    def request(self, method, path, body=None, authorized=True):
        """Drive the real handler without a socket or host subprocess."""
        handler = object.__new__(app.Handler)
        handler.path = path
        raw = json.dumps(body or {}).encode()
        handler.headers = {"Content-Length": str(len(raw))}
        if authorized:
            handler.headers["X-Ops-Token"] = "fixture-ops-token"
        handler.rfile = io.BytesIO(raw)
        handler._send = Mock()
        getattr(handler, f"do_{method}")()
        return handler._send.call_args.args

    def test_legacy_ops_paths_accept_immediately_and_persist_results(self):
        cases = [
            ("/stacks/rebuild", {"file": str(self.compose)}, "stack-action",
             ["/usr/bin/docker", "compose", "-f", str(self.compose), "up", "-d", "--build"], 0),
            ("/docker/images/pull", {"image": "fixture/widget:1"}, "image-pull",
             ["/usr/bin/docker", "pull", "fixture/widget:1"], 5),
            ("/ops/backup/run", {}, "backup", ["/bin/bash", "/srv/fixture/bin/backup.sh"], 0),
        ]
        for path, body, kind, command, exit_code in cases:
            with self.subTest(kind=kind):
                self.run.reset_mock()
                code, started = self.request("POST", path, body)
                self.assertEqual(code, 202, started)
                self.assertEqual((started["ok"], started["kind"], started["status"]), (True, kind, "running"))
                job_id = started["id"]
                self.run.assert_called_once()
                launch = self.run.call_args.args[0]
                self.assertIn("/usr/bin/systemd-run", launch)
                self.assertTrue(launch[-1].startswith(shlex.join(command) + " >"))
                self.assertEqual(self.request("GET", f"/jobs/{job_id}")[1]["status"], "running")
                (self.jobs / f"{job_id}.log").write_text("fixture output")
                (self.jobs / f"{job_id}.rc").write_text(str(exit_code))
                code, status = self.request("GET", f"/jobs/{job_id}")
                self.assertEqual(code, 200)
                self.assertEqual(status["status"], "failed" if exit_code else "done")
                self.assertEqual((status["exit"], status["log"]), (exit_code, "fixture output"))
                jobs = self.request("GET", "/jobs")[1]["jobs"]
                self.assertIn(job_id, [job["id"] for job in jobs])

    def test_backup_wrapper_records_fixture_process_exit(self):
        # Run only the generated inner shell against our temporary fixture.
        self.backup.write_text("#!/bin/bash\nprintf 'fixture output'\nexit 7\n")
        with patch.dict("os.environ", {"HOST_JOBS_DIR": str(self.jobs)}):
            code, started = self.request("POST", "/ops/backup/run")
        self.assertEqual(code, 202, started)
        launch = self.run.call_args.args[0]
        self.assertEqual(launch[-3:-1], ["/bin/sh", "-c"])
        self.assertTrue(launch[-1].startswith(shlex.join(["/bin/bash", str(self.backup)]) + " >"))
        subprocess.run(launch[-3:], check=True, timeout=3)
        job_id = started["id"]
        result = self.request("GET", f"/jobs/{job_id}")[1]
        self.assertEqual((result["status"], result["exit"], result["log"]), ("failed", 7, "fixture output"))
        self.assertEqual(self.request("GET", f"/jobs/{job_id}")[1], result)

    def test_rejected_requests_do_not_create_jobs_or_run_commands(self):
        cases = [
            ("/stacks/up", {"file": "/outside/compose.yaml"}, True, 403),
            ("/stacks/up", {"file": str(self.compose), "service": "--bad"}, True, 400),
            ("/docker/images/pull", {"image": "forbidden/widget:1"}, True, 403),
            ("/ops/backup/run", {}, False, 401),
        ]
        for path, body, authorized, expected in cases:
            with self.subTest(path=path, body=body):
                self.assertEqual(self.request("POST", path, body, authorized)[0], expected)
        self.assertFalse(self.jobs.exists())
        self.run.assert_not_called()

    def test_launch_failure_remains_visible_by_id(self):
        self.run.return_value = {"exit": 1, "stdout": "", "stderr": "fixture launch failure"}
        code, response = self.request("POST", "/docker/images/pull", {"image": "fixture/widget:1"})
        self.assertEqual(code, 500)
        self.assertEqual(response["error"], "systemd_run_failed")
        self.assertEqual(self.request("GET", f"/jobs/{response['id']}")[1]["status"], "failed")
