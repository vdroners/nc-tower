"""Stack authorization tests using disposable files and an inert Docker runner."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import app

FIXTURE_ID = "f" * 64


class StackAuthorizationTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        self.root = Path(scratch).resolve()
        self.pinned = self.root / "compose.yaml"
        self.other = self.root / "compose" / "compose.extra.yaml"
        self.other.parent.mkdir()
        for path in (self.pinned, self.other):
            path.write_text("services:\n  fixture:\n    image: fixture\n", encoding="utf-8")

        self.enterContext(mock.patch.object(app, "COMPOSE_FILES", [str(self.pinned)], create=True))
        self.enterContext(mock.patch.object(app, "audit"))
        self.enterContext(mock.patch.object(app, "_docker_bin", return_value="/fixture/docker"))
        self.run_docker = self.enterContext(mock.patch.object(
            app, "_run", return_value={"exit": 0, "stdout": "", "stderr": ""}
        ))

    def test_stack_action_rejects_unpinned_file(self):
        result = app.job_start("stack-action", {"action": "up", "file": str(self.other)})
        self.assertEqual(result.get("error"), "forbidden_or_missing_file")
        self.assertEqual(result.get("http"), 403)
        self.run_docker.assert_not_called()

    def test_stack_action_uses_pinned_file(self):
        argv, error = app._job_argv(
            "stack-action", {"action": "restart", "file": str(self.pinned), "service": "fixture"}
        )
        self.assertIsNone(error)
        self.assertEqual(argv, ["/fixture/docker", "compose", "-f", str(self.pinned), "restart", "fixture"])

    def test_detached_job_rejects_unpinned_file_before_creating_state(self):
        job_dir = self.root / "jobs"
        with (
            mock.patch.object(app, "JOBS_DIR", job_dir),
            mock.patch.object(app, "_nsenter_bin", return_value=None) as nsenter,
        ):
            result = app.job_start("stack-action", {"action": "pull", "file": str(self.other)})
        self.assertEqual(result, {"ok": False, "error": "forbidden_or_missing_file", "http": 403})
        nsenter.assert_not_called()
        self.assertFalse(job_dir.exists())
        self.run_docker.assert_not_called()

    def test_detached_job_builds_argv_for_pinned_file(self):
        argv, error = app._job_argv("stack-action", {"action": "pull", "file": str(self.pinned)})
        self.assertIsNone(error)
        self.assertEqual(argv, ["/fixture/docker", "compose", "-f", str(self.pinned), "pull"])

    def test_recreate_checks_pin_before_pull_or_reconstruction(self):
        with (
            mock.patch.object(app, "_name_allowed", return_value=True),
            mock.patch.object(app, "_image_allowed", return_value=True),
            mock.patch.object(app, "_inspect_container_raw", return_value=(self.inspect(self.other), None)),
        ):
            result = app.container_recreate("fixture", pull=True)
        self.assertEqual(result.get("error"), "forbidden_or_missing_file")
        self.assertEqual(result.get("http"), 403)
        self.run_docker.assert_not_called()

    def test_recreate_with_incomplete_compose_metadata_is_refused(self):
        inspect = self.inspect(self.pinned)
        del inspect["Config"]["Labels"]["com.docker.compose.project.config_files"]
        with (
            mock.patch.object(app, "_name_allowed", return_value=True),
            mock.patch.object(app, "_inspect_container_raw", return_value=(inspect, None)),
        ):
            result = app.container_recreate("fixture")
        self.assertEqual(result.get("error"), "compose_metadata_incomplete")
        self.assertEqual(result.get("http"), 403)
        self.run_docker.assert_not_called()

    def test_recreate_without_compose_metadata_keeps_container_path(self):
        inspect = {"Id": FIXTURE_ID, "Config": {"Image": "fixture"}}
        with (
            mock.patch.object(app, "_name_allowed", return_value=True),
            mock.patch.object(app, "_inspect_container_raw", return_value=(inspect, None)),
            mock.patch.object(app, "_replacement_running", return_value=None),
        ):
            result = app.container_recreate("fixture")
        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "reconstructed")
        # P-TWR-RECREATE: the previous container is renamed aside, never
        # removed before the replacement runs (was stop, rm, run).
        self.assertEqual(
            [call.args[0][1] for call in self.run_docker.call_args_list], ["stop", "rename", "run", "rm"])

    def test_recreate_uses_pinned_file_and_service(self):
        with (
            mock.patch.object(app, "_name_allowed", return_value=True),
            mock.patch.object(app, "_inspect_container_raw", return_value=(self.inspect(self.pinned), None)),
            mock.patch.object(app, "_replacement_running", return_value=None),
        ):
            result = app.container_recreate("fixture")
        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "compose")
        # P-TWR-RECREATE: the labelled project and --no-deps (trap 61).
        self.run_docker.assert_called_once_with(
            ["/fixture/docker", "compose", "-p", "fixture", "-f", str(self.pinned),
             "up", "-d", "--force-recreate", "--no-deps", "fixture"],
            timeout=240,
        )

    def test_inventory_offers_only_pinned_files(self):
        with mock.patch.object(app, "_running_compose_projects", return_value=set()):
            rows = app.stacks()["stacks"]
        self.assertEqual([Path(row["file"]).relative_to(self.root) for row in rows], [Path("compose.yaml")])
        self.assertEqual(rows[0]["services"], ["fixture"])

    def test_absent_pins_disable_actions_and_inventory(self):
        with mock.patch.object(app, "COMPOSE_FILES", []):
            result = app.job_start("stack-action", {"action": "up", "file": str(self.pinned)})
            self.assertEqual(result.get("error"), "forbidden_or_missing_file")
            with mock.patch.object(app, "_running_compose_projects", return_value=set()):
                self.assertEqual(app.stacks()["stacks"], [])
        self.run_docker.assert_not_called()

    def test_missing_directory_and_symlink_pins_are_refused(self):
        self.pinned.unlink()
        for setup in (lambda: None, self.pinned.mkdir):
            setup()
            with self.subTest(exists=self.pinned.exists()):
                result = app.job_start("stack-action", {"action": "up", "file": str(self.pinned)})
                self.assertEqual(result.get("error"), "forbidden_or_missing_file")
        self.pinned.rmdir()
        self.pinned.symlink_to(self.other)
        result = app.job_start("stack-action", {"action": "up", "file": str(self.pinned)})
        self.assertEqual(result.get("error"), "forbidden_or_missing_file")
        self.run_docker.assert_not_called()

    @staticmethod
    def inspect(path):
        return {"Id": FIXTURE_ID, "Config": {"Image": "fixture", "Labels": {
            "com.docker.compose.project": "fixture",
            "com.docker.compose.service": "fixture",
            "com.docker.compose.project.config_files": str(path),
        }}}


class ComposeManifestWiringTests(unittest.TestCase):
    """The shipped manifests must pass the documented pin variable through."""

    def test_manifests_interpolate_compose_files(self):
        for name in ("docker-compose.yml", "docker-compose.lab.yml"):
            text = (Path(__file__).parent / name).read_text()
            self.assertIn(
                "NC_TOWER_COMPOSE_FILES: ${NC_TOWER_COMPOSE_FILES:-}", text, name)
            self.assertNotIn("NC_TOWER_COMPOSE_DIRS", text, name)
