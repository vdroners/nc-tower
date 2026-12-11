"""Container recreate must never leave the host without the working container.

P-TWR-RECREATE (ALF-51 Tower F5). An inert in-memory Docker stands in for the
daemon: it tracks containers by id and name, so the tests can assert what is
left running after each failure, not just which argv was sent.
"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import app

NAME = "fixture-app"
OLD_ID = "0123456789ab" + "c" * 52


def _ok(stdout: str = "") -> dict:
    return {"exit": 0, "stdout": stdout, "stderr": ""}


def _fail(stderr: str) -> dict:
    return {"exit": 1, "stdout": "", "stderr": stderr}


class FakeDocker:
    """Minimal Docker daemon model: containers keyed by id, each with a name."""

    def __init__(self, labels: dict[str, str] | None = None):
        self.labels = labels or {}
        self.containers: dict[str, dict] = {
            OLD_ID: {"name": NAME, "running": True, "labels": dict(self.labels)},
        }
        self.calls: list[list[str]] = []
        self.fail: set[str] = set()
        self.new_running = True
        self.compose_mode = "ok"
        self._seq = 0

    # -- helpers -------------------------------------------------------
    def find(self, ref: str) -> str | None:
        if ref in self.containers:
            return ref
        for cid, row in self.containers.items():
            if row["name"] == ref or (len(ref) >= 12 and cid.startswith(ref)):
                return cid
        return None

    def _new_id(self) -> str:
        self._seq += 1
        return f"{self._seq:012x}" + "d" * 52

    def running_under_name(self) -> str | None:
        cid = self.find(NAME)
        if cid and self.containers[cid]["running"]:
            return cid
        return None

    def verbs(self) -> list[str]:
        return [" ".join(call[:2]) if call[0] in {"rm", "compose"} else call[0] for call in self.calls]

    # -- docker CLI ----------------------------------------------------
    def __call__(self, argv, timeout=30, **_kwargs):
        args = list(argv[1:])
        self.calls.append(args)
        verb = args[0]
        if verb in self.fail:
            return _fail(f"{verb} failed")
        if verb == "inspect":
            cid = self.find(args[1])
            if cid is None:
                return _fail("No such object")
            row = self.containers[cid]
            return _ok(json.dumps([{
                "Id": cid,
                "Name": "/" + row["name"],
                "State": {"Running": row["running"], "Restarting": False},
                "Config": {"Image": "fixture:1", "Labels": row["labels"]},
                "HostConfig": {},
            }]))
        if verb == "stop":
            cid = self.find(args[1])
            if cid is None:
                return _fail("No such container")
            self.containers[cid]["running"] = False
            return _ok()
        if verb == "start":
            cid = self.find(args[1])
            if cid is None or "start" in self.fail:
                return _fail("start failed")
            self.containers[cid]["running"] = True
            return _ok()
        if verb == "rename":
            cid = self.find(args[1])
            if cid is None or self.find(args[2]) is not None:
                return _fail("rename conflict")
            self.containers[cid]["name"] = args[2]
            return _ok()
        if verb == "rm":
            force = "-f" in args
            cid = self.find(args[-1])
            if cid is None:
                return _fail("No such container")
            if self.containers[cid]["running"] and not force:
                return _fail("container is running")
            del self.containers[cid]
            return _ok()
        if verb == "run":
            name = args[args.index("--name") + 1]
            if self.find(name) is not None:
                return {"exit": 125, "stdout": "", "stderr": "Conflict. The container name is already in use"}
            if "run-create" in self.fail:
                return {"exit": 125, "stdout": "", "stderr": "create failed"}
            cid = self._new_id()
            self.containers[cid] = {"name": name, "running": False, "labels": {}}
            if "run-start" in self.fail:
                return {"exit": 126, "stdout": "", "stderr": "start failed"}
            self.containers[cid]["running"] = self.new_running
            return _ok(cid + "\n")
        if verb == "compose":
            return self._compose()
        if verb == "pull":
            return _ok()
        return _fail(f"unexpected verb {verb}")

    def _compose(self) -> dict:
        old = self.find(NAME)
        mode = self.compose_mode
        if mode == "refuse":
            return _fail("compose config invalid")
        if mode == "create_fail_modern":
            # Compose >= 2.20 creates the new container first; old stays up.
            return _fail("create failed")
        if mode == "create_fail_legacy":
            # Older Compose v2: stop old, rename it aside, then create fails.
            self.containers[old]["running"] = False
            self.containers[old]["name"] = f"{old[:12]}_{NAME}"
            return _fail("create failed")
        # Modern recreate: create under tmp, stop + remove old, rename, start.
        cid = self._new_id()
        self.containers[cid] = {"name": f"{old[:12]}_{NAME}x", "running": False, "labels": dict(self.labels)}
        del self.containers[old]
        self.containers[cid]["name"] = NAME
        if mode == "start_fail":
            return _fail("start failed")
        self.containers[cid]["running"] = mode != "exit0_not_running"
        return _ok()


class RecreateHarness(unittest.TestCase):
    labels: dict[str, str] = {}

    def setUp(self):
        self.docker = FakeDocker(self.labels)
        self.enterContext(mock.patch.object(app, "_run", side_effect=self.docker))
        self.enterContext(mock.patch.object(app, "_docker_bin", return_value="/fixture/docker"))
        self.enterContext(mock.patch.object(app, "_name_allowed", return_value=True))
        self.enterContext(mock.patch.object(app, "_image_allowed", return_value=True))
        self.enterContext(mock.patch.object(app, "audit"))
        self.enterContext(mock.patch.object(app.time, "sleep"))


class ReconstructedRecreateTests(RecreateHarness):
    """Containers without Compose labels: rebuilt with `docker run`."""

    def test_failed_run_keeps_previous_container_running(self):
        self.docker.fail.add("run-create")
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)

    def test_run_that_creates_but_cannot_start_is_rolled_back(self):
        self.docker.fail.add("run-start")
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertEqual(list(self.docker.containers), [OLD_ID])

    def test_replacement_that_exits_at_once_is_not_reported_ok(self):
        self.docker.new_running = False
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "replacement_not_running")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertEqual(list(self.docker.containers), [OLD_ID])

    def test_previous_container_removed_only_after_replacement_proven(self):
        result = app.container_recreate(NAME)
        self.assertTrue(result["ok"], result)
        new_id = self.docker.running_under_name()
        self.assertIsNotNone(new_id)
        self.assertNotEqual(new_id, OLD_ID)
        self.assertNotIn(OLD_ID, self.docker.containers)
        verbs = self.docker.verbs()
        # inspect(original) stop rename run inspect(new) rm(previous)
        self.assertEqual(verbs, ["inspect", "stop", "rename", "run", "inspect", "rm " + OLD_ID])
        self.assertEqual(self.docker.calls[2], ["rename", OLD_ID, f"{NAME}-nctower-prev-{OLD_ID[:12]}"])

    def test_backup_rename_failure_restarts_previous_and_never_runs(self):
        self.docker.fail.add("rename")
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "backup_rename_failed")
        self.assertTrue(result["previous_running"])
        self.assertNotIn("run", self.docker.verbs())
        self.assertEqual(self.docker.running_under_name(), OLD_ID)

    def test_rollback_failure_keeps_previous_and_names_it(self):
        self.docker.fail.update({"run-create", "start"})
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed_previous_down")
        self.assertFalse(result["previous_running"])
        # Never removed: the operator can still start it by hand.
        self.assertIn(OLD_ID, self.docker.containers)
        self.assertEqual(result["previous_id"], OLD_ID)

    def test_backup_remove_failure_after_success_is_a_warning_not_a_loss(self):
        original = self.docker.__call__

        def rm_fails(argv, timeout=30, **kwargs):
            if argv[1] == "rm" and argv[-1] == OLD_ID:
                self.docker.calls.append(list(argv[1:]))
                return _fail("rm failed")
            return original(argv, timeout=timeout, **kwargs)

        with mock.patch.object(app, "_run", side_effect=rm_fails):
            result = app.container_recreate(NAME)
        self.assertTrue(result["ok"])
        self.assertIn(f"{NAME}-nctower-prev-{OLD_ID[:12]}", result["warning"])
        self.assertIn(OLD_ID, self.docker.containers)

    def test_inspect_without_id_is_refused_before_any_write(self):
        def no_id(argv, timeout=30, **kwargs):
            out = self.docker(argv, timeout=timeout, **kwargs)
            if argv[1] == "inspect":
                rows = json.loads(out["stdout"])
                rows[0].pop("Id")
                out = _ok(json.dumps(rows))
            return out

        with mock.patch.object(app, "_run", side_effect=no_id):
            result = app.container_recreate(NAME, pull=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "inspect_missing_id")
        self.assertEqual(self.docker.verbs(), ["inspect"])

    def test_invalid_override_is_refused_before_pull(self):
        result = app.container_recreate(NAME, pull=True, overrides={"memory": "lots"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.docker.verbs(), ["inspect"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)


class ComposeRecreateTests(RecreateHarness):
    """Compose-labelled containers: every config file, project and --no-deps."""

    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        root = Path(scratch).resolve()
        self.base = root / "compose.yaml"
        self.override = root / "compose.override.yaml"
        self.stray = root / "compose.stray.yaml"
        for path in (self.base, self.override, self.stray):
            path.write_text("services:\n  web:\n    image: fixture\n", encoding="utf-8")
        self.labels = {
            "com.docker.compose.project": "fixture-proj",
            "com.docker.compose.service": "web",
            "com.docker.compose.project.config_files": f"{self.base},{self.override}",
        }
        super().setUp()
        self.enterContext(mock.patch.object(
            app, "COMPOSE_FILES", [str(self.base), str(self.override)], create=True))

    def compose_call(self) -> list[str]:
        calls = [call for call in self.docker.calls if call[0] == "compose"]
        self.assertEqual(len(calls), 1, self.docker.calls)
        return calls[0]

    def test_every_compose_file_and_the_project_are_passed(self):
        result = app.container_recreate(NAME)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.compose_call(), [
            "compose", "-p", "fixture-proj", "-f", str(self.base), "-f", str(self.override),
            "up", "-d", "--force-recreate", "--no-deps", "web",
        ])
        self.assertEqual(result["files"], [str(self.base), str(self.override)])

    def test_unpinned_second_file_is_refused_before_any_write(self):
        self.docker.containers[OLD_ID]["labels"]["com.docker.compose.project.config_files"] = (
            f"{self.base},{self.stray}")
        result = app.container_recreate(NAME, pull=True)
        self.assertEqual(result.get("error"), "forbidden_or_missing_file")
        self.assertEqual(result.get("http"), 403)
        self.assertEqual(self.docker.verbs(), ["inspect"])

    def test_missing_project_label_is_refused(self):
        del self.docker.containers[OLD_ID]["labels"]["com.docker.compose.project"]
        result = app.container_recreate(NAME)
        self.assertEqual(result.get("error"), "compose_metadata_incomplete")
        self.assertEqual(self.docker.verbs(), ["inspect"])

    def test_unsafe_project_label_is_refused(self):
        self.docker.containers[OLD_ID]["labels"]["com.docker.compose.project"] = "x --profile all"
        result = app.container_recreate(NAME)
        self.assertEqual(result.get("error"), "compose_metadata_invalid")
        self.assertEqual(self.docker.verbs(), ["inspect"])

    def test_compose_exit_zero_with_dead_replacement_is_not_ok(self):
        self.docker.compose_mode = "exit0_not_running"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "replacement_not_running")
        # Compose already removed the previous container: say so plainly.
        self.assertEqual(result["error"], "replacement_failed_previous_down")
        self.assertFalse(result["previous_running"])

    def test_compose_create_failure_with_previous_up_reports_it_running(self):
        self.docker.compose_mode = "create_fail_modern"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)

    def test_legacy_compose_create_failure_restores_previous(self):
        self.docker.compose_mode = "create_fail_legacy"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)

    def test_compose_start_failure_after_compose_removed_previous_is_reported(self):
        self.docker.compose_mode = "start_fail"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed_previous_down")
        self.assertFalse(result["previous_running"])


if __name__ == "__main__":
    unittest.main()
