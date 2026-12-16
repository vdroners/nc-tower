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
# flw2-tw-orphan: a stopped `<id12>_<name>` leftover, and a container whose
# id does not start with the prefix in its name.
ORPHAN_ID = "abcdef012345" + "7" * 52
WRONG_PREFIX_ID = "9" * 12 + "8" * 52
# A local image and a network that share the container's name
# (`docker run --name nginx nginx`). A network id is 64 hex, like a container id.
IMAGE_ID = "sha256:" + "e" * 64
NETWORK_ID = "f" * 64


def _image_object() -> dict:
    return {"Id": IMAGE_ID, "RepoTags": [f"{NAME}:latest"], "Config": {"Image": ""}}


def _network_object() -> dict:
    return {"Id": NETWORK_ID, "Name": NAME, "Driver": "bridge", "Scope": "local"}


def _ok(stdout: str = "") -> dict:
    return {"exit": 0, "stdout": stdout, "stderr": ""}


def _fail(stderr: str) -> dict:
    return {"exit": 1, "stdout": "", "stderr": stderr}


class FakeDocker:
    """Minimal Docker daemon model: containers keyed by id, each with a name."""

    def __init__(self, labels: dict[str, str] | None = None, name: str = NAME):
        self.labels = labels or {}
        self.name = name
        self.containers: dict[str, dict] = {
            OLD_ID: {"name": name, "running": True, "labels": dict(self.labels)},
        }
        # Non-container objects by name. A plain `docker inspect <name>` falls
        # back to these when no container has the name (container, image,
        # network, ...); `docker inspect --type container` never does.
        self.images: dict[str, dict] = {}
        self.networks: dict[str, dict] = {}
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

    def name_taken(self, name: str) -> bool:
        return self.find(name) is not None

    def _new_id(self) -> str:
        self._seq += 1
        return f"{self._seq:012x}" + "d" * 52

    def running_under_name(self) -> str | None:
        cid = self.find(self.name)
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
            object_type = None
            ref = args[1]
            if args[1] == "--type":
                object_type, ref = args[2], args[3]
            cid = self.find(ref)
            if cid is None and object_type is None:
                fallback = self.images.get(ref) or self.networks.get(ref)
                if fallback is not None:
                    return _ok(json.dumps([fallback]))
            if cid is None:
                return _fail("No such object" if object_type is None else f"No such container: {ref}")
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
            if cid is None or self.name_taken(args[2]):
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
            if self.name_taken(name):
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
        if verb == "ps":
            rows = [
                {
                    "ID": cid,
                    "Names": row["name"],
                    "State": "running" if row["running"] else "exited",
                    "Status": "Up 1 minute" if row["running"] else "Exited (0) just now",
                    "Labels": ",".join(f"{k}={v}" for k, v in row["labels"].items()),
                    "Image": "fixture:1",
                }
                for cid, row in self.containers.items()
            ]
            return _ok("\n".join(json.dumps(r) for r in rows))
        if verb == "pull":
            return _ok()
        return _fail(f"unexpected verb {verb}")

    def _compose(self) -> dict:
        old = self.find(self.name)
        mode = self.compose_mode
        if mode == "refuse":
            return _fail("compose config invalid")
        if mode == "timeout":
            # Killed by the 240 s timeout: no exit code, state untouched.
            return {"exit": None, "error": "timeout", "stdout": "", "stderr": ""}
        if mode == "create_fail_modern":
            # Compose >= 2.20 creates the new container first; old stays up.
            return _fail("create failed")
        if mode == "create_fail_legacy":
            # Older Compose v2: stop old, rename it aside, then create fails.
            self.containers[old]["running"] = False
            self.containers[old]["name"] = f"{old[:12]}_{self.name}"
            return _fail("create failed")
        if mode == "exit0_no_container":
            # Compose exits 0 but leaves nothing under the name: the old one
            # is stopped and renamed aside, no replacement was created.
            self.containers[old]["running"] = False
            self.containers[old]["name"] = f"{old[:12]}_{self.name}"
            return _ok()
        # Modern recreate: create under tmp, stop + remove old, rename, start.
        cid = self._new_id()
        self.containers[cid] = {"name": f"{old[:12]}_{self.name}x", "running": False, "labels": dict(self.labels)}
        del self.containers[old]
        self.containers[cid]["name"] = self.name
        if mode == "start_fail":
            return _fail("start failed")
        self.containers[cid]["running"] = mode != "exit0_not_running"
        return _ok()


# F1 (rev-alf51-p-tw-rec-fix-r1): a container whose name is hex-only, and an
# unrelated running container whose id starts with that name.
HEX_NAME = "db"
UNRELATED_ID = HEX_NAME + "a" * 62


