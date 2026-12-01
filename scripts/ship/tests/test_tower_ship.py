#!/usr/bin/env python3
"""Shim tests for scripts/ship/tower-ship.sh.

Each test builds a temp git repo and a local bare origin. make, docker,
git, and gitleaks are the temp Makefile and PATH shims. Nothing here
calls the live checkout or a real container.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "ship" / "tower-ship.sh"
GIT = "/usr/bin/git"

BUMP_PY = r'''
import json, os, sys
from pathlib import Path
date, root = sys.argv[1], Path(sys.argv[2])
info_path = root / "appinfo" / "info.xml"
info = info_path.read_text(encoding="utf-8")
import re
match = re.search(r"<version>(\d+)\.(\d+)\.(\d+)</version>", info)
if not match:
    raise SystemExit("no version")
maj, minor, pat = (int(match.group(i)) for i in (1, 2, 3))
cur = "%d.%d.%d" % (maj, minor, pat)
nxt = "%d.%d.%d" % (maj, minor, pat + 1)
info_path.write_text(info.replace("<version>%s</version>" % cur, "<version>%s</version>" % nxt, 1), encoding="utf-8")
pkg_path = root / "package.json"
pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
pkg["version"] = nxt
pkg_path.write_text(json.dumps(pkg) + "\n", encoding="utf-8")
readme_path = root / "README.md"
readme = readme_path.read_text(encoding="utf-8")
readme_path.write_text(readme.replace("**Version %s**" % cur, "**Version %s**" % nxt, 1), encoding="utf-8")
if os.environ.get("TOWER_SKIP_CHANGELOG") == "1":
    raise SystemExit(0)
cl_path = root / "CHANGELOG.md"
lines = cl_path.read_text(encoding="utf-8").splitlines(keepends=True)
heading = "## [%s]" % nxt
if any(line.startswith(heading) for line in lines):
    raise SystemExit(0)
out = []
inserted = False
for line in lines:
    if not inserted and line.startswith("## ["):
        out.append("## [%s] - %s\n\n" % (nxt, date))
        inserted = True
    out.append(line)
if not inserted:
    out.append("\n## [%s] - %s\n" % (nxt, date))
cl_path.write_text("".join(out), encoding="utf-8")
'''

MAKEFILE = (
    "DATE ?= 1970-01-01\n"
    ".PHONY: bump-patch test deploy ship\n"
    "bump-patch:\n"
    "\t@echo \"make bump-patch\" >> \"$(TOWER_TRACE)\"\n"
    "\t@python3 bump_once.py \"$(DATE)\" .\n"
    "test:\n"
    "\t@echo \"make test\" >> \"$(TOWER_TRACE)\"\n"
    "\t@rc=$${TEST_RC:-0}; exit $$rc\n"
    "deploy:\n"
    "\t@echo \"make deploy\" >> \"$(TOWER_TRACE)\"\n"
    "ship:\n"
    "\t@echo \"make ship\" >> \"$(TOWER_TRACE)\"\n"
    "\t@exit 99\n"
)

DOCKER_SHIM = r"""#!/bin/bash
set -u
echo "docker $*" >> "${TOWER_TRACE:?}"
cmd=${1:-}
shift || true
case "$cmd" in
  cp)
    if [[ "${TOWER_CP_RC:-0}" != "0" ]]; then
      exit "$TOWER_CP_RC"
    fi
    dest=${@: -1}
    mkdir -p -- "$dest"
    exit 0
    ;;
  inspect)
    name=${@: -1}
    case "$name" in
      mavlink_gateway) mode=${TOWER_GW:-absent} ;;
      gcs_sitl) mode=${TOWER_SITL:-absent} ;;
      *) mode=unknown ;;
    esac
    count_file="${TOWER_STATE:?}/inspect-$name"
    n=0
    if [[ -f "$count_file" ]]; then
      n=$(cat "$count_file")
    fi
    n=$((n + 1))
    printf '%s\n' "$n" >"$count_file"
    if [[ "$mode" == "absent" ]]; then
      echo "Error: No such object: $name" >&2
      exit 1
    fi
    if [[ "$mode" == "unknown" ]]; then
      echo "Error: docker daemon unavailable" >&2
      exit 2
    fi
    if [[ "$mode" == "change" ]]; then
      if [[ "$n" -eq 1 ]]; then
        echo "id-$name-before 2026-01-01T00:00:00Z"
      else
        echo "id-$name-after 2026-01-01T00:00:01Z"
      fi
      exit 0
    fi
    if [[ "$mode" == "present" ]]; then
      echo "id-$name 2026-01-01T00:00:00Z"
      exit 0
    fi
    echo "Error: bad inspect mode" >&2
    exit 2
    ;;
  exec)
    text="$*"
    ver=$(python3 - "${TOWER_VERSION_SRC:?}" <<'PY'
import re, sys
raw = open(sys.argv[1], encoding="utf-8").read()
match = re.search(r"<version>(\d+\.\d+\.\d+)</version>", raw)
print(match.group(1) if match else "")
PY
)
    if [[ "$text" == *occ* ]]; then
      if [[ "${TOWER_OCC_RC:-0}" != "0" ]]; then
        exit "$TOWER_OCC_RC"
      fi
      if [[ -n "${TOWER_OCC_VERSION:-}" ]]; then
        ver=$TOWER_OCC_VERSION
      fi
      if [[ "${TOWER_OCC_BODY:-json}" == "bad" ]]; then
        printf '%s\n' "not-json"
        exit 0
      fi
      printf '{"enabled":{"nc_tower":"%s"}}\n' "$ver"
      exit 0
    fi
    if [[ "${TOWER_XML_RC:-0}" != "0" ]]; then
      exit "$TOWER_XML_RC"
    fi
    if [[ -n "${TOWER_XML_VERSION:-}" ]]; then
      ver=$TOWER_XML_VERSION
    fi
    printf '<version>%s\n' "$ver"
    exit 0
    ;;
  *)
    echo "docker-unexpected $cmd" >> "$TOWER_TRACE"
    exit 97
    ;;