class DaemonPrefixDocker(FakeDocker):
    """Resolves a reference the way the daemon does, short id prefixes included.

    The daemon tries the full id, then the exact name, then a unique id prefix
    of any length, even with `--type container`. While the previous container
    is renamed aside the hex-only name is free, so it resolves to the unrelated
    container by id prefix. Name conflicts (`run --name`, `rename`) are by
    exact name only, as in the daemon.
    """

    def __init__(self, labels: dict[str, str] | None = None):
        super().__init__(labels, name=HEX_NAME)
        self.containers[UNRELATED_ID] = {"name": "unrelated-service", "running": True, "labels": {}}

    def find(self, ref: str) -> str | None:
        if ref in self.containers:
            return ref
        for cid, row in self.containers.items():
            if row["name"] == ref:
                return cid
        matches = [cid for cid in self.containers if cid.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def name_taken(self, name: str) -> bool:
        return any(row["name"] == name for row in self.containers.values())

    def running_under_name(self) -> str | None:
        for cid, row in self.containers.items():
            if row["name"] == self.name and row["running"]:
                return cid
        return None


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

    def use_docker(self, docker: FakeDocker) -> FakeDocker:
        self.docker = docker
        self.enterContext(mock.patch.object(app, "_run", side_effect=docker))
        return docker

    def assert_unrelated_container_untouched(self, docker: FakeDocker):
        self.assertIn(UNRELATED_ID, docker.containers)
        self.assertEqual(docker.containers[UNRELATED_ID], {"name": "unrelated-service", "running": True, "labels": {}})
        self.assertNotIn(UNRELATED_ID, [arg for call in docker.calls for arg in call])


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

    # F1 (rev-alf51-p-tw-rec): while the previous container is renamed aside
    # the name is free, so an untyped `docker inspect <name>` answers with an
    # image or network of that name. The rollback must not try to remove it.
    def assert_failed_run_restores_previous_despite_namesake(self, object_id: str):
        self.docker.fail.add("run-create")
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed", result)
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertEqual(self.docker.containers[OLD_ID]["name"], NAME)
        self.assertEqual([call for call in self.docker.calls if call[0] == "rm"], [])
        self.assertNotIn(object_id, [arg for call in self.docker.calls for arg in call])

    def test_failed_run_restores_previous_when_an_image_has_the_name(self):
        self.docker.images[NAME] = _image_object()
        self.assert_failed_run_restores_previous_despite_namesake(IMAGE_ID)

    def test_failed_run_restores_previous_when_a_network_has_the_name(self):
        self.docker.networks[NAME] = _network_object()
        self.assert_failed_run_restores_previous_despite_namesake(NETWORK_ID)

    def test_dead_replacement_is_still_removed_when_an_image_has_the_name(self):
        # The container-typed lookup still finds a real failed replacement.
        self.docker.images[NAME] = _image_object()
        self.docker.new_running = False
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "replacement_not_running")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertEqual(list(self.docker.containers), [OLD_ID])

    # F1 (rev-alf51-p-tw-rec-fix-r1): `docker inspect --type container db`
    # still resolves a unique id prefix while no container is named db.
    def test_daemon_fake_resolves_a_free_hex_only_name_by_id_prefix(self):
        docker = self.use_docker(DaemonPrefixDocker())
        self.assertEqual(docker.find(HEX_NAME), OLD_ID)
        docker.containers[OLD_ID]["name"] = "aside"
        out = docker(["/fixture/docker", "inspect", "--type", "container", HEX_NAME])
        self.assertEqual(json.loads(out["stdout"])[0]["Id"], UNRELATED_ID)
        self.assertFalse(docker.name_taken(HEX_NAME))

    def test_failed_run_never_removes_a_container_matching_the_hex_only_name_as_id_prefix(self):
        docker = self.use_docker(DaemonPrefixDocker())
        docker.fail.add("run-create")
        result = app.container_recreate(HEX_NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed", result)
        self.assertEqual(result["reason"], "replacement_run_failed")
        self.assertTrue(result["previous_running"])
        self.assert_unrelated_container_untouched(docker)
        self.assertEqual(docker.containers[OLD_ID]["name"], HEX_NAME)
        self.assertEqual(docker.running_under_name(), OLD_ID)
        self.assertEqual([call for call in docker.calls if call[0] == "rm"], [])

    def test_dead_replacement_is_still_removed_under_a_hex_only_name(self):
        # Guard against over-correction: a replacement really named db is
        # still found and removed; only the id-prefix match is ignored.
        docker = self.use_docker(DaemonPrefixDocker())
        docker.new_running = False
        result = app.container_recreate(HEX_NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "replacement_not_running", result)
        self.assertTrue(result["previous_running"])
        self.assert_unrelated_container_untouched(docker)
        self.assertEqual(docker.running_under_name(), OLD_ID)
        self.assertEqual(sorted(docker.containers), sorted([OLD_ID, UNRELATED_ID]))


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

    def test_compose_exit_zero_without_container_is_missing_not_an_image(self):
        # F1 note: with an image of the same name, an untyped inspect made
        # this read as replacement_not_running and the rollback tried to rm
        # the image id, leaving the previous container stopped aside.
        self.docker.images[NAME] = _image_object()
        self.docker.compose_mode = "exit0_no_container"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "replacement_missing", result)
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertEqual([call for call in self.docker.calls if call[0] == "rm"], [])

    def test_compose_exit_zero_without_container_ignores_a_hex_only_id_prefix_match(self):
        # F1 (rev-alf51-p-tw-rec-fix-r1): nothing is named db after Compose
        # exits 0, so the id-prefix match must not pass as the replacement.
        docker = self.use_docker(DaemonPrefixDocker(self.labels))
        docker.compose_mode = "exit0_no_container"
        result = app.container_recreate(HEX_NAME)
        self.assertIsNot(result["ok"], True)
        self.assertEqual(result["reason"], "replacement_missing", result)
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assert_unrelated_container_untouched(docker)
        self.assertEqual(docker.containers[OLD_ID]["name"], HEX_NAME)
        self.assertEqual(docker.running_under_name(), OLD_ID)
        self.assertEqual([call for call in docker.calls if call[0] == "rm"], [])

    def test_compose_start_failure_after_compose_removed_previous_is_reported(self):
        self.docker.compose_mode = "start_fail"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "replacement_failed_previous_down")
        self.assertFalse(result["previous_running"])

    # -- flw2-tw-orphan: clean up the `<id12>_<name>` a failed Compose
    # recreate renames the old container to and then strands. --
    def seed_orphan(self, cid=ORPHAN_ID, orphan_name="abcdef012345_" + NAME,
                    running=False, labels=None):
        self.docker.containers[cid] = {
            "name": orphan_name,
            "running": running,
            "labels": dict(self.labels if labels is None else labels),
        }
        return cid

    def test_failed_compose_removes_matching_stopped_orphan_and_keeps_previous(self):
        orphan = self.seed_orphan()
        self.docker.compose_mode = "create_fail_modern"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"], "replacement_failed")
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertIn(OLD_ID, self.docker.containers)
        self.assertNotIn(orphan, self.docker.containers)
        self.assertEqual(result["orphans_removed"], [orphan])
        self.assertIn(["rm", orphan], self.docker.calls)
        self.assertNotIn(["rm", "-f", orphan], self.docker.calls)
        messages = [call[0][0] for call in app.audit.call_args_list]
        self.assertTrue(any(orphan in m and "orphan_removed" in m for m in messages), messages)

    def test_compose_timeout_removes_matching_stopped_orphan(self):
        orphan = self.seed_orphan()
        self.docker.compose_mode = "timeout"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertTrue(result["previous_running"])
        self.assertEqual(self.docker.running_under_name(), OLD_ID)
        self.assertNotIn(orphan, self.docker.containers)
        self.assertEqual(result["orphans_removed"], [orphan])

    def test_orphan_whose_id_does_not_start_with_the_name_prefix_is_kept(self):
        orphan = self.seed_orphan(cid=WRONG_PREFIX_ID)
        self.docker.compose_mode = "create_fail_modern"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertIn(orphan, self.docker.containers)
        self.assertEqual(result["orphans_removed"], [])
        self.assertNotIn(["rm", orphan], self.docker.calls)

    def test_orphan_with_other_compose_labels_is_kept(self):
        labels = dict(self.labels)
        labels["com.docker.compose.service"] = "other"
        orphan = self.seed_orphan(labels=labels)
        self.docker.compose_mode = "create_fail_modern"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertIn(orphan, self.docker.containers)
        self.assertEqual(result["orphans_removed"], [])
        self.assertNotIn(["rm", orphan], self.docker.calls)

    def test_running_orphan_is_kept(self):
        orphan = self.seed_orphan(running=True)
        self.docker.compose_mode = "create_fail_modern"
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertIn(orphan, self.docker.containers)
        self.assertEqual(result["orphans_removed"], [])
        self.assertNotIn(["rm", orphan], self.docker.calls)

    def test_failed_compose_restore_failure_never_removes_the_previous_container(self):
        # Legacy Compose renamed the previous container aside to
        # `<old-id12>_<name>`; when the rollback rename back fails it is
        # still sitting under the orphan pattern and must be kept.
        self.docker.compose_mode = "create_fail_legacy"
        self.docker.fail.add("rename")
        result = app.container_recreate(NAME)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["orphans_removed"], [])
        self.assertIn(OLD_ID, self.docker.containers)
        self.assertEqual(self.docker.containers[OLD_ID]["name"], f"{OLD_ID[:12]}_{NAME}")
        self.assertNotIn(["rm", OLD_ID], self.docker.calls)

    def test_successful_compose_never_looks_up_orphans(self):
        orphan = self.seed_orphan()
        result = app.container_recreate(NAME)
        self.assertTrue(result["ok"], result)
        self.assertIn(orphan, self.docker.containers)
        self.assertNotIn("orphans_removed", result)
        self.assertNotIn("ps", [call[0] for call in self.docker.calls])
        self.assertNotIn(["rm", orphan], self.docker.calls)


if __name__ == "__main__":
    unittest.main()