esac
"""

GIT_SHIM = r"""#!/bin/bash
set -u
echo "git $*" >> "${TOWER_TRACE:?}"
args=("$@")
i=0
while [[ $i -lt ${#args[@]} ]]; do
  a=${args[$i]}
  if [[ "$a" == "--force" || "$a" == "--force-with-lease" || "$a" == "-f" ]]; then
    echo "git-force" >> "$TOWER_TRACE"
    exit 99
  fi
  i=$((i + 1))
done
i=0
cmd=""
while [[ $i -lt ${#args[@]} ]]; do
  a=${args[$i]}
  if [[ "$a" == "-C" ]]; then
    i=$((i + 2))
    continue
  fi
  if [[ "$a" == -* ]]; then
    i=$((i + 1))
    continue
  fi
  cmd=$a
  break
done
if [[ "$cmd" == "add" ]]; then
  for a in "${args[@]}"; do
    if [[ "$a" == "-A" || "$a" == "--all" || "$a" == "." ]]; then
      echo "git-add-all" >> "$TOWER_TRACE"
      exit 99
    fi
  done
fi
if [[ "$cmd" == "push" ]]; then
  for a in "${args[@]}"; do
    if [[ "$a" == +* ]]; then
      echo "git-force" >> "$TOWER_TRACE"
      exit 99
    fi
  done
fi
if [[ "$cmd" == "reset" || "$cmd" == "revert" ]]; then
  echo "git-rollback" >> "$TOWER_TRACE"
  exit 99
fi
exec /usr/bin/git "$@"
"""

GITLEAKS_SHIM = r"""#!/bin/bash
set -u
echo "gitleaks $*" >> "${TOWER_TRACE:?}"
exit "${TOWER_GITLEAKS_RC:-0}"
"""

SAFE_OK = r"""#!/bin/bash
echo "safe-check" >> "${TOWER_TRACE:?}"
exit 0
"""

SAFE_ARMED = r"""#!/bin/bash
echo "safe-check" >> "${TOWER_TRACE:?}"
echo "armed vehicle present"
exit 1
"""

SAFE_SECRET = r"""#!/bin/bash
echo "safe-check" >> "${TOWER_TRACE:?}"
echo "token=supersecretvalue"
exit 1
"""

SAFE_REPO = r"""#!/bin/bash
echo "safe-check-repo" >> "${TOWER_TRACE:?}"
exit 0
"""


def _write(path: pathlib.Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


class TowerShipTests(unittest.TestCase):
    def setUp(self) -> None:
        # Left in place on purpose (trap 33). Do not rm -rf this path.
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="tower-ship-"))
        self.home = self.root / "home"
        self.home.mkdir()
        self.repo = self.root / "repo"
        self.bare = self.root / "bare.git"
        self.bindir = self.root / "bin"
        self.bindir.mkdir()
        self.state = self.root / "state"
        self.state.mkdir()
        self.backup = self.root / "backups"
        self.summary = self.root / "summary.txt"
        self.trace = self.root / "trace.log"
        self.trace.write_text("", encoding="utf-8")
        _write(self.bindir / "docker", DOCKER_SHIM, 0o755)
        _write(self.bindir / "git", GIT_SHIM, 0o755)
        _write(self.bindir / "gitleaks", GITLEAKS_SHIM, 0o755)
        self.safe_ok = self.root / "safe-ok.sh"
        self.safe_armed = self.root / "safe-armed.sh"
        self.safe_secret = self.root / "safe-secret.sh"
        _write(self.safe_ok, SAFE_OK, 0o755)
        _write(self.safe_armed, SAFE_ARMED, 0o755)
        _write(self.safe_secret, SAFE_SECRET, 0o755)
        self._init_repo()

    def _git(self, *args: str) -> None:
        subprocess.check_call([GIT, "-C", str(self.repo), *args], stdout=subprocess.DEVNULL)

    def _init_repo(self) -> None:
        self.repo.mkdir()
        subprocess.check_call([GIT, "init", "-q", "-b", "main", str(self.repo)])
        self._git("config", "user.name", "Sarge")
        self._git("config", "user.email", "dan@19labs.com")
        self._git("config", "commit.gpgsign", "false")
        _write(self.repo / "bump_once.py", BUMP_PY)
        _write(self.repo / "Makefile", MAKEFILE)
        _write(
            self.repo / "appinfo" / "info.xml",
            "<info><version>1.2.3</version></info>\n",
        )
        _write(self.repo / "package.json", '{"name": "nc_tower", "version": "1.2.3"}\n')
        _write(self.repo / "README.md", "**Version 1.2.3**\n")
        _write(
            self.repo / "CHANGELOG.md",
            "# Changelog\n\n## [1.2.3] - 2026-11-01\n\nbase\n",
        )
        self._git("add", "--", "bump_once.py", "Makefile", "appinfo/info.xml", "package.json", "README.md", "CHANGELOG.md")
        self._git("commit", "-q", "-m", "base")
        subprocess.check_call([GIT, "init", "-q", "--bare", "-b", "main", str(self.bare)])
        self._git("remote", "add", "origin", str(self.bare))
        self._git("push", "-q", "origin", "main")
        self._git("checkout", "-q", "-b", "feat/ship-test")
        _write(self.repo / "notes-not-shipped.txt", "leave me unstaged\n")

    def run_ship(self, *args: str, extra_env: dict | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["PATH"] = str(self.bindir) + os.pathsep + "/usr/bin:/bin"
        env["GITLEAKS"] = str(self.bindir / "gitleaks")
        env["TOWER_TRACE"] = str(self.trace)
        env["TOWER_VERSION_SRC"] = str(self.repo / "appinfo" / "info.xml")
        env["TOWER_STATE"] = str(self.state)
        env["TEST_RC"] = "0"
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(SCRIPT), "--repo", str(self.repo), "--summary", str(self.summary), "--date", "2026-12-01", *args],
            cwd=str(self.repo),
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def one_line(self) -> str:
        text = self.summary.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"), text)
        self.assertEqual(text.count("\n"), 1, text)
        line = text[:-1]
        self.assertNotIn("\n", line)
        self.assertTrue(line.strip())
        return line

    def trace_text(self) -> str:
        return self.trace.read_text(encoding="utf-8")

    def version(self) -> str:
        text = (self.repo / "appinfo" / "info.xml").read_text(encoding="utf-8")
        start = text.index("<version>") + len("<version>")
        end = text.index("</version>")
        return text[start:end]

    def test_script_does_not_name_forbidden_commands(self) -> None:
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("sidecar-up", text)
        self.assertNotIn("make ship", text)
        self.assertNotIn("git add -A", text)
        self.assertNotIn("git add .", text)
        self.assertNotIn("--force", text)
        self.assertNotIn("docker restart", text)
        self.assertNotIn("docker compose", text)

    def test_dry_run_is_default_and_does_not_mutate(self) -> None:
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                self.trace.write_text("", encoding="utf-8")
                before = self.version()
                head = subprocess.check_output([GIT, "-C", str(self.repo), "rev-parse", "HEAD"], text=True)
                proc = self.run_ship("--tags", "ui", *extra)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                line = self.one_line()
                self.assertEqual(
                    line,
                    "DRY-RUN nc_tower 1.2.3 bump not applied, tests not run, push not run, deploy not run",
                )
                self.assertNotIn("unchanged", line)
                self.assertNotIn("gitleaks clean", proc.stderr)
                self.assertNotIn("tests ok", proc.stderr)
                self.assertIn("not inspected", proc.stderr)
                self.assertIn("PT", proc.stderr)
                trace = self.trace_text()
                self.assertNotIn("make bump-patch", trace)
                self.assertNotIn("make deploy", trace)
                self.assertNotIn("make ship", trace)
                self.assertNotIn("docker ", trace)
                self.assertNotIn("gitleaks ", trace)
                self.assertNotIn(" git push ", " " + trace)
                self.assertNotIn("commit", trace)
                self.assertEqual(self.version(), before)
                after = subprocess.check_output([GIT, "-C", str(self.repo), "rev-parse", "HEAD"], text=True)
                self.assertEqual(head, after)

    def test_forbidden_tags_refuse_before_bump(self) -> None:
        for tags in ("safety", "ui,arm", "pre-arm", "Flight"):
            with self.subTest(tags=tags):
                self.trace.write_text("", encoding="utf-8")
                proc = self.run_ship("--apply", "--tags", tags, "--safe-check", str(self.safe_ok), "--backup-dir", str(self.backup))
                self.assertEqual(proc.returncode, 3, proc.stderr)
                line = self.one_line()
                self.assertTrue(line.startswith("needs Alfred: tags include "), line)
                self.assertEqual(self.version(), "1.2.3")
                self.assertNotIn("make bump-patch", self.trace_text())

    def test_missing_or_empty_tags_fail_closed(self) -> None:
        missing = self.run_ship("--apply", "--safe-check", str(self.safe_ok))
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertIn("tags unknown", self.one_line())
        self.assertNotEqual(self.one_line(), "ok")
        empty = self.run_ship("--apply", "--tags", ",,,", "--safe-check", str(self.safe_ok))
        self.assertEqual(empty.returncode, 2, empty.stderr)
        self.assertIn("tags unknown: empty", self.one_line())
        self.assertEqual(self.version(), "1.2.3")

    def test_bad_date_and_both_modes_fail_closed(self) -> None:
        bad = self.run_ship("--tags", "ui", "--date", "2026-13-40")
        self.assertEqual(bad.returncode, 2, bad.stderr)
        self.assertIn("date unknown", self.one_line())
        epoch = self.run_ship("--tags", "ui", "--date", "1700000000")
        self.assertEqual(epoch.returncode, 2, epoch.stderr)
        self.assertIn("date unknown", self.one_line())
        both = self.run_ship("--apply", "--dry-run", "--tags", "ui")
        self.assertEqual(both.returncode, 2, both.stderr)
        self.assertEqual(self.version(), "1.2.3")

    def test_apply_happy_path_absent_containers(self) -> None:
        note = self.repo / "docs" / "ship-note.txt"
        _write(note, "ship this file\n")
        proc = self.run_ship(
            "--apply",
            "--tags",
            "ui,docs",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            "--files",
            "docs/ship-note.txt",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(self.one_line(), "SHIPPED nc_tower 1.2.4 gateway absent, sitl absent, occ 1.2.4")
        self.assertNotIn("unchanged", self.one_line())
        trace = self.trace_text()
        self.assertIn("make bump-patch", trace)
        self.assertIn("make test", trace)
        self.assertIn("make deploy", trace)
        self.assertNotIn("make ship", trace)
        self.assertNotIn("git-force", trace)
        self.assertNotIn("git-add-all", trace)
        self.assertNotIn("git-rollback", trace)
        self.assertNotIn("docker-unexpected", trace)
        self.assertLess(trace.index("safe-check"), trace.index("docker cp"))
        self.assertLess(trace.index("docker cp"), trace.index("make deploy"))
        self.assertIn("origin/main..HEAD", trace)
        self.assertIn("--redact=100", trace)
        push_lines = [line for line in trace.splitlines() if " push " in line]
        self.assertEqual(len(push_lines), 1, trace)
        self.assertIn("HEAD:feat/ship-test", push_lines[0])
        self.assertNotIn("force", push_lines[0])
        changelog = (self.repo / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(sum(1 for line in changelog.splitlines() if line.startswith("## [1.2.4]")), 1)
        self.assertIn("## [1.2.4] - 2026-12-01", changelog)
        self.assertIn('"version": "1.2.4"', (self.repo / "package.json").read_text(encoding="utf-8"))
        self.assertIn("**Version 1.2.4**", (self.repo / "README.md").read_text(encoding="utf-8"))
        names = subprocess.check_output(
            [GIT, "-C", str(self.repo), "show", "--name-only", "--pretty=format:", "HEAD"],
            text=True,
        ).split()
        self.assertEqual(
            set(names),
            {"CHANGELOG.md", "README.md", "appinfo/info.xml", "package.json", "docs/ship-note.txt"},
        )
        status = subprocess.check_output([GIT, "-C", str(self.repo), "status", "--porcelain"], text=True)
        self.assertIn("notes-not-shipped.txt", status)
        pushed = subprocess.check_output(
            [GIT, "--git-dir", str(self.bare), "log", "feat/ship-test", "--oneline"],
            text=True,
        )
        self.assertIn("bump patch version to 1.2.4", pushed)
        backups = list(self.backup.glob("*/nc_tower_live"))
        self.assertEqual(len(backups), 1)
        self.assertIn(" PT", proc.stderr)

    def test_missing_safe_check_refuses_before_bump(self) -> None:
        proc = self.run_ship("--apply", "--tags", "ui", "--backup-dir", str(self.backup))
        self.assertEqual(proc.returncode, 9, proc.stderr)
        self.assertIn("safe check missing", self.one_line())
        self.assertNotIn("make bump-patch", self.trace_text())
        self.assertNotIn("make deploy", self.trace_text())
        self.assertEqual(self.version(), "1.2.3")

    def test_repo_safe_script_is_used_when_present(self) -> None:
        _write(self.repo / "scripts" / "assert-safe-to-rebuild.sh", SAFE_REPO, 0o755)
        proc = self.run_ship("--apply", "--tags", "ui", "--backup-dir", str(self.backup))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("safe-check-repo", self.trace_text())
        self.assertNotIn("make ship", self.trace_text())
        names = subprocess.check_output(
            [GIT, "-C", str(self.repo), "show", "--name-only", "--pretty=format:", "HEAD"],
            text=True,
        ).split()
        self.assertNotIn("scripts/assert-safe-to-rebuild.sh", names)

    def test_armed_check_blocks_deploy_without_rollback(self) -> None:
        proc = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_armed),
            "--backup-dir",
            str(self.backup),
        )
        self.assertEqual(proc.returncode, 9, proc.stderr)
        line = self.one_line()
        self.assertIn("armed: not deployed", line)
        self.assertIn("armed vehicle present", line)
        trace = self.trace_text()
        self.assertIn("make bump-patch", trace)
        self.assertIn("make test", trace)
        self.assertIn(" push ", trace)
        self.assertNotIn("docker cp", trace)
        self.assertNotIn("make deploy", trace)
        self.assertNotIn("git-rollback", trace)
        subject = subprocess.check_output(
            [GIT, "-C", str(self.repo), "log", "-1", "--format=%s"],
            text=True,
        )
        self.assertIn("bump patch version to 1.2.4", subject)
        self.assertEqual(list(self.backup.glob("*/nc_tower_live")), [])

    def test_armed_output_with_drop_word_is_withheld(self) -> None:
        proc = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_secret),
            "--backup-dir",
            str(self.backup),
        )
        self.assertEqual(proc.returncode, 9, proc.stderr)
        line = self.one_line()
        self.assertEqual(line, "armed: not deployed")
        self.assertNotIn("supersecretvalue", line)
        self.assertNotIn("supersecretvalue", proc.stderr)
        self.assertNotIn("make deploy", self.trace_text())

    def test_version_and_occ_are_checked(self) -> None:
        mismatch = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_XML_VERSION": "9.9.9"},
        )
        self.assertEqual(mismatch.returncode, 6, mismatch.stderr)
        self.assertEqual(self.one_line(), "container version mismatch: got 9.9.9 want 1.2.4")
        self.assertNotIn("git-rollback", self.trace_text())
        self.assertIn("make deploy", self.trace_text())

        self.trace.write_text("", encoding="utf-8")
        self.summary.write_text("", encoding="utf-8")
        # Fresh repo so the version mismatch case does not stack bumps.
        self.repo = self.root / "repo-occ"
        self.bare = self.root / "bare-occ.git"
        self._init_repo()
        occ = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_OCC_VERSION": "9.9.9"},
        )
        self.assertEqual(occ.returncode, 6, occ.stderr)
        self.assertEqual(self.one_line(), "occ version mismatch: got 9.9.9 want 1.2.4")
        self.assertNotIn("git-rollback", self.trace_text())

    def test_container_ids(self) -> None:
        changed = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_GW": "change"},
        )
        self.assertEqual(changed.returncode, 11, changed.stderr)
        line = self.one_line()
        self.assertTrue(line.startswith("!!! SHIPPED "), line)
        self.assertIn("gateway changed", line)
        self.assertIn("sitl absent", line)
        self.assertNotIn("unchanged", line)
        self.assertNotIn("git-rollback", self.trace_text())

        self.trace.write_text("", encoding="utf-8")
        self.repo = self.root / "repo-present"
        self.bare = self.root / "bare-present.git"
        self._init_repo()
        present = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_GW": "present", "TOWER_SITL": "present"},
        )
        self.assertEqual(present.returncode, 0, present.stderr)
        self.assertEqual(
            self.one_line(),
            "SHIPPED nc_tower 1.2.4 gateway+SITL unchanged, occ 1.2.4",
        )

        self.trace.write_text("", encoding="utf-8")
        self.repo = self.root / "repo-one"
        self.bare = self.root / "bare-one.git"
        self._init_repo()
        one = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_GW": "present"},
        )
        self.assertEqual(one.returncode, 0, one.stderr)
        line = self.one_line()
        self.assertIn("gateway unchanged", line)
        self.assertIn("sitl absent", line)
        self.assertNotIn("gateway+SITL unchanged", line)

        self.trace.write_text("", encoding="utf-8")
        self.repo = self.root / "repo-unknown"
        self.bare = self.root / "bare-unknown.git"
        self._init_repo()
        unknown = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_GW": "unknown"},
        )
        self.assertEqual(unknown.returncode, 6, unknown.stderr)
        line = self.one_line()
        self.assertIn("mavlink_gateway id unknown", line)
        self.assertNotIn("unchanged", line)
        self.assertNotIn("make deploy", self.trace_text())

    def test_gitleaks_and_tests_block_push(self) -> None:
        leaks = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_GITLEAKS_RC": "7"},
        )
        self.assertEqual(leaks.returncode, 7, leaks.stderr)
        self.assertIn("gitleaks failed", self.one_line())
        self.assertNotIn("finding text", self.one_line())
        trace = self.trace_text()
        self.assertNotIn(" push ", trace)
        self.assertNotIn("make test", trace)
        self.assertNotIn("make deploy", trace)

        self.trace.write_text("", encoding="utf-8")
        self.repo = self.root / "repo-tests"
        self.bare = self.root / "bare-tests.git"
        self._init_repo()
        failed = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TEST_RC": "1"},
        )
        self.assertEqual(failed.returncode, 6, failed.stderr)
        self.assertIn("tests failed: not pushed", self.one_line())
        trace = self.trace_text()
        self.assertIn("make test", trace)
        self.assertNotIn(" push ", trace)
        self.assertNotIn("make deploy", trace)
        missing = subprocess.run(
            [GIT, "--git-dir", str(self.bare), "rev-parse", "feat/ship-test"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(missing.returncode, 0)

    def test_changelog_heading_is_not_inserted_by_the_script(self) -> None:
        proc = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"TOWER_SKIP_CHANGELOG": "1"},
        )
        self.assertEqual(proc.returncode, 6, proc.stderr)
        self.assertIn("changelog heading missing", self.one_line())
        changelog = (self.repo / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertNotIn("## [1.2.4]", changelog)
        subject = subprocess.check_output(
            [GIT, "-C", str(self.repo), "log", "-1", "--format=%s"],
            text=True,
        )
        self.assertNotIn("bump patch", subject)

    def test_secret_paths_and_missing_gitleaks(self) -> None:
        _write(self.repo / ".env", "TOKEN=nope\n")
        _write(self.repo / "docker-compose.yml", "services: {}\n")
        secret = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--files",
            ".env",
        )
        self.assertEqual(secret.returncode, 2, secret.stderr)
        self.assertIn("refusing secret path: .env", self.one_line())
        self.assertNotIn("TOKEN=nope", self.one_line())
        self.assertNotIn("TOKEN=nope", secret.stderr)
        self.assertEqual(self.version(), "1.2.3")
        compose = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--files",
            "docker-compose.yml",
        )
        self.assertEqual(compose.returncode, 2, compose.stderr)
        self.assertIn("refusing secret path", self.one_line())
        outside = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--files",
            "../outside.txt",
        )
        self.assertEqual(outside.returncode, 2, outside.stderr)
        self.assertIn("path unknown", self.one_line())
        missing_bin = self.run_ship(
            "--apply",
            "--tags",
            "ui",
            "--safe-check",
            str(self.safe_ok),
            "--backup-dir",
            str(self.backup),
            extra_env={"GITLEAKS": str(self.root / "no-such-gitleaks")},
        )
        self.assertEqual(missing_bin.returncode, 7, missing_bin.stderr)
        self.assertIn("gitleaks unknown", self.one_line())
        self.assertNotIn(" push ", self.trace_text())


if __name__ == "__main__":
    unittest.main()
