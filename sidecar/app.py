#!/usr/bin/env python3
"""NC Tower host agent.

The service intentionally uses only the Python standard library and the
Docker CLI. Read/write operations are constrained by environment-configured
allowlists, and every mutating operation is audited.
"""

from __future__ import annotations

import fnmatch
import hmac
import json
import os
import re
import shlex
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from chassis_fan import ChassisFanController
from workboard import load_workboard, load_workboard_view, mask_secrets
from workboard_command import handle_get as workboard_command_get
from workboard_command import handle_post as workboard_command_post
from workboard_command import handle_preview as workboard_command_preview
from workboard_command import read_audit as workboard_audit_read
from workboard_command import record_php_refusal as workboard_php_refusal
from inventory import (
    SmartTrendSampler,
    TempHistorySampler,
    collect_hardware,
    collect_kernel_log,
    collect_posture,
    collect_storage,
    collect_temperatures,
    extend_network_depth,
    smart_history_read,
    smart_history_summarize,
    temp_history_read,
)
from parity import (
    CAPABILITIES,
    SIDECAR_VERSION,
    DEV_RE,
    MODEL_RE,
    PKG_RE,
    apply_recreate_overrides,
    audit_tail,
    backup_path_contained,
    dedupe_active_alerts,
    host_network_payload,
    ollama_delete,
    ollama_get,
    parse_container_status,
    parse_smart_attributes,
    validate_container_name,
)


def _env(name: str, default: str, *aliases: str) -> str:
    for key in (name, *aliases):
        if key in os.environ:
            return os.environ[key]
    return default


def _csv_env(name: str, default: str, *aliases: str) -> list[str]:
    return [item.strip() for item in _env(name, default, *aliases).split(",") if item.strip()]


TOKEN = _env("NC_TOWER_SIDECAR_TOKEN", "")
OPS_ROOT = Path(_env("OPS_ROOT", "/ops", "NC_TOWER_OPS_ROOT"))
FAN_HELPER = _env("FAN_HELPER", "/usr/local/bin/gpu-fan-helper.py", "NC_TOWER_FAN_HELPER")
NVIDIA_SMI = _env("NVIDIA_SMI", "/usr/bin/nvidia-smi", "NC_TOWER_NVIDIA_SMI")
SMARTCTL = _env("SMARTCTL", "/usr/sbin/smartctl", "NC_TOWER_SMARTCTL")
DOCKER = _env("DOCKER", "/usr/bin/docker", "NC_TOWER_DOCKER")
BACKUP_SCRIPT = _env(
    "BACKUP_SCRIPT",
    "/ops/bin/webmin/backup-enhanced.sh",
    "NC_TOWER_BACKUP_SCRIPT",
)
AUDIT_LOG = Path(_env("AUDIT_LOG", "/ops/log/nc-tower-sidecar.audit.log", "NC_TOWER_AUDIT_LOG"))
BIND = _env("NC_TOWER_BIND", "0.0.0.0", "BIND")
PORT = int(_env("NC_TOWER_PORT", "18765", "PORT"))
_HOST_PROC_ENV = _env("HOST_PROC", "", "NC_TOWER_HOST_PROC")
HOST_PROC = (
    Path(_HOST_PROC_ENV)
    if _HOST_PROC_ENV
    else (Path("/hostproc") if Path("/hostproc").is_dir() else Path("/proc"))
)

COMPOSE_FILES = _csv_env("COMPOSE_FILES", "", "NC_TOWER_COMPOSE_FILES")
DISK_PATHS = _csv_env(
    "DISK_PATHS",
    "/",
    "NC_TOWER_DISK_PATHS",
)
CONTAINER_ALLOW = _csv_env(
    # Empty by default: a stock install can mutate nothing until an admin sets
    # NC_TOWER_CONTAINER_ALLOW. Lab-specific patterns live in the compose env,
    # not in shipped source.
    "CONTAINER_ALLOW",
    "",
    "NC_TOWER_CONTAINER_ALLOW",
)
CONTAINER_DENY = _csv_env(
    "CONTAINER_DENY",
    "nc_tower_sidecar,cloud_*,portainer,wg-easy,talk_*",
    "NC_TOWER_CONTAINER_DENY",
)
CONTAINER_LOG_ALLOW = _csv_env(
    "CONTAINER_LOG_ALLOW", "", "NC_TOWER_CONTAINER_LOG_ALLOW"
) or list(CONTAINER_ALLOW)
SYSTEMD_ALLOW = _csv_env(
    "SYSTEMD_ALLOW",
    "",
    "NC_TOWER_SYSTEMD_ALLOW",
)
# User-bus units (linger / --user). Matched by exact unit name.
SYSTEMD_USER_UNITS = set(
    _csv_env(
        "SYSTEMD_USER_UNITS",
        "",
        "NC_TOWER_SYSTEMD_USER_UNITS",
    )
)
SYSTEMD_USER = os.environ.get("SYSTEMD_USER") or os.environ.get("NC_TOWER_SYSTEMD_USER") or "root"
IMAGE_PULL_ALLOW = _csv_env(
    "IMAGE_PULL_ALLOW",
    "",
    "NC_TOWER_IMAGE_PULL_ALLOW",
)
HOST_FAN_HELPER = _env(
    "HOST_FAN_HELPER",
    "/usr/share/webmin/fan-control/gpu-fan-helper.py",
    "NC_TOWER_HOST_FAN_HELPER",
)
OLLAMA_URL = _env("OLLAMA_URL", "http://127.0.0.1:11434", "NC_TOWER_OLLAMA_URL")
BACKUP_DIR = Path(_env("BACKUP_DIR", "/media/4TB/backups", "NC_TOWER_BACKUP_DIR"))
DOCKER_CLEANUP_SCRIPT = _env(
    "DOCKER_CLEANUP_SCRIPT",
    "/ops/bin/webmin/docker-cleanup.sh",
    "NC_TOWER_DOCKER_CLEANUP_SCRIPT",
)

_AUDIT_LOCK = threading.Lock()
_PUBLIC_IP_CACHE: dict[str, Any] = {}
_CHASSIS: ChassisFanController | None = None
_SMART_SAMPLER: SmartTrendSampler | None = None
_TEMP_SAMPLER: TempHistorySampler | None = None
_META_RE = re.compile(r"[;|&$`]")
_SAFE_EVENT_SINCE_RE = re.compile(r"^[0-9]{1,7}(?:s|m|h|d)?$")
# Exact diagnostic argv submitted by the Tower Exec dialog by default.
_EXEC_DIAGNOSTIC = ("ls", "-la")


def audit(message: str) -> None:
    line = f"[audit] {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}"
    print(line, flush=True)
    with _AUDIT_LOCK:
        try:
            AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
            with AUDIT_LOG.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        except OSError as exc:
            print(f"[audit-error] {exc}", flush=True)


def _which(name: str) -> str | None:
    if "/" in name:
        return name if Path(name).is_file() and os.access(name, os.X_OK) else None
    for directory in os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin").split(":"):
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _docker_bin() -> str:
    return _which(DOCKER) or _which("docker") or DOCKER


def _run(
    argv: list[str],
    timeout: int = 30,
    *,
    check: bool = False,
    max_output: int = 200_000,
    env: dict[str, str] | None = None,
    keep: str = "tail",
) -> dict[str, Any]:
    """Run argv and capture output.

    `keep` selects which end survives truncation. Logs want the tail; listings
    that put the most important rows first (ps --sort) must keep the head, or
    the header row and top entries are silently discarded.
    """

    def clip(text: str | None) -> str:
        text = text or ""
        return text[:max_output] if keep == "head" else text[-max_output:]

    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
        result = {
            "exit": proc.returncode,
            "stdout": clip(proc.stdout),
            "stderr": clip(proc.stderr),
        }
        if check and proc.returncode:
            result["error"] = "command_failed"
        return result
    except subprocess.TimeoutExpired as exc:
        return {
            "exit": None,
            "error": "timeout",
            "stdout": clip(exc.stdout) if isinstance(exc.stdout, str) else "",
            "stderr": clip(exc.stderr) if isinstance(exc.stderr, str) else "",
        }
    except OSError as exc:
        return {"exit": None, "error": str(exc), "stdout": "", "stderr": ""}


def _json_lines(text: str) -> list[Any]:
    rows: list[Any] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            rows.append({"raw": line})
    return rows


def _docker_json(args: list[str], timeout: int = 30) -> list[Any] | dict[str, Any]:
    result = _run([_docker_bin(), *args], timeout=timeout)
    if result["exit"] != 0:
        raise RuntimeError(result["stderr"] or result.get("error") or "docker command failed")
    text = result["stdout"].strip()
    if not text:
        return []
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return _json_lines(text)


def _proc_file(name: str) -> Path:
    return HOST_PROC / name.lstrip("/")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _number(value: str) -> int | float | str | None:
    value = value.strip()
    if value in {"", "N/A", "[N/A]", "Not Supported"}:
        return None
    try:
        return float(value) if "." in value else int(value)
    except ValueError:
        return value


def _norm_mount(mount: str) -> str:
    mount = mount.replace("\\040", " ").replace("\\011", "\t").replace("\\x20", " ").replace("\\x09", "\t")
    mount = mount.strip()
    if not mount:
        return ""
    if mount != "/":
        mount = mount.rstrip("/")
    return mount or "/"


def _mount_contains(mount: str, path: str) -> bool:
    mount_n = _norm_mount(mount)
    path_n = _norm_mount(path)
    if not mount_n or not path_n:
        return False
    if mount_n == "/":
        return path_n.startswith("/")
    return path_n == mount_n or path_n.startswith(mount_n + "/")


def _longest_mount(path: str, mountpoints: list[str]) -> str | None:
    best: str | None = None
    best_len = -1
    for mount in mountpoints:
        mount_n = _norm_mount(mount)
        if mount_n and _mount_contains(mount_n, path) and len(mount_n) > best_len:
            best = mount_n
            best_len = len(mount_n)
    return best


def _mountpoints_from_rows(rows: list[dict[str, Any]]) -> list[str]:
    points: list[str] = []
    seen: set[str] = set()
    for row in rows:
        mount = _norm_mount(str(row.get("mountpoint") or ""))
        if mount and mount not in seen:
            seen.add(mount)
            points.append(mount)
    return points


def _read_host_mountpoints() -> list[str]:
    # PID 1's table is the host's under pid:host. The container's own table
    # lists a bind of an unmounted directory (such as /media/6TB) as a mount.
    return _mountpoints_from_rows(_mount_rows())


def _in_container() -> bool:
    return Path("/.dockerenv").is_file() or Path("/run/.containerenv").is_file()


def _is_media_path(path: str) -> bool:
    parts = [part for part in _norm_mount(path).split("/") if part]
    return "media" in parts or "mnt" in parts


def _usage_fields(st: Any) -> dict[str, int | float]:
    total = int(st.f_frsize) * int(st.f_blocks)
    free = int(st.f_frsize) * int(st.f_bavail)
    used = total - free
    return {
        "total_b": total,
        "used_b": used,
        "free_b": free,
        "used_pct": round(used * 100 / total, 1) if total else 0.0,
    }


def _findmnt_target(path: str, *, host_namespace: bool) -> str | None:
    """findmnt -T. In a container this must run in the host mount namespace.

    Container-local findmnt reports the Docker bind of /media/6TB as TARGET
    /media/6TB. The host's findmnt reports TARGET /, the filesystem that is
    actually full.
    """
    if host_namespace:
        nsenter = _nsenter_bin()
        if not nsenter:
            return None
        argv = [
            nsenter,
            "--target",
            "1",
            "--mount",
            "--",
            "/usr/bin/findmnt",
            "-T",
            path,
            "-n",
            "-o",
            "TARGET",
        ]
    else:
        binary = _which("findmnt")
        if not binary:
            return None
        argv = [binary, "-T", path, "-n", "-o", "TARGET"]
    result = _run(argv, timeout=5)
    if result.get("exit") != 0:
        return None
    lines = [line.strip() for line in (result.get("stdout") or "").splitlines() if line.strip()]
    if not lines:
        return None
    # Stacked mounts (autofs under cifs) share a target. The last line is the top.
    return _norm_mount(lines[-1])


def _mount_by_device(path: str) -> str | None:
    """Walk parents with os.path.ismount. Wrong inside a container: a bind of an
    unmounted host directory has a different device from its parent there.
    """
    current = _norm_mount(os.path.abspath(path))
    try:
        if not os.path.exists(current):
            return None
    except OSError:
        return None
    while True:
        if os.path.ismount(current):
            return _norm_mount(current)
        parent = _norm_mount(os.path.dirname(current))
        if parent == current:
            return None
        current = parent


def _resolve_real_mount(path: str, mountpoints: list[str] | None = None) -> str | None:
    norm = _norm_mount(os.path.abspath(path))
    if mountpoints is not None:
        return _longest_mount(norm, mountpoints)
    if _in_container():
        via = _findmnt_target(norm, host_namespace=True)
        if via:
            return via
    found = _longest_mount(norm, _read_host_mountpoints())
    if found is not None:
        return found
    via = _findmnt_target(norm, host_namespace=_in_container())
    if via:
        return via
    if not _in_container():
        return _mount_by_device(norm)
    return None


def _path_on_host(path: str) -> bool:
    try:
        if os.path.exists(path):
            return True
    except OSError:
        pass
    if not path.startswith("/"):
        return False
    roots = ["/proc/1/root"]
    host_root = str(HOST_PROC / "1" / "root")
    if host_root not in roots:
        roots.append(host_root)
    for root in roots:
        try:
            if os.path.exists(root + path):
                return True
        except OSError:
            continue
    return False


def _host_root_vfs() -> Any | None:
    """statvfs of the host's `/`.

    The sidecar's own `/` is the container overlay, which on this estate lives
    on /media/4TB, so os.statvfs('/') never describes the host root NVMe.
    """
    try:
        local_dev = os.stat("/").st_dev
    except OSError:
        local_dev = None
    candidates = ["/proc/1/root"]
    host_root = str(HOST_PROC / "1" / "root")
    if host_root not in candidates:
        candidates.append(host_root)
    saw_same_device = False
    for candidate in candidates:
        try:
            dev = os.stat(candidate).st_dev
        except OSError:
            continue
        if local_dev is not None and dev == local_dev:
            saw_same_device = True
            continue
        try:
            return os.statvfs(candidate)
        except OSError:
            continue
    if saw_same_device or not _in_container():
        try:
            return os.statvfs("/")
        except OSError:
            return None
    parsed = _statvfs_via_nsenter("/")
    if parsed is not None:
        return parsed
    try:
        return os.statvfs("/")
    except OSError:
        return None


def _statvfs_via_nsenter(path: str) -> Any | None:
    nsenter = _nsenter_bin()
    if not nsenter:
        return None
    result = _run(
        [nsenter, "--target", "1", "--mount", "--", "/usr/bin/stat", "-f", "-c", "%S %b %a", path],
        timeout=5,
    )
    if result.get("exit") != 0:
        return None
    parts = (result.get("stdout") or "").split()
    if len(parts) < 3:
        return None
    try:
        frsize, blocks, bavail = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    return SimpleNamespace(f_frsize=frsize, f_blocks=blocks, f_bavail=bavail)


def _host_root_disk_row() -> dict[str, Any]:
    st = _host_root_vfs()
    if st is None:
        return {"path": "/", "mounted": False, "real_mount": "/", "error": "unreadable"}
    return {"path": "/", "mounted": True, "real_mount": "/", **_usage_fields(st)}


def _statvfs(path: str, *, mountpoints: list[str] | None = None) -> dict[str, Any]:
    """Usage for one configured path, labeled only when that path is a real mount.

    An existing directory that is not a mount point (unmounted /media/6TB on
    the host root) must not inherit the parent filesystem's used_pct. Callers
    inside the container pass no mount table so resolution uses host findmnt.
    """
    norm = _norm_mount(os.path.abspath(path))
    if not _path_on_host(norm):
        try:
            os.statvfs(norm)
        except OSError as exc:
            return {"path": path, "error": str(exc), "mounted": False}
        return {"path": path, "error": "unreadable", "mounted": False}

    real = _resolve_real_mount(norm, mountpoints)
    real_norm = _norm_mount(real) if real else None
    if real_norm is not None and real_norm == norm:
        err = "unreadable"
        if norm == "/":
            st = _host_root_vfs()
        else:
            try:
                st = os.statvfs(norm)
                err = ""
            except OSError as exc:
                st = _statvfs_via_nsenter(norm)
                err = str(exc)
        if st is None:
            return {"path": path, "error": err or "unreadable", "mounted": False, "real_mount": real_norm}
        return {"path": path, "mounted": True, "real_mount": norm, **_usage_fields(st)}

    row: dict[str, Any] = {
        "path": path,
        "mounted": False,
        "real_mount": real_norm,
        "used_pct": None,
    }
    if _is_media_path(norm):
        row["missing_drive"] = True
    return row


def _disk_rows(paths: list[str] | None = None) -> list[dict[str, Any]]:
    """One row per configured path, plus host `/` once when it was not configured."""
    chosen = list(paths) if paths is not None else list(DISK_PATHS)
    rows = [_statvfs(path) for path in chosen]
    has_root = any(
        row.get("path") == "/" and row.get("mounted") is True and row.get("used_pct") is not None
        for row in rows
    )
    if has_root:
        return rows
    root = _host_root_disk_row()
    if root.get("used_pct") is not None:
        rows = [row for row in rows if row.get("path") != "/"]
        rows.append(root)
        return rows
    if not any(row.get("path") == "/" for row in rows):
        rows.append(root)
    return rows


def _cpu_times() -> tuple[int, int]:
    line = _read_text(_proc_file("stat")).splitlines()
    fields = line[0].split()[1:] if line and line[0].startswith("cpu ") else []
    values = [int(v) for v in fields if v.isdigit()]
    idle = sum(values[3:5]) if len(values) >= 5 else (values[3] if len(values) > 3 else 0)
    return sum(values), idle


def _cpu_pct() -> float | None:
    total1, idle1 = _cpu_times()
    time.sleep(0.12)
    total2, idle2 = _cpu_times()
    delta = total2 - total1
    return round(100.0 * (delta - (idle2 - idle1)) / delta, 1) if delta > 0 else None


def _package_temperature() -> float | None:
    """Prefer x86_pkg_temp / Tctl; skip zero/nonsense readings."""
    candidates: list[tuple[int, float]] = []
    for base in Path("/sys/class/hwmon").glob("hwmon*"):
        name = _read_text(base / "name").strip().lower()
        for source in sorted(base.glob("temp*_input")):
            label = _read_text(source.with_name(source.name.replace("_input", "_label"))).strip().lower()
            blob = f"{name} {label}"
            try:
                raw = float(_read_text(source).strip())
            except ValueError:
                continue
            celsius = raw / 1000.0 if raw > 500 else raw
            if celsius <= 0 or celsius > 125:
                continue
            priority = 99
            if "x86_pkg_temp" in label or "package id" in label or label == "tctl":
                priority = 0
            elif "package" in blob or "tctl" in blob:
                priority = 1
            elif "coretemp" in name or "k10temp" in name:
                priority = 2
            elif "cpu" in blob:
                priority = 3
            else:
                continue
            candidates.append((priority, round(celsius, 1)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _host_ns_argv(argv: list[str]) -> list[str]:
    """Prefix argv to run inside the host's mount+uts+net namespaces.

    The sidecar sits on a Docker bridge, so its own net namespace shows only
    lo+eth0 and its uts namespace reports the container id. With pid:host,
    /proc/1 is the host init, so entering its namespaces makes ip / hostname /
    ss / ethtool reflect the real host. --mount also gives the host's binaries,
    so we do not depend on iproute2 being present in the image.
    """
    nsenter = _nsenter_bin()
    if nsenter:
        return [nsenter, "--target", "1", "--mount", "--uts", "--net", "--", *argv]
    return argv


def _interfaces() -> list[dict[str, Any]]:
    ip = _which("ip") or "/usr/sbin/ip"
    if ip:
        # Host namespace: the container has no addresses of interest, and older
        # builds fell back to /sys (names only, addresses:[]) because no ip
        # binary was present. Running the host's ip in the host net ns fixes both.
        result = _run(_host_ns_argv([ip, "-j", "addr"]), timeout=8)
        if result["exit"] == 0:
            try:
                data = json.loads(result["stdout"])
                return [
                    {
                        "name": row.get("ifname"),
                        "state": row.get("operstate"),
                        "mtu": row.get("mtu"),
                        "addresses": [
                            {
                                "family": addr.get("family"),
                                "address": addr.get("local"),
                                "prefixlen": addr.get("prefixlen"),
                                "scope": addr.get("scope"),
                            }
                            for addr in row.get("addr_info", [])
                        ],
                    }
                    for row in data
                ]
            except (json.JSONDecodeError, TypeError):
                pass
    rows = []
    for iface in sorted(Path("/sys/class/net").glob("*")):
        rows.append(
            {
                "name": iface.name,
                "state": _read_text(iface / "operstate").strip(),
                "mtu": _number(_read_text(iface / "mtu")),
                "mac": _read_text(iface / "address").strip(),
                "addresses": [],
            }
        )
    return rows


def _unhealthy_containers() -> list[dict[str, str]]:
    result = _run(
        [_docker_bin(), "ps", "--filter", "health=unhealthy", "--format", "{{.Names}}\t{{.Status}}"],
        timeout=12,
    )
    if result["exit"] != 0:
        return []
    return [
        {"name": parts[0], "status": parts[1] if len(parts) > 1 else ""}
        for line in result["stdout"].splitlines()
        if (parts := line.split("\t", 1))
    ]


def host_summary() -> dict[str, Any]:
    mem: dict[str, str] = {}
    for line in _read_text(_proc_file("meminfo")).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            mem[key] = value.strip()
    load = _read_text(_proc_file("loadavg")).split()[:3]
    uptime = _read_text(_proc_file("uptime")).split()
    return {
        "loadavg": [_number(v) for v in load],
        "mem_total": mem.get("MemTotal"),
        "mem_available": mem.get("MemAvailable"),
        "swap_total": mem.get("SwapTotal"),
        "swap_free": mem.get("SwapFree"),
        "uptime_s": _number(uptime[0]) if uptime else None,
        "disks": _disk_rows(),
        "cpu_pct": _cpu_pct(),
        "package_temp_c": _package_temperature(),
        "ifaces": _interfaces(),
        "unhealthy_containers": _unhealthy_containers(),
        "ts": time.time(),
    }


def host_gpu() -> dict[str, Any]:
    smi = _which(NVIDIA_SMI) or _which("nvidia-smi")
    if not smi:
        return {"unavailable": True, "reason": "nvidia-smi_missing", "gpus": [], "processes": []}
    fields = (
        "index,uuid,name,utilization.gpu,memory.used,memory.total,"
        "temperature.gpu,fan.speed,power.draw,power.limit"
    )
    result = _run([smi, f"--query-gpu={fields}", "--format=csv,noheader,nounits"], timeout=12)
    if result["exit"] != 0:
        return {"unavailable": True, "reason": result["stderr"], "gpus": [], "processes": []}
    gpus = []
    keys = [
        "index",
        "uuid",
        "name",
        "util_pct",
        "mem_used_mib",
        "mem_total_mib",
        "temp_c",
        "fan_pct",
        "power_draw_w",
        "power_limit_w",
    ]
    for line in result["stdout"].splitlines():
        values = [v.strip() for v in line.split(",")]
        if len(values) == len(keys):
            gpus.append(dict(zip(keys, (_number(v) for v in values))))
    process_result = _run(
        [
            smi,
            "--query-compute-apps=gpu_uuid,pid,process_name,used_memory",
            "--format=csv,noheader,nounits",
        ],
        timeout=10,
    )
    processes = []
    if process_result["exit"] == 0:
        for line in process_result["stdout"].splitlines():
            values = [v.strip() for v in line.split(",", 3)]
            if len(values) == 4:
                processes.append(
                    {
                        "gpu_uuid": values[0],
                        "pid": _number(values[1]),
                        "process_name": values[2],
                        "used_memory_mib": _number(values[3]),
                    }
                )
    if not processes:
        pmon = _run([smi, "pmon", "-c", "1"], timeout=10)
        if pmon["exit"] == 0:
            for line in pmon["stdout"].splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    parts = line.split()
                    if len(parts) >= 8 and parts[1] != "-":
                        processes.append(
                            {
                                "gpu_index": _number(parts[0]),
                                "pid": _number(parts[1]),
                                "type": parts[2],
                                "sm_pct": _number(parts[3]),
                                "mem_pct": _number(parts[4]),
                                "process_name": parts[-1],
                            }
                        )
    return {"unavailable": False, "gpus": gpus, "processes": processes, "ts": time.time()}


def _mount_rows() -> list[dict[str, Any]]:
    rows = []
    # PID 1's table is the host's (pid:host); the plain /hostproc/mounts resolves
    # to the sidecar's own namespace and shows the container overlay for "/".
    host_init = HOST_PROC / "1" / "mounts"
    text = _read_text(host_init) or _read_text(_proc_file("mounts"))
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        device, mountpoint, fstype, options = parts[:4]
        mountpoint = mountpoint.replace("\\040", " ").replace("\\011", "\t")
        rows.append(
            {
                "device": device.replace("\\040", " "),
                "mountpoint": mountpoint,
                "fstype": fstype,
                "options": options.split(","),
            }
        )
    return rows


def host_mounts() -> dict[str, Any]:
    mounts = _mount_rows()
    by_path = {row["mountpoint"]: row for row in mounts}
    interesting = []
    for path in DISK_PATHS:
        usage = _statvfs(path)
        best = max(
            (
                row
                for row in mounts
                if path == row["mountpoint"] or path.startswith(row["mountpoint"].rstrip("/") + "/")
            ),
            key=lambda row: len(row["mountpoint"]),
            default=None,
        )
        interesting.append({**usage, "mount": best})
    return {"mounts": mounts, "interesting": interesting, "ts": time.time()}


def host_smart() -> dict[str, Any]:
    ctl = _which(SMARTCTL) or _which("smartctl")
    mounts = host_mounts()["interesting"]
    # Carry an explicit reachability flag and a flat fstype — the UI shows these
    # as OK/down and cannot infer either from a bare statvfs row.
    nas_mounts = [
        {
            **row,
            "ok": "error" not in row and row.get("mount") is not None,
            "fstype": (row.get("mount") or {}).get("fstype"),
        }
        for row in mounts
        if row["path"].startswith(("/media/raid", "/mnt", "/nas"))
    ]
    if not ctl:
        return {
            "unavailable": True,
            "reason": "smartctl_missing",
            "disks": [],
            "nas_mounts": nas_mounts,
        }
    scan = _run([ctl, "--scan-open"], timeout=15)
    if scan["exit"] not in (0, 2):
        scan = _run([ctl, "--scan"], timeout=15)
    disks = []
    for line in scan["stdout"].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        device = parts[0]
        extra = parts[1 : parts.index("#")] if "#" in parts else parts[1:]
        detail = _run([ctl, "-a", *extra, device], timeout=25, max_output=100_000)
        text = detail["stdout"] + "\n" + detail["stderr"]
        health = "UNKNOWN"
        if re.search(r"(overall-health.*PASSED|SMART Health Status:\s*OK)", text, re.I):
            health = "PASS"
        elif re.search(r"(overall-health.*FAILED|SMART Health Status:\s*(?!OK)\S+)", text, re.I):
            health = "FAIL"

        def match(patterns: list[str]) -> str | None:
            for pattern in patterns:
                found = re.search(pattern, text, re.I | re.M)
                if found:
                    return found.group(1).strip()
            return None

        # ATA attribute rows put the raw value last: "  9 Power_On_Hours … -   60404".
        # Patterns stay anchored to a single line — `\s` spans newlines, so an
        # unanchored trailing `(\d+)` picks up the *next* attribute's ID instead.
        temp = match(
            [
                r"^\s*\d+\s+Temperature_Celsius\b.*?-\s+(\d+)",
                r"^\s*\d+\s+Airflow_Temperature_Cel\b.*?-\s+(\d+)",
                r"^Temperature:\s+(\d+)\s+Celsius",
                r"^Current Drive Temperature:\s+(\d+)",
                r"^Current Temperature:\s+(\d+)",
            ]
        )
        hours = match(
            [
                # raw value is the last column; some drives write "9184h+00m+00.000s"
                r"^\s*\d+\s+Power_On_Hours\b[^\n]*?[-\s](\d+)(?:h\+\S*)?\s*$",
                r"^Power On Hours:\s+([\d,]+)",
                r"^Accumulated power on time, hours:minutes\s+(\d+):",
            ]
        )
        # Wear counters. A drive can report SMART "PASSED" while quietly
        # reallocating sectors — /dev/sda on this host reads 1072 — so these are
        # the numbers that actually predict failure. Same single-line anchoring
        # as the value patterns above: the raw count is the last column of the
        # ATA attribute row. SCSI drives surface an equivalent under a
        # "grown defect list" line.
        def sector_count(*names: str) -> int | float | str | None:
            row = match([rf"^\s*\d+\s+(?:{'|'.join(names)})\b[^\n]*?[-\s](\d+)\s*$"])
            return _number(row) if row is not None else None

        reallocated = sector_count("Reallocated_Sector_Ct", "Reallocated_Event_Count")
        pending = sector_count("Current_Pending_Sector")
        uncorrectable = sector_count("Offline_Uncorrectable", "Reported_Uncorrect")
        if reallocated is None:
            grown = match([r"^Elements in grown defect list:\s+(\d+)"])
            reallocated = _number(grown) if grown is not None else None
        disks.append(
            {
                "device": device,
                "health": health,
                "model": match(
                    [
                        r"Device Model:\s*(.+)",
                        r"Model Number:\s*(.+)",
                        r"Product:\s*(.+)",
                    ]
                ),
                "temp_c": _number(temp or ""),
                "power_on_hours": _number((hours or "").replace(",", "")),
                # Kept flat and top-level because both the health rule
                # (services/health.js) and the Ops SMART-trend columns read them
                # directly off each disk row.
                "reallocated": reallocated,
                "pending": pending,
                "uncorrectable": uncorrectable,
                "smartctl_exit": detail["exit"],
            }
        )
    return {"unavailable": False, "disks": disks, "nas_mounts": nas_mounts, "ts": time.time()}


def _fan_helper() -> str | None:
    return _which(FAN_HELPER) or _which("gpu-fan-helper.py")


def _fan_cmd(*args: str) -> list[str] | None:
    """Prefer host python+helper via nsenter (has pynvml); fall back to container python."""
    nsenter = _nsenter_bin()
    if nsenter and Path("/proc/1/ns/mnt").exists():
        return [
            nsenter,
            "--mount=/proc/1/ns/mnt",
            "--",
            "/usr/bin/python3",
            HOST_FAN_HELPER,
            *args,
        ]
    helper = _fan_helper()
    if not helper:
        return None
    return ["python3", helper, *args]


def host_fan_get() -> dict[str, Any]:
    cmd = _fan_cmd("status")
    if not cmd:
        return {"unavailable": True, "reason": "fan_helper_missing"}
    result = _run(cmd, timeout=15)
    if result["exit"] != 0:
        return {"unavailable": True, "reason": result["stderr"] or result.get("error")}
    try:
        payload = json.loads(result["stdout"])
    except json.JSONDecodeError:
        payload = {"raw": result["stdout"].strip()}
    return {"unavailable": False, "status": payload, "ts": time.time()}


def host_fan_set(body: dict[str, Any]) -> dict[str, Any]:
    op = str(body.get("op") or "")
    if op == "set-auto":
        args: list[str] = ["set-auto"]
    elif op in {"set-all-speeds", "set-speed"}:
        try:
            speed = int(body.get("speed"))
            fan = int(body.get("fan", -1))
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid_fan_or_speed", "http": 400}
        if not 20 <= speed <= 100:
            return {"ok": False, "error": "speed_must_be_20_to_100", "http": 400}
        args = [op, str(speed)] if op == "set-all-speeds" else [op, str(fan), str(speed)]
        if op == "set-speed" and fan < 0:
            return {"ok": False, "error": "fan_index_required", "http": 400}
    else:
        return {"ok": False, "error": "invalid_op", "http": 400}
    cmd = _fan_cmd(*args)
    if not cmd:
        return {"ok": False, "error": "fan_helper_missing", "http": 503}
    result = _run(cmd, timeout=20)
    audit(f"fan op={op} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "op": op, **result}


def host_chassis_fan() -> dict[str, Any]:
    return _chassis().status()


def host_chassis_fan_set(body: dict[str, Any]) -> dict[str, Any]:
    return _chassis().mutate(body)


def host_chassis_fan_history(minutes: int = 60) -> dict[str, Any]:
    return _chassis().history(minutes)


def _chassis() -> ChassisFanController:
    global _CHASSIS
    if _CHASSIS is None:
        _CHASSIS = ChassisFanController(
            OPS_ROOT,
            read_text=_read_text,
            number=_number,
            run=_run,
            nsenter_bin=_nsenter_bin,
            audit=audit,
            fan_set=host_fan_set,
            gpu_status=host_gpu,
        )
    return _CHASSIS


def host_packages() -> dict[str, Any]:
    nsenter = _nsenter_bin()
    if nsenter:
        result = _run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/apt", "list", "--upgradable"],
            timeout=60,
            max_output=150_000,
        )
        held_result = _run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/apt-mark", "showhold"],
            timeout=30,
        )
    else:
        apt = _which("apt")
        if not apt:
            return {"unavailable": True, "reason": "apt_missing", "packages": []}
        result = _run([apt, "list", "--upgradable"], timeout=60, max_output=150_000)
        held_result = _run([_which("apt-mark") or "apt-mark", "showhold"], timeout=30)
    held = {
        line.strip()
        for line in (held_result.get("stdout") or "").splitlines()
        if line.strip()
    }
    packages = []
    for line in result["stdout"].splitlines():
        if not line or line.startswith("Listing"):
            continue
        match = re.match(r"([^/]+)/(\S+)\s+(\S+)\s+(\S+)(?:\s+\[upgradable from: (.+)\])?", line)
        packages.append(
            {
                "name": match.group(1),
                "suite": match.group(2),
                "new_version": match.group(3),
                "arch": match.group(4),
                "old_version": match.group(5),
                "held": match.group(1) in held,
            }
            if match
            else {"raw": line}
        )
    return {
        "unavailable": result["exit"] != 0,
        "packages": packages,
        "held": sorted(held),
        "exit": result["exit"],
        "error": result["stderr"] or result.get("error"),
        "ts": time.time(),
    }


def host_package_hold(body: dict[str, Any]) -> dict[str, Any]:
    package = str(body.get("package") or "")
    hold = bool(body.get("hold", True))
    if not PKG_RE.fullmatch(package):
        return {"ok": False, "error": "invalid_package", "http": 400}
    # Only allow hold/unhold for packages that appear in upgradable or held lists.
    inventory = host_packages()
    known = {p.get("name") for p in inventory.get("packages") or [] if isinstance(p, dict)}
    known.update(inventory.get("held") or [])
    if package not in known:
        # Also accept exact installed name via dpkg -s
        nsenter = _nsenter_bin()
        check = (
            _run([nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/dpkg-query", "-W", "-f=${Package}", package], timeout=10)
            if nsenter
            else _run(["dpkg-query", "-W", "-f=${Package}", package], timeout=10)
        )
        if (check.get("stdout") or "").strip() != package:
            return {"ok": False, "error": "package_not_installed", "http": 404}
    action = "hold" if hold else "unhold"
    nsenter = _nsenter_bin()
    argv = (
        [nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/apt-mark", action, package]
        if nsenter
        else ["apt-mark", action, package]
    )
    result = _run(argv, timeout=30)
    audit(f"package {action} package={package} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "package": package, "hold": hold, **result}


def host_processes() -> dict[str, Any]:
    """Top processes by CPU.

    Fixed `-o` columns instead of parsing the `ps aux` header: on a busy host
    the output exceeds the truncation cap, and keeping the head is what makes
    the highest-CPU rows (the point of this view) survive.
    """
    args = ["-eo", "pid,user:24,pcpu,pmem,rss,comm,args", "--sort=-pcpu", "--no-headers"]
    nsenter = _nsenter_bin()
    if nsenter:
        result = _run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/bin/ps", *args],
            timeout=10,
            max_output=100_000,
            keep="head",
        )
    else:
        ps = _which("ps")
        if not ps:
            return {"unavailable": True, "reason": "ps_missing", "processes": []}
        result = _run([ps, *args], timeout=10, max_output=100_000, keep="head")
    processes = []
    for line in result["stdout"].splitlines()[:25]:
        values = line.split(None, 6)
        if len(values) < 7:
            continue
        processes.append(
            {
                "pid": _number(values[0]),
                "user": values[1],
                "cpu": _number(values[2]),
                "mem": _number(values[3]),
                "rss_kb": _number(values[4]),
                "name": values[5],
                "command": values[6],
            }
        )
    return {"unavailable": result["exit"] != 0, "processes": processes, "ts": time.time()}


def _nsenter_bin() -> str | None:
    path = _which("nsenter") or "/usr/bin/nsenter"
    return path if Path(path).is_file() else None


def _systemctl_argv(*args: str, unit: str | None = None) -> list[str] | None:
    """Run host systemctl via mount-namespace enter.

    Container systemctl sees /.dockerenv and refuses ("Running in chroot")
    even with pid: host and /run mounted. Host binary under host mount ns works.
    """
    nsenter = _nsenter_bin()
    if not nsenter:
        return None
    host_systemctl = "/bin/systemctl"
    cmd = [nsenter, "--mount=/proc/1/ns/mnt", "--", host_systemctl]
    if unit and unit in SYSTEMD_USER_UNITS:
        cmd += [f"--machine={SYSTEMD_USER}@", "--user"]
    cmd.extend(args)
    return cmd


def host_systemd() -> dict[str, Any]:
    if not _nsenter_bin():
        return {"unavailable": True, "reason": "nsenter_missing", "units": []}
    units = []
    for unit in SYSTEMD_ALLOW:
        active_cmd = _systemctl_argv("is-active", unit, unit=unit)
        enabled_cmd = _systemctl_argv("is-enabled", unit, unit=unit)
        if not active_cmd or not enabled_cmd:
            continue
        active = _run(active_cmd, timeout=8)
        enabled = _run(enabled_cmd, timeout=8)
        units.append(
            {
                "unit": unit,
                "active": active["stdout"].strip() or "unknown",
                "enabled": enabled["stdout"].strip() or "unknown",
                "restartable": True,
                "user": unit in SYSTEMD_USER_UNITS,
            }
        )
    return {"unavailable": False, "units": units, "items": units, "ts": time.time()}


def host_cron() -> dict[str, Any]:
    root_lines: list[str] = []
    error = None
    nsenter = _nsenter_bin()
    if nsenter:
        result = _run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/crontab", "-l", "-u", "root"],
            timeout=8,
        )
    else:
        crontab = _which("crontab")
        result = _run([crontab, "-l", "-u", "root"], timeout=8) if crontab else {"exit": 127, "stdout": "", "stderr": "crontab_missing"}
    if result["exit"] == 0:
        root_lines = [
            line for line in result["stdout"].splitlines() if line.strip() and not line.lstrip().startswith("#")
        ]
    elif "no crontab" not in (result.get("stderr") or "").lower():
        error = (result.get("stderr") or "").strip() or None
    cron_d = []
    # Prefer host cron.d via nsenter listing when available
    if nsenter:
        listing = _run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/bin/ls", "-1", "/etc/cron.d"],
            timeout=8,
        )
        if listing["exit"] == 0:
            cron_d = sorted(
                name for name in listing["stdout"].splitlines() if name and not name.startswith(".")
            )
    if not cron_d:
        cron_dir = Path("/etc/cron.d")
        if cron_dir.is_dir():
            cron_d = sorted(p.name for p in cron_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    return {
        "root_crontab": root_lines,
        "root_crontab_raw": result["stdout"] if result["exit"] == 0 else "",
        "cron_d_files": cron_d,
        "error": error,
        "ts": time.time(),
    }


def host_cron_save(body: dict[str, Any]) -> dict[str, Any]:
    """Replace the root crontab after a backup + syntax sanity check."""
    text = body.get("crontab")
    if not isinstance(text, str):
        return {"ok": False, "error": "crontab_must_be_string", "http": 400}
    if len(text) > 200_000:
        return {"ok": False, "error": "crontab_too_large", "http": 400}
    # A crontab command line is inherently a shell command, so blocking shell
    # metacharacters would be both wrong and (as this previously did, testing
    # only for NUL) cosmetic. What actually corrupts the crontab file or injects
    # via a terminal is a control character, so reject those (tab and newline
    # excepted) across the whole document.
    if any((ord(ch) < 0x20 and ch not in "\t\n\r") or ord(ch) == 0x7f for ch in text):
        return {"ok": False, "error": "control_characters_not_allowed", "http": 400}
    backup_dir = OPS_ROOT / "state" / "cron-backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    current = host_cron()
    backup_path = backup_dir / f"root-{stamp}.crontab"
    try:
        backup_path.write_text(current.get("root_crontab_raw") or "", encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"backup_failed:{exc}", "http": 500}
    nsenter = _nsenter_bin()
    # Pipe new crontab into crontab -
    if nsenter:
        proc = subprocess.run(
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/usr/bin/crontab", "-", "-u", "root"],
            input=text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
            check=False,
        )
    else:
        crontab = _which("crontab")
        if not crontab:
            return {"ok": False, "error": "crontab_missing", "http": 503}
        proc = subprocess.run(
            [crontab, "-", "-u", "root"],
            input=text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
            check=False,
        )
    audit(f"cron save exit={proc.returncode} backup={backup_path.name}")
    return {
        "ok": proc.returncode == 0,
        "backup": str(backup_path),
        "exit": proc.returncode,
        "stderr": (proc.stderr or "")[-2000:],
        "stdout": (proc.stdout or "")[-2000:],
    }


def _name_matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def _name_denied(name: str) -> bool:
    return _name_matches(name, CONTAINER_DENY)


def _name_allowed(name: str) -> bool:
    return not _name_denied(name) and _name_matches(name, CONTAINER_ALLOW)


def _name_log_allowed(name: str) -> bool:
    return not _name_denied(name) and _name_matches(name, CONTAINER_LOG_ALLOW)


def containers() -> dict[str, Any]:
    stats: dict[str, dict[str, str]] = {}
    stat_result = _run(
        [_docker_bin(), "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"],
        timeout=25,
    )
    for line in stat_result["stdout"].splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            stats[parts[0]] = {"cpu": parts[1], "mem": parts[2]}
    result = _run([_docker_bin(), "ps", "-a", "--format", "{{json .}}"], timeout=25)
    if result["exit"] != 0:
        return {"ok": False, "error": result["stderr"], "containers": [], "counts": {}}
    rows = []
    counts = {"running": 0, "exited": 0, "paused": 0, "unhealthy": 0, "other": 0, "total": 0}
    for item in _json_lines(result["stdout"]):
        if not isinstance(item, dict):
            continue
        name = str(item.get("Names") or item.get("Name") or "").lstrip("/").split(",")[0]
        state = str(item.get("State") or item.get("Status") or "unknown").lower()
        status = "running" if "running" in state else "exited" if "exited" in state else "paused" if "paused" in state else "other"
        status_raw = str(item.get("Status") or "")
        health, uptime = parse_container_status(status_raw)
        counts[status] += 1
        counts["total"] += 1
        if health == "unhealthy":
            counts["unhealthy"] += 1
        labels = item.get("Labels") or ""
        label_map = {}
        if isinstance(labels, str):
            label_map = dict(part.split("=", 1) for part in labels.split(",") if "=" in part)
        elif isinstance(labels, dict):
            label_map = labels
        rows.append(
            {
                "name": name,
                "id": str(item.get("ID") or item.get("Id") or "")[:12],
                "status": status,
                "status_raw": status_raw,
                "health": health,
                "uptime": uptime,
                "image": item.get("Image"),
                "project": label_map.get("com.docker.compose.project", ""),
                "service": label_map.get("com.docker.compose.service", ""),
                "ports": item.get("Ports") or "",
                "cpu": stats.get(name, {}).get("cpu", ""),
                "mem": stats.get(name, {}).get("mem", ""),
                "mutable": _name_allowed(name),
                "loggable": _name_log_allowed(name),
            }
        )
    return {"ok": True, "containers": rows, "counts": counts, "ts": time.time()}


def container_logs(name: str, tail: int, since: str | None) -> dict[str, Any]:
    if not _name_log_allowed(name):
        return {"ok": False, "error": "forbidden", "http": 403}
    args = ["logs", "--timestamps", "--tail", str(max(1, min(tail, 2000)))]
    if since:
        if not re.fullmatch(r"[0-9T:+._Z-]{1,40}|[0-9]{1,7}[smhd]", since):
            return {"ok": False, "error": "invalid_since", "http": 400}
        args += ["--since", since]
    result = _run([_docker_bin(), *args, name], timeout=45, max_output=500_000)
    return {
        "ok": result["exit"] == 0,
        "name": name,
        "logs": result["stdout"] + result["stderr"],
        "exit": result["exit"],
    }


def _redact_inspect(value: Any) -> Any:
    if isinstance(value, dict):
        output = {}
        for key, child in value.items():
            if key == "Env" and isinstance(child, list):
                output[key] = [f"{entry.split('=', 1)[0]}=***" for entry in child]
            else:
                output[key] = _redact_inspect(child)
        return output
    if isinstance(value, list):
        return [_redact_inspect(child) for child in value]
    return value


def container_inspect(name: str) -> dict[str, Any]:
    if not _name_log_allowed(name):
        return {"ok": False, "error": "forbidden", "http": 403}
    result = _run([_docker_bin(), "inspect", name], timeout=20)
    if result["exit"] != 0:
        return {"ok": False, "error": result["stderr"], "http": 404}
    try:
        data = json.loads(result["stdout"])
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_docker_json", "http": 502}
    return {"ok": True, "name": name, "inspect": _redact_inspect(data)}


def container_action(name: str, action: str) -> dict[str, Any]:
    if action not in {"start", "stop", "restart", "kill"}:
        return {"ok": False, "error": "invalid_action", "http": 400}
    if not _name_allowed(name):
        audit(f"container {action} name={name} denied")
        return {"ok": False, "error": "forbidden", "http": 403}
    result = _run([_docker_bin(), action, name], timeout=75)
    audit(f"container {action} name={name} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "name": name, "action": action, **result}


def _inspect_container_raw(name: str) -> tuple[dict[str, Any] | None, str | None]:
    result = _run([_docker_bin(), "inspect", name], timeout=20)
    if result["exit"] != 0:
        return None, result["stderr"] or "inspect_failed"
    try:
        rows = json.loads(result["stdout"])
        return rows[0], None
    except (json.JSONDecodeError, IndexError, TypeError):
        return None, "invalid_inspect_json"


def _inspect_container_only(name: str) -> tuple[dict[str, Any] | None, str | None]:
    """Inspect a container by name, never another object type.

    A plain `docker inspect <name>` falls back to an image, network or
    volume of that name when no container has it; during a recreate the
    name is free while the previous container is renamed aside, so the
    by-name lookups there must stay container-typed.

    `--type container` still resolves a unique container id prefix when no
    container has the name, so a hex-only name (`db`) can answer with an
    unrelated container. A row whose Name is not exactly `name` is treated
    as nothing under the name.
    """
    result = _run([_docker_bin(), "inspect", "--type", "container", name], timeout=20)
    if result["exit"] != 0:
        return None, result["stderr"] or "inspect_failed"
    try:
        rows = json.loads(result["stdout"])
        row = rows[0]
    except (json.JSONDecodeError, IndexError, TypeError):
        return None, "invalid_inspect_json"
    if not isinstance(row, dict) or str(row.get("Name") or "").lstrip("/") != name:
        return None, "name_mismatch"
    return row, None


_COMPOSE_PROJECT_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
_COMPOSE_SERVICE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
# Seconds a replacement must stay up before the previous container is dropped.
RECREATE_SETTLE_SECONDS = 3.0


def _compose_recreate_target(
    inspect: dict[str, Any],
) -> tuple[tuple[str, list[Path], str] | None, str | None]:
    """Return (project, every config file, service) from the Compose labels.

    The container was built from the whole file set (base + overrides) in
    one project; recreating it from only the first file, or under another
    project name, would build a different container. Every file must be
    pinned, or nothing runs.
    """
    labels = (inspect.get("Config") or {}).get("Labels") or {}
    if not any(key.startswith("com.docker.compose.") for key in labels):
        return None, None
    project = labels.get("com.docker.compose.project")
    service = labels.get("com.docker.compose.service")
    files = labels.get("com.docker.compose.project.config_files")
    if not project or not service or not files:
        return None, "compose_metadata_incomplete"
    if not _COMPOSE_PROJECT_RE.fullmatch(project) or not _COMPOSE_SERVICE_RE.fullmatch(service):
        return None, "compose_metadata_invalid"
    entries = [entry.strip() for entry in files.split(",")]
    if any(not entry for entry in entries):
        return None, "compose_metadata_invalid"
    resolved: list[Path] = []
    for entry in entries:
        path = _resolve_compose_file(entry)
        if path is None:
            return None, "forbidden_or_missing_file"
        resolved.append(path)
    return (project, resolved, service), None


def _replacement_running(name: str, previous_id: str) -> str | None:
    """Return None when a new container (not the previous one) is up under name."""
    time.sleep(RECREATE_SETTLE_SECONDS)
    current, _error = _inspect_container_only(name)
    if current is None:
        return "replacement_missing"
    if str(current.get("Id") or "") == previous_id:
        return "replacement_not_created"
    state = current.get("State") or {}
    if state.get("Running") is not True or state.get("Restarting"):
        return "replacement_not_running"
    return None


def _restore_previous(name: str, previous_id: str) -> bool:
    """Bring the previous container back under its name. True when it runs.

    A failed replacement under the name is removed only while the previous
    container still exists; if Compose already removed the previous one, the
    failed replacement is all that is left and is kept for the operator.
    """
    previous, _error = _inspect_container_raw(previous_id)
    if previous is None:
        audit(f"container recreate name={name} restore=previous_gone")
        return False
    current, _error = _inspect_container_only(name)
    current_id = str((current or {}).get("Id") or "")
    if current_id and current_id != previous_id:
        removed = _run([_docker_bin(), "rm", "-f", current_id], timeout=30)
        audit(f"container recreate name={name} restore=remove_failed_replacement exit={removed['exit']}")
        if removed["exit"] != 0:
            return False
    if str(previous.get("Name") or "").lstrip("/") != name:
        renamed = _run([_docker_bin(), "rename", previous_id, name], timeout=30)
        audit(f"container recreate name={name} restore=rename exit={renamed['exit']}")
        if renamed["exit"] != 0:
            return False
    if (previous.get("State") or {}).get("Running") is not True:
        started = _run([_docker_bin(), "start", previous_id], timeout=75)
        audit(f"container recreate name={name} restore=start exit={started['exit']}")
        if started["exit"] != 0:
            return False
    return True


_COMPOSE_ORPHAN_RE = re.compile(r"([0-9a-f]{12})_(.+)")
# The Compose labels a stranded `<id12>_<name>` orphan must carry to be
# removed: the same project and service as the container being recreated.
_COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
_COMPOSE_SERVICE_LABEL = "com.docker.compose.service"


def _compose_labels(row: dict[str, Any]) -> dict[str, str]:
    labels = row.get("Labels")
    if isinstance(labels, dict):
        return {str(key): str(value) for key, value in labels.items()}
    if isinstance(labels, str):
        parsed: dict[str, str] = {}
        for part in labels.split(","):
            if "=" in part:
                key, value = part.split("=", 1)
                parsed[key] = value
        return parsed
    return {}


def _remove_compose_orphans(
    name: str,
    previous_id: str,
    project: str | None,
    service: str | None,
) -> list[str]:
    """Remove stopped `<id12>_<name>` Compose leftovers after a failed recreate.

    Compose renames the old container to `<id12>_<name>` before creating its
    replacement; when `up` fails or times out that renamed copy can be
    stranded. It is removed only when the listing row, re-checked with a
    container-typed inspect, agrees on every point: the name is exactly
    `<12 hex>_<name>`, the id starts with those 12 hex characters, the
    container is not running, and the Compose project/service labels match
    the recreated container's. The previous container and whatever is now
    under `name` are never touched, not even when they still sit under the
    orphan pattern because the restore failed.
    """
    removed: list[str] = []
    listing = _run([_docker_bin(), "ps", "-a", "--format", "{{json .}}"], timeout=25)
    if listing["exit"] != 0:
        audit(f"container recreate name={name} orphan_cleanup=list_failed exit={listing['exit']}")
        return removed
    for row in _json_lines(listing.get("stdout") or ""):
        if not isinstance(row, dict):
            continue
        entry_name = str(row.get("Names") or row.get("Name") or "").lstrip("/")
        match = _COMPOSE_ORPHAN_RE.fullmatch(entry_name)
        if match is None or match.group(2) != name:
            continue
        prefix = match.group(1)
        candidate_id = str(row.get("ID") or row.get("Id") or "")
        if not candidate_id.startswith(prefix):
            audit(f"container recreate name={name} orphan_refused id={candidate_id} reason=id_prefix_mismatch")
            continue
        if candidate_id == previous_id:
            continue
        labels = _compose_labels(row)
        if project is None or service is None or labels.get(_COMPOSE_PROJECT_LABEL) != project or labels.get(_COMPOSE_SERVICE_LABEL) != service:
            audit(f"container recreate name={name} orphan_refused id={candidate_id} reason=labels_mismatch")
            continue
        # A listing row is not proof: re-inspect by container-typed id
        # lookup (never a plain by-name inspect) and re-agree every check.
        verified, _error = _inspect_container_raw(candidate_id)
        if verified is None or str(verified.get("Id") or "") != candidate_id:
            audit(f"container recreate name={name} orphan_refused id={candidate_id} reason=inspect_mismatch")
            continue
        if str(verified.get("Name") or "").lstrip("/") != entry_name:
            continue
        state = verified.get("State") or {}
        if state.get("Running") is True:
            audit(f"container recreate name={name} orphan_refused id={candidate_id} reason=running")
            continue
        verified_labels = (verified.get("Config") or {}).get("Labels") or {}
        if project is None or service is None or verified_labels.get(_COMPOSE_PROJECT_LABEL) != project or verified_labels.get(_COMPOSE_SERVICE_LABEL) != service:
            audit(f"container recreate name={name} orphan_refused id={candidate_id} reason=labels_mismatch")
            continue
        current, _error = _inspect_container_only(name)
        if current is not None and str(current.get("Id") or "") == candidate_id:
            continue
        dropped = _run([_docker_bin(), "rm", candidate_id], timeout=30)
        if dropped["exit"] == 0:
            removed.append(candidate_id)
            audit(f"container recreate name={name} orphan_removed id={candidate_id} orphan={entry_name}")
        else:
            audit(f"container recreate name={name} orphan_remove_failed id={candidate_id} exit={dropped['exit']}")
    return removed


def _recreate_failed(
    name: str,
    previous_id: str,
    reason: str,
    detail: dict[str, Any],
    compose_target: tuple[str, list[Path], str] | None = None,
) -> dict[str, Any]:
    restored = _restore_previous(name, previous_id)
    audit(f"container recreate name={name} failed reason={reason} previous_running={restored}")
    # Only a failed Compose recreate can strand a `<id12>_<name>` orphan:
    # sweep after the previous container is restored (or confirmed gone),
    # before reporting, so the failure response lists what was removed.
    orphans_removed: list[str] = []
    if compose_target is not None:
        project, _files, service = compose_target
        orphans_removed = _remove_compose_orphans(name, previous_id, project, service)
    # detail first: a run/compose result's own "error" (e.g. timeout) must
    # not mask the recreate outcome.
    result = {
        **detail,
        "ok": False,
        "name": name,
        "error": "replacement_failed" if restored else "replacement_failed_previous_down",
        "reason": reason,
        "previous_running": restored,
        "previous_id": previous_id,
    }
    if compose_target is not None:
        result["orphans_removed"] = orphans_removed
    return result


def _reconstruct_run_args(name: str, inspect: dict[str, Any]) -> list[str]:
    config = inspect.get("Config") or {}
    host = inspect.get("HostConfig") or {}
    args = [_docker_bin(), "run", "-d", "--name", name]
    restart = (host.get("RestartPolicy") or {}).get("Name")
    if restart and restart != "no":
        maximum = (host.get("RestartPolicy") or {}).get("MaximumRetryCount", 0)
        policy = f"{restart}:{maximum}" if restart == "on-failure" and maximum else restart
        args += ["--restart", policy]
    if host.get("Privileged"):
        args.append("--privileged")
    network = host.get("NetworkMode")
    if network and network not in {"default", "bridge"}:
        args += ["--network", network]
    for env_value in config.get("Env") or []:
        args += ["-e", env_value]
    for mount in inspect.get("Mounts") or []:
        source, destination = mount.get("Source"), mount.get("Destination")
        if source and destination:
            spec = f"{source}:{destination}"
            if not mount.get("RW", True):
                spec += ":ro"
            args += ["-v", spec]
    for container_port, bindings in (host.get("PortBindings") or {}).items():
        for binding in bindings or []:
            host_port = binding.get("HostPort")
            if not host_port:
                continue
            host_ip = binding.get("HostIp")
            published = f"{host_ip}:{host_port}:{container_port}" if host_ip else f"{host_port}:{container_port}"
            args += ["-p", published]
    for device in host.get("Devices") or []:
        source, destination = device.get("PathOnHost"), device.get("PathInContainer")
        if source and destination:
            args += ["--device", f"{source}:{destination}:{device.get('CgroupPermissions', 'rwm')}"]
    if config.get("User"):
        args += ["--user", str(config["User"])]
    if config.get("WorkingDir"):
        args += ["--workdir", str(config["WorkingDir"])]
    entrypoint = config.get("Entrypoint")
    if isinstance(entrypoint, list) and entrypoint:
        args += ["--entrypoint", entrypoint[0]]
    elif isinstance(entrypoint, str) and entrypoint:
        args += ["--entrypoint", entrypoint]
    args.append(str(config.get("Image") or inspect.get("Image")))
    if isinstance(entrypoint, list) and len(entrypoint) > 1:
        args.extend(str(value) for value in entrypoint[1:])
    command = config.get("Cmd")
    if isinstance(command, list):
        args.extend(str(value) for value in command)
    elif isinstance(command, str):
        args.extend(shlex.split(command))
    return args


def container_recreate(name: str, pull: bool = False, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    if not _name_allowed(name):
        audit(f"container recreate name={name} denied")
        return {"ok": False, "error": "forbidden", "http": 403}
    inspect, error = _inspect_container_raw(name)
    if inspect is None:
        return {"ok": False, "error": error, "http": 404}
    # Every rollback step addresses the previous container by id, so a
    # recreate without one is refused before anything is touched.
    previous_id = str(inspect.get("Id") or "")
    if not re.fullmatch(r"[0-9a-f]{12,64}", previous_id):
        audit(f"container recreate name={name} rejected=inspect_missing_id")
        return {"ok": False, "error": "inspect_missing_id", "http": 502}
    overrides = overrides or {}
    has_overrides = any(
        overrides.get(key) not in (None, "", [], {})
        for key in ("env_set", "env_unset", "memory", "cpus", "restart_policy")
    )
    compose_target = None
    run_args: list[str] | None = None
    if not has_overrides:
        compose_target, error = _compose_recreate_target(inspect)
        if error:
            audit(f"container recreate name={name} rejected={error}")
            return {"ok": False, "error": error, "http": 403}
    if compose_target is None:
        run_args = _reconstruct_run_args(name, inspect)
        if has_overrides:
            run_args, oerr = apply_recreate_overrides(run_args, overrides)
            if oerr or run_args is None:
                return {"ok": False, "error": oerr, "http": 400}
    if pull:
        image = str((inspect.get("Config") or {}).get("Image") or "")
        if not _image_allowed(image):
            return {"ok": False, "error": "image_pull_forbidden", "http": 403}
        pulled = _run([_docker_bin(), "pull", image], timeout=600)
        if pulled["exit"] != 0:
            return {"ok": False, "error": "pull_failed", "pull": pulled}
    if compose_target is not None:
        project, compose_files, service = compose_target
        argv = [_docker_bin(), "compose", "-p", project]
        for compose_file in compose_files:
            argv += ["-f", str(compose_file)]
        # --no-deps: recreate this one service, never its dependencies (trap 61).
        argv += ["up", "-d", "--force-recreate", "--no-deps", service]
        result = _run(argv, timeout=240)
        audit(f"container recreate name={name} method=compose exit={result['exit']}")
        detail = {
            "method": "compose",
            "project": project,
            "files": [str(path) for path in compose_files],
            "service": service,
            **result,
        }
        reason = _replacement_running(name, previous_id) if result["exit"] == 0 else "compose_up_failed"
        if reason:
            return _recreate_failed(name, previous_id, reason, detail, compose_target)
        return {**detail, "ok": True, "name": name}
    if run_args is None:
        return {"ok": False, "error": "recreate_args_missing", "http": 500}
    backup = f"{name}-nctower-prev-{previous_id[:12]}"
    stop = _run([_docker_bin(), "stop", previous_id], timeout=75)
    if stop["exit"] != 0:
        audit(f"container recreate name={name} stop_failed")
        return {"ok": False, "error": "stop_failed", "detail": stop}
    # Keep the previous container, stopped and renamed aside, until the
    # replacement is proven running; only then is it removed.
    moved = _run([_docker_bin(), "rename", previous_id, backup], timeout=30)
    if moved["exit"] != 0:
        restarted = _run([_docker_bin(), "start", previous_id], timeout=75)
        audit(f"container recreate name={name} backup_rename_failed restart_exit={restarted['exit']}")
        return {
            "ok": False,
            "name": name,
            "error": "backup_rename_failed",
            "previous_running": restarted["exit"] == 0,
            "previous_id": previous_id,
            "detail": moved,
        }
    created = _run(run_args, timeout=120)
    audit(f"container recreate name={name} method=reconstructed exit={created['exit']} overrides={has_overrides}")
    detail = {"method": "reconstructed", **created}
    reason = _replacement_running(name, previous_id) if created["exit"] == 0 else "replacement_run_failed"
    if reason:
        return _recreate_failed(name, previous_id, reason, detail)
    warning = (
        "compose metadata unavailable; recreated from inspect subset"
        if not has_overrides
        else "recreated with operator overrides"
    )
    dropped = _run([_docker_bin(), "rm", previous_id], timeout=30)
    audit(f"container recreate name={name} previous_removed exit={dropped['exit']}")
    if dropped["exit"] != 0:
        warning += f"; previous container kept stopped as {backup}, remove it by hand"
    return {**detail, "ok": True, "name": name, "warning": warning}


def container_rename(name: str, new_name: str) -> dict[str, Any]:
    if not _name_allowed(name):
        audit(f"container rename name={name} denied")
        return {"ok": False, "error": "forbidden", "http": 403}
    if not validate_container_name(new_name):
        return {"ok": False, "error": "invalid_new_name", "http": 400}
    if not _name_allowed(new_name):
        return {"ok": False, "error": "new_name_forbidden", "http": 403}
    result = _run([_docker_bin(), "rename", name, new_name], timeout=30)
    audit(f"container rename {name}->{new_name} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "name": name, "new_name": new_name, **result}


def container_stats(name: str) -> dict[str, Any]:
    if not _name_allowed(name) and not _name_log_allowed(name):
        # Allow stats for allowlisted containers; deny list still wins.
        if _name_denied(name) or not _name_matches(name, CONTAINER_ALLOW + CONTAINER_LOG_ALLOW):
            return {"ok": False, "error": "forbidden", "http": 403}
    result = _run(
        [
            _docker_bin(),
            "stats",
            "--no-stream",
            "--format",
            "{{json .}}",
            name,
        ],
        timeout=20,
    )
    if result["exit"] != 0:
        return {"ok": False, "error": result["stderr"] or "stats_failed", **result}
    rows = _json_lines(result["stdout"])
    row = rows[0] if rows else {}
    return {"ok": True, "name": name, "stats": row, "ts": time.time()}


def docker_image_remove(body: dict[str, Any]) -> dict[str, Any]:
    ref = str(body.get("ref") or body.get("image") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,254}", ref):
        return {"ok": False, "error": "invalid_ref", "http": 400}
    # Find containers referencing this image (running or stopped).
    listing = _run(
        [_docker_bin(), "ps", "-a", "--format", "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.ImageID}}"],
        timeout=30,
        max_output=500_000,
        keep="head",
    )
    blockers = []
    for line in (listing.get("stdout") or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        image_name, image_id = parts[2], parts[3]
        if ref == image_name or ref in image_id or image_id.endswith(ref) or ref.endswith(image_id):
            blockers.append({"id": parts[0], "name": parts[1], "image": image_name})
    if blockers:
        return {
            "ok": False,
            "error": "image_in_use",
            "http": 409,
            "containers": blockers,
        }
    result = _run([_docker_bin(), "rmi", ref], timeout=120)
    audit(f"image remove ref={ref} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "ref": ref, **result}


def container_exec(name: str, body: dict[str, Any]) -> dict[str, Any]:
    if not _name_allowed(name):
        audit(f"container exec name={name} denied")
        return {"ok": False, "error": "forbidden", "http": 403}
    command = body.get("cmd")
    if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
        return {"ok": False, "error": "cmd_must_be_nonempty_argv_list", "http": 400}
    if any(not arg or _META_RE.search(arg) for arg in command):
        return {"ok": False, "error": "unsafe_argument", "http": 400}
    if tuple(command) != _EXEC_DIAGNOSTIC:
        return {"ok": False, "error": "forbidden_command", "http": 403}
    try:
        timeout = max(1, min(int(body.get("timeout", 30)), 60))
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_timeout", "http": 400}
    result = _run([_docker_bin(), "exec", name, *_EXEC_DIAGNOSTIC], timeout=timeout, max_output=200_000)
    audit(f"container exec name={name} cmd={_EXEC_DIAGNOSTIC[0]} argc={len(_EXEC_DIAGNOSTIC)} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "name": name, "cmd": list(_EXEC_DIAGNOSTIC), **result}


def _resolve_compose_file(file_path: str) -> Path | None:
    if file_path not in COMPOSE_FILES:
        return None
    path = Path(file_path)
    if not path.is_absolute():
        return None
    try:
        target = path.resolve(strict=True)
        # The pin must name the canonical file so a symlink cannot redirect it.
        if str(target) == file_path and target.is_file():
            return target
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _yaml_service_names(path: Path, limit: int = 40) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    services: list[str] = []
    in_services = False
    for line in text.splitlines()[:500]:
        if re.match(r"^services:\s*$", line):
            in_services = True
            continue
        if in_services:
            if re.match(r"^[^\s#]", line) and not line.startswith("services"):
                break
            m = re.match(r"^  ([A-Za-z0-9._-]+):\s*$", line)
            if m:
                services.append(m.group(1))
                if len(services) >= limit:
                    break
    return services


def _file_preview(path: Path, lines: int = 40) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[:lines])
    except OSError:
        return ""


def _running_compose_projects() -> set[str]:
    projects: set[str] = set()
    result = _run([_docker_bin(), "ps", "--format", "{{json .}}"], timeout=20)
    for row in _json_lines(result["stdout"]):
        labels = row.get("Labels") or ""
        if isinstance(labels, str):
            for part in labels.split(","):
                if part.startswith("com.docker.compose.project="):
                    projects.add(part.split("=", 1)[1])
        elif isinstance(labels, dict):
            p = labels.get("com.docker.compose.project")
            if p:
                projects.add(p)
    return projects


def stacks() -> dict[str, Any]:
    """Return the authorized Compose files available to the Ops UI."""
    units: list[dict[str, Any]] = []
    files = [
        path
        for file_path in dict.fromkeys(COMPOSE_FILES)
        if (path := _resolve_compose_file(file_path)) is not None
    ]
    running = _running_compose_projects() if files else set()
    for compose_file in files:
        parent = compose_file.parent
        root = parent.parent if parent.name == "compose" else parent
        stem = compose_file.stem.replace("docker-compose.", "").replace("compose.", "")
        project_hint = stem if stem not in ("yml", "yaml", "") else root.name
        proj_candidates = {root.name, project_hint, parent.name}
        units.append(
            {
                "dir": str(root),
                "exists": True,
                "file": str(compose_file),
                "project_hint": project_hint,
                "running_hint": bool(proj_candidates & running),
                "services": _yaml_service_names(compose_file),
                "preview": _file_preview(compose_file),
                "risky": bool(re.search(r"sim|gazebo|sitl", str(compose_file).lower())),
            }
        )
    return {"stacks": units, "ts": time.time()}


def docker_info() -> dict[str, Any]:
    result = _run([_docker_bin(), "info", "--format", "{{json .}}"], timeout=25)
    if result["exit"] != 0:
        return {"ok": False, "error": result["stderr"]}
    try:
        data = json.loads(result["stdout"])
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_docker_json"}
    keys = (
        "ID",
        "Name",
        "ServerVersion",
        "OperatingSystem",
        "OSType",
        "Architecture",
        "NCPU",
        "MemTotal",
        "DockerRootDir",
        "Driver",
        "CgroupDriver",
        "CgroupVersion",
        "Containers",
        "ContainersRunning",
        "ContainersPaused",
        "ContainersStopped",
        "Images",
        "KernelVersion",
    )
    return {"ok": True, "info": {key: data.get(key) for key in keys}, "ts": time.time()}


def docker_df() -> dict[str, Any]:
    result = _run([_docker_bin(), "system", "df", "--format", "{{json .}}"], timeout=60)
    if result["exit"] == 0:
        return {"ok": True, "rows": _json_lines(result["stdout"]), "ts": time.time()}
    fallback = _run([_docker_bin(), "system", "df"], timeout=60)
    return {
        "ok": fallback["exit"] == 0,
        "rows": [],
        "raw": fallback["stdout"],
        "error": fallback["stderr"],
        "ts": time.time(),
    }


def docker_events(since: str, include_probes: bool = False) -> dict[str, Any]:
    """Recent Docker events, healthcheck probes excluded by default.

    Every container with a healthcheck emits exec_create/exec_start/exec_die on
    each probe. On this host that is 100% of the last hundred events, so the
    lifecycle events worth seeing — start, die, pull, health_status — were
    evicted by the cap before anyone could read them. Filter first, cap after.
    """
    if not _SAFE_EVENT_SINCE_RE.fullmatch(since):
        return {"ok": False, "error": "since_must_be_duration", "http": 400}
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result = _run(
        [_docker_bin(), "events", "--since", since, "--until", until, "--format", "{{json .}}"],
        timeout=35,
        max_output=2_000_000,
    )
    parsed = _json_lines(result["stdout"])
    probes = 0
    rows = []
    for row in parsed:
        action = str(row.get("Action") or row.get("action") or "") if isinstance(row, dict) else ""
        if action.startswith("exec_"):
            probes += 1
            if not include_probes:
                continue
        rows.append(row)
    return {
        "ok": result["exit"] == 0,
        "events": rows[-200:],
        "since": since,
        "until": until,
        "total": len(parsed),
        "probes_hidden": 0 if include_probes else probes,
        "ts": time.time(),
    }


def docker_images() -> dict[str, Any]:
    result = _run([_docker_bin(), "images", "--format", "{{json .}}"], timeout=30)
    return {
        "ok": result["exit"] == 0,
        "images": _json_lines(result["stdout"]),
        "error": result["stderr"] or result.get("error"),
        "ts": time.time(),
    }


def _safe_docker_object_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", name))


def docker_volumes(inspect_name: str | None) -> dict[str, Any]:
    result = _run([_docker_bin(), "volume", "ls", "--format", "{{json .}}"], timeout=25)
    payload: dict[str, Any] = {
        "ok": result["exit"] == 0,
        "volumes": _json_lines(result["stdout"]),
        "error": result["stderr"] or result.get("error"),
        "ts": time.time(),
    }
    if inspect_name:
        if not _safe_docker_object_name(inspect_name):
            return {"ok": False, "error": "invalid_name", "http": 400}
        inspected = _run([_docker_bin(), "volume", "inspect", inspect_name], timeout=20)
        try:
            payload["inspect"] = json.loads(inspected["stdout"]) if inspected["exit"] == 0 else None
        except json.JSONDecodeError:
            payload["inspect"] = None
        payload["inspect_error"] = inspected["stderr"] or inspected.get("error")
    return payload


def docker_networks(inspect_name: str | None) -> dict[str, Any]:
    result = _run([_docker_bin(), "network", "ls", "--format", "{{json .}}"], timeout=25)
    payload: dict[str, Any] = {
        "ok": result["exit"] == 0,
        "networks": _json_lines(result["stdout"]),
        "error": result["stderr"] or result.get("error"),
        "ts": time.time(),
    }
    if inspect_name:
        if not _safe_docker_object_name(inspect_name):
            return {"ok": False, "error": "invalid_name", "http": 400}
        inspected = _run([_docker_bin(), "network", "inspect", inspect_name], timeout=20)
        try:
            data = json.loads(inspected["stdout"]) if inspected["exit"] == 0 else None
            payload["inspect"] = _redact_inspect(data)
        except json.JSONDecodeError:
            payload["inspect"] = None
        payload["inspect_error"] = inspected["stderr"] or inspected.get("error")
    return payload


def _image_allowed(image: str) -> bool:
    return bool(image) and _name_matches(image, IMAGE_PULL_ALLOW)


def host_systemd_restart(body: dict[str, Any]) -> dict[str, Any]:
    unit = body.get("unit")
    if not isinstance(unit, str) or unit not in SYSTEMD_ALLOW:
        audit(f"systemd restart unit={unit} denied")
        return {"ok": False, "error": "forbidden", "http": 403}
    cmd = _systemctl_argv("restart", unit, unit=unit)
    if not cmd:
        return {"ok": False, "error": "nsenter_missing", "http": 503}
    result = _run(cmd, timeout=90)
    audit(f"systemd restart unit={unit} exit={result['exit']}")
    return {"ok": result["exit"] == 0, "unit": unit, **result}


# --------------------------------------------------------------------------
# Job runner
# --------------------------------------------------------------------------
#
# Long operations used to run inside one synchronous HTTP request, behind a
# 130 s PHP proxy timeout: the browser gave up while the work carried on, so the
# UI reported failure for operations that had succeeded.
#
# Worse, `apt upgrade` on this host would restart dockerd — every pending update
# is docker-ce — which kills the sidecar container *mid-request*. So jobs are
# handed to the host's systemd and their state lives on disk under /ops/jobs,
# visible to both sides. A job therefore survives the sidecar dying, which is
# exactly what an update must do.

JOBS_DIR = OPS_ROOT / "jobs"
_JOB_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z-]+-[0-9a-f]{6}$")


def _job_paths(job_id: str) -> tuple[Path, Path, Path]:
    return (JOBS_DIR / f"{job_id}.json", JOBS_DIR / f"{job_id}.log", JOBS_DIR / f"{job_id}.rc")


def _job_write(job_id: str, payload: dict[str, Any]) -> None:
    state, _, _ = _job_paths(job_id)
    state.parent.mkdir(parents=True, exist_ok=True)
    temporary = state.with_suffix(f".{os.urandom(6).hex()}.tmp")
    try:
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(state)
    finally:
        temporary.unlink(missing_ok=True)


def _job_read(job_id: str, *, include_log: bool = True) -> dict[str, Any] | None:
    state, log, rc = _job_paths(job_id)
    if not state.is_file():
        return None
    try:
        payload = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    # The exit code file is the completion signal: systemd owns the process, so
    # the sidecar cannot wait() on it and must not guess from the log.
    if payload.get("status") == "running" and rc.is_file():
        code = (rc.read_text(encoding="utf-8").strip() or "-1")
        try:
            payload["exit"] = int(code)
        except ValueError:
            payload["exit"] = -1
        payload["status"] = "done" if payload["exit"] == 0 else "failed"
        payload["finished"] = rc.stat().st_mtime
        _job_write(job_id, payload)
    payload["log_bytes"] = log.stat().st_size if log.is_file() else 0
    if include_log:
        payload["log"] = ""
        if payload["log_bytes"]:
            with log.open("rb") as stream:
                stream.seek(max(0, payload["log_bytes"] - 200_000))
                payload["log"] = stream.read(200_000).decode("utf-8", errors="replace")
    return payload


# kind -> argv template. Nothing an operator types ever reaches these; the only
# variable parts are values the caller has already validated against an
# allowlist (compose file checked against COMPOSE_FILES, image against
# IMAGE_PULL_ALLOW).
def _host_jobs_dir() -> Path:
    return Path(_env("HOST_JOBS_DIR", "/ops/jobs", "NC_TOWER_HOST_JOBS_DIR"))


def _job_argv(kind: str, body: dict[str, Any]) -> tuple[list[str] | None, str | None]:
    if kind == "apt-upgrade":
        apt = "/usr/bin/apt-get"
        return ([apt, "-y", "-o", "Dpkg::Options::=--force-confold", "upgrade"], None)
    if kind == "apt-dry-run":
        return (["/usr/bin/apt-get", "-s", "upgrade"], None)
    if kind == "backup":
        try:
            script = Path(BACKUP_SCRIPT).resolve(strict=True)
            script.relative_to((OPS_ROOT / "bin").resolve(strict=True))
        except (OSError, ValueError):
            return (None, "backup_script_outside_ops_bin_or_missing")
        if not script.is_file():
            return (None, "backup_script_missing")
        # systemd sees the host side of the /ops bind mount.
        host_script = _host_jobs_dir().parent / script.relative_to(OPS_ROOT.resolve())
        argv = [str(host_script)] if os.access(script, os.X_OK) else ["/bin/bash", str(host_script)]
        return (argv, None)
    if kind == "image-pull":
        image = body.get("image")
        if not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@-]{0,254}", image):
            return (None, "invalid_image")
        if not _image_allowed(image):
            return (None, "forbidden")
        return ([_docker_bin(), "pull", image], None)
    if kind == "stack-action":
        action = str(body.get("action") or "")
        commands = {
            "up": ["up", "-d"],
            "down": ["down"],
            "restart": ["restart"],
            "pull": ["pull"],
            "rebuild": ["up", "-d", "--build"],
        }
        if action not in commands:
            return (None, "invalid_action")
        compose_file = _resolve_compose_file(str(body.get("file") or ""))
        if compose_file is None:
            return (None, "forbidden_or_missing_file")
        argv = [_docker_bin(), "compose", "-f", str(compose_file), *commands[action]]
        service = body.get("service")
        if service:
            if not isinstance(service, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", service):
                return (None, "invalid_service")
            argv.append(service)
        return (argv, None)
    if kind == "docker-cleanup":
        try:
            script = Path(DOCKER_CLEANUP_SCRIPT).resolve(strict=True)
            script.relative_to((OPS_ROOT / "bin").resolve(strict=True))
        except (OSError, ValueError):
            return (None, "cleanup_script_outside_ops_bin_or_missing")
        # Curated host script; never invoke docker ... prune from this process.
        return ([str(script), "prune"], None)
    if kind == "ollama-pull":
        model = str(body.get("model") or "")
        if not MODEL_RE.fullmatch(model):
            return (None, "invalid_model")
        # Use curl against local Ollama so the job stays in the host namespace.
        return (
            [
                "/usr/bin/curl",
                "-fsS",
                "-X",
                "POST",
                f"{OLLAMA_URL.rstrip('/')}/api/pull",
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps({"name": model, "stream": False}),
            ],
            None,
        )
    return (None, "unknown_kind")


def job_start(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    argv, error = _job_argv(kind, body)
    if argv is None:
        audit(f"job {kind} rejected={error}")
        status = {
            "forbidden": 403,
            "forbidden_or_missing_file": 403,
            "backup_script_outside_ops_bin_or_missing": 403,
            "backup_script_missing": 404,
        }.get(error, 400)
        return {"ok": False, "error": error, "http": status}

    nsenter = _nsenter_bin()
    if not nsenter:
        return {"ok": False, "error": "nsenter_missing", "http": 503}

    job_id = f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{kind}-{os.urandom(3).hex()}"
    state, log, rc = _job_paths(job_id)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)

    # Host-side paths: the sidecar sees /ops, systemd on the host sees the real
    # directory the volume comes from.
    host_jobs = _host_jobs_dir()
    host_log = shlex.quote(str(host_jobs / log.name))
    host_rc = shlex.quote(str(host_jobs / rc.name))
    temporary_rc = shlex.quote(str(host_jobs / f"{rc.name}.tmp"))
    inner = shlex.join(argv)
    script = f"{inner} > {host_log} 2>&1; echo $? > {temporary_rc} && /bin/mv -f {temporary_rc} {host_rc}"

    launch = [
        nsenter, "--mount=/proc/1/ns/mnt", "--root=/proc/1/root", "--wdns=/", "--",
        "/usr/bin/systemd-run", f"--unit=nc-tower-{job_id}", "--collect",
        "--expand-environment=no", "--property=Type=exec",
        "/bin/sh", "-c", script,
    ]
    record = {
        "id": job_id,
        "kind": kind,
        "argv": argv,
        "status": "running",
        "started": time.time(),
        "exit": None,
    }
    if kind == "backup":
        record["target"] = "Backup"
    elif kind == "image-pull":
        record["target"] = argv[-1]
    elif kind == "stack-action":
        record["target"] = f"Compose {body['action']} · {argv[3]}"
        if body.get("service"):
            record["target"] += f" · {body['service']}"
    _job_write(job_id, record)
    log.touch(exist_ok=True)
    result = _run(launch, timeout=30)
    audit(f"job start kind={kind} id={job_id} launch_exit={result['exit']}")
    if result["exit"] != 0:
        record.update(
            status="failed", exit=result["exit"], finished=time.time(),
            error=result["stderr"] or "systemd_run_failed",
        )
        _job_write(job_id, record)
        return {"ok": False, "error": "systemd_run_failed", "detail": result["stderr"], "id": job_id}
    accepted = {"ok": True, "id": job_id, "kind": kind, "status": "running", "started": record["started"]}
    if "target" in record:
        accepted["target"] = record["target"]
    return accepted


def job_list() -> dict[str, Any]:
    if not JOBS_DIR.is_dir():
        return {"ok": True, "jobs": []}
    jobs = []
    for state in sorted(JOBS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
        payload = _job_read(state.stem, include_log=False)
        if payload:
            jobs.append(payload)
    return {"ok": True, "jobs": jobs, "ts": time.time()}


def job_get(job_id: str) -> dict[str, Any]:
    if not _JOB_ID_RE.fullmatch(job_id):
        return {"ok": False, "error": "invalid_job_id", "http": 400}
    payload = _job_read(job_id)
    if payload is None:
        return {"ok": False, "error": "not_found", "http": 404}
    return {"ok": True, **payload}


def host_updates() -> dict[str, Any]:
    """Pending host updates plus the two facts that decide how risky applying them is."""
    packages = host_packages()
    pending = [row for row in packages.get("packages", []) if row.get("name")]
    # Upgrading docker restarts dockerd, which bounces every container on the
    # box — including this sidecar. The UI has to say so before anyone clicks.
    restarts_docker = [row["name"] for row in pending if row["name"].startswith("docker")]
    nsenter = _nsenter_bin()
    reboot_required = False
    reboot_packages: list[str] = []
    if nsenter:
        check = _run([nsenter, "--mount=/proc/1/ns/mnt", "--", "/bin/cat", "/var/run/reboot-required.pkgs"], timeout=8)
        reboot_required = check["exit"] == 0
        if reboot_required:
            reboot_packages = [line.strip() for line in check["stdout"].splitlines() if line.strip()]
    return {
        "ok": True,
        "unavailable": packages.get("unavailable", False),
        "packages": pending,
        "count": len(pending),
        "restarts_docker": restarts_docker,
        "reboot_required": reboot_required,
        "reboot_packages": sorted(set(reboot_packages)),
        "ts": time.time(),
    }


def host_history(limit: int = 900) -> dict[str, Any]:
    """Memory/swap history.

    The host already records this every 15 minutes; reading the existing file
    beats standing up a second collector that would disagree with the first.
    """
    path = OPS_ROOT / "state" / "memory-trend.jsonl"
    if not path.is_file():
        return {"ok": True, "samples": [], "source": str(path), "unavailable": True}
    samples = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            lines = stream.readlines()[-max(1, min(limit, 5000)):]
    except OSError as exc:
        return {"ok": False, "error": str(exc), "samples": []}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("ts"):
            samples.append(row)
    return {"ok": True, "samples": samples, "source": str(path), "ts": time.time()}


_INBOX_STAMP_RE = re.compile(r"-(\d{8})-(\d{4})\.json$")


def ops_timeline(hours: int = 24) -> dict[str, Any]:
    """Recent ops alerts as events in time, from the inbox files already on disk."""
    inbox = OPS_ROOT / "inbox"
    cutoff = time.time() - max(1, min(hours, 24 * 14)) * 3600
    events = []
    if inbox.is_dir():
        for path in inbox.iterdir():
            if not path.is_file():
                continue
            mtime = path.stat().st_mtime
            if mtime < cutoff:
                continue
            row = {"name": path.name, "ts": mtime, "monitor": None, "status": None, "detail": None}
            if path.suffix.lower() == ".json":
                row.update(_parse_alert(path) or {})
            events.append(row)
    events.sort(key=lambda row: row["ts"])
    return {"ok": True, "events": events, "hours": hours, "ts": time.time()}


# Deep-linked services. Empty by default — set NC_TOWER_SERVICE_TARGETS
# (name=url CSV) on the host. Any HTTP answer means reachable: Guacamole and
# MediaMTX both return 404 at / while perfectly healthy, so only a connection
# failure counts as down.
SERVICE_TARGETS = _csv_env(
    "SERVICE_TARGETS",
    "",
    "NC_TOWER_SERVICE_TARGETS",
)


def services_probe() -> dict[str, Any]:
    import urllib.error
    import urllib.request
    import ssl

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    results = []
    for entry in SERVICE_TARGETS:
        if "=" not in entry:
            continue
        name, url = entry.split("=", 1)
        started = time.time()
        status: int | None = None
        reachable = False
        detail = ""
        try:
            request = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(request, timeout=4, context=context) as response:
                status = response.status
                reachable = True
        except urllib.error.HTTPError as exc:
            # An HTTP error is still a live service answering.
            status = exc.code
            reachable = True
        except Exception as exc:
            detail = type(exc).__name__
        results.append({
            "name": name,
            "url": url,
            "reachable": reachable,
            "http": status,
            "ms": int((time.time() - started) * 1000),
            "detail": detail,
        })
    return {"ok": True, "services": results, "ts": time.time()}


def backup_inventory(retention_days: int = 30) -> dict[str, Any]:
    root = BACKUP_DIR
    items = []
    if root.is_dir():
        for path in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not path.is_file() or path.name.startswith("."):
                continue
            st = path.stat()
            age_h = (time.time() - st.st_mtime) / 3600
            items.append(
                {
                    "name": path.name,
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "age_hours": round(age_h, 1),
                    "age_days": round(age_h / 24, 2),
                }
            )
    newest = items[0] if items else None
    return {
        "ok": True,
        "dir": str(root),
        "retention_days": retention_days,
        "items": items,
        "count": len(items),
        "newest": newest,
        "stale": (not newest) or (newest["age_hours"] > 48),
        "ts": time.time(),
    }


def backup_delete(body: dict[str, Any]) -> dict[str, Any]:
    filename = str(body.get("file") or body.get("name") or "")
    path = backup_path_contained(BACKUP_DIR, filename)
    if path is None:
        return {"ok": False, "error": "invalid_or_missing_file", "http": 400}
    try:
        path.unlink()
    except OSError as exc:
        audit(f"backup delete file={filename} error={exc}")
        return {"ok": False, "error": str(exc), "http": 500}
    audit(f"backup delete file={filename}")
    return {"ok": True, "file": filename}


def host_smart_attributes(device: str) -> dict[str, Any]:
    if not DEV_RE.fullmatch(device or ""):
        return {"ok": False, "error": "invalid_device", "http": 400}
    ctl = _which(SMARTCTL) or _which("smartctl")
    if not ctl:
        return {"ok": False, "error": "smartctl_missing", "http": 503}
    result = _run([ctl, "-x", "-j", device], timeout=40, max_output=500_000)
    try:
        payload = json.loads(result["stdout"] or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": "smartctl_json_parse_failed", "stdout": (result["stdout"] or "")[:500]}
    rows = parse_smart_attributes(payload)
    return {
        "ok": True,
        "device": device,
        "model": (payload.get("model_name") or payload.get("scsi_model_name")),
        "serial": payload.get("serial_number"),
        "attributes": rows,
        "ts": time.time(),
    }


def host_network() -> dict[str, Any]:
    payload = host_network_payload(run=_run, nsenter_bin=_nsenter_bin, public_ip_cache=_PUBLIC_IP_CACHE)
    try:
        return extend_network_depth(payload, run=_run, nsenter_bin=_nsenter_bin)
    except Exception as exc:  # noqa: BLE001
        payload["network_depth_error"] = str(exc)
        return payload


def host_hardware() -> dict[str, Any]:
    try:
        return collect_hardware(run=_run, nsenter_bin=_nsenter_bin, host_proc=HOST_PROC)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "unavailable": True, "reason": str(exc)}


def host_storage() -> dict[str, Any]:
    try:
        ctl = _which(SMARTCTL) or _which("smartctl")
        return collect_storage(run=_run, nsenter_bin=_nsenter_bin, smartctl=ctl)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "unavailable": True, "reason": str(exc)}


def host_temperatures() -> dict[str, Any]:
    try:
        chassis = host_chassis_fan()
    except Exception:  # noqa: BLE001
        chassis = {}
    try:
        gpu = host_gpu()
    except Exception:  # noqa: BLE001
        gpu = {}
    try:
        smart = host_smart()
    except Exception:  # noqa: BLE001
        smart = {}
    return collect_temperatures(chassis_status=chassis, gpu_payload=gpu, smart_payload=smart)


def _temp_history_sample() -> dict[str, Any]:
    return {
        "package_temp_c": _package_temperature(),
        "sensors": (host_temperatures().get("sensors") or [])[:20],
    }


def host_temperatures_history(hours: int = 24) -> dict[str, Any]:
    path = OPS_ROOT / "state" / "temp-history.jsonl"
    result = temp_history_read(path, hours=hours)
    samples = result.get("samples") or []
    temps = [s.get("package_temp_c") for s in samples if s.get("package_temp_c") is not None]
    result["summary"] = {
        "package_temp_min": min(temps) if temps else None,
        "package_temp_now": temps[-1] if temps else _package_temperature(),
        "package_temp_max": max(temps) if temps else None,
        "samples": len(samples),
    }
    return result


def host_posture() -> dict[str, Any]:
    targets = _csv_env("SERVICE_TARGETS", "", "NC_TOWER_SERVICE_TARGETS")
    try:
        return collect_posture(run=_run, nsenter_bin=_nsenter_bin, service_targets=targets)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "unavailable": True, "reason": str(exc)}


def host_kernel_log_get(minutes: int = 60) -> dict[str, Any]:
    try:
        return collect_kernel_log(run=_run, nsenter_bin=_nsenter_bin, minutes=minutes)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "unavailable": True, "reason": str(exc)}


def _smart_trend_disks() -> list[dict[str, Any]]:
    payload = host_smart()
    disks = []
    for d in payload.get("disks") or payload.get("items") or []:
        if not isinstance(d, dict):
            continue
        disks.append(
            {
                "device": d.get("device") or d.get("name"),
                "serial": d.get("serial") or d.get("serial_number"),
                "model": d.get("model"),
                "temp_c": d.get("temp_c"),
                "reallocated": d.get("reallocated") or d.get("reallocated_sector_ct"),
                "pending": d.get("pending") or d.get("current_pending_sector"),
                "power_on_hours": d.get("power_on_hours"),
                "health": d.get("health"),
            }
        )
    return disks


def host_smart_history(hours: int = 24) -> dict[str, Any]:
    path = OPS_ROOT / "state" / "smart-trend.jsonl"
    result = smart_history_read(path, hours=hours)
    if result.get("ok"):
        result["summary"] = smart_history_summarize(result.get("samples") or [])
    return result


def host_ollama() -> dict[str, Any]:
    payload = ollama_get(OLLAMA_URL)
    try:
        gpu = host_gpu()
        payload["vram"] = [
            {
                "name": g.get("name"),
                "mem_used_mib": g.get("mem_used_mib"),
                "mem_total_mib": g.get("mem_total_mib"),
            }
            for g in (gpu.get("gpus") or gpu.get("items") or [])
            if isinstance(g, dict)
        ]
    except Exception:  # noqa: BLE001
        payload["vram"] = []
    nsenter = _nsenter_bin()
    tunnel: dict[str, Any] = {"unavailable": True, "reason": "not_configured"}
    for unit in ("cloudflared.service", "ollama-tunnel.service"):
        argv = (
            [nsenter, "--mount=/proc/1/ns/mnt", "--", "/bin/systemctl", "is-active", unit]
            if nsenter
            else ["systemctl", "is-active", unit]
        )
        result = _run(argv, timeout=5)
        state = (result.get("stdout") or "").strip()
        if state in {"active", "inactive", "failed"}:
            tunnel = {"unavailable": False, "unit": unit, "state": state}
            break
    payload["tunnel"] = tunnel
    return payload


def host_ollama_models(body: dict[str, Any]) -> dict[str, Any]:
    op = str(body.get("op") or "")
    model = str(body.get("model") or "")
    if op == "pull":
        if not MODEL_RE.fullmatch(model):
            return {"ok": False, "error": "invalid_model", "http": 400}
        return job_start("ollama-pull", {"model": model})
    if op == "delete":
        inventory = ollama_get(OLLAMA_URL)
        names = {
            str(m.get("name") or m.get("model") or "")
            for m in (inventory.get("models") or [])
            if isinstance(m, dict)
        }
        running = {
            str(m.get("name") or m.get("model") or "")
            for m in (inventory.get("running") or [])
            if isinstance(m, dict)
        }
        if model not in names:
            return {"ok": False, "error": "model_not_in_inventory", "http": 404}
        if model in running and not body.get("force"):
            return {"ok": False, "error": "model_running", "http": 409, "running": True}
        result = ollama_delete(OLLAMA_URL, model)
        audit(f"ollama delete model={model} ok={result.get('ok')}")
        return result
    return {"ok": False, "error": "invalid_op", "http": 400}


def ops_audit(limit: int = 200) -> dict[str, Any]:
    return audit_tail(AUDIT_LOG, limit)


def _parse_alert(path: Path) -> dict[str, Any] | None:
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            if isinstance(data, dict):
                return {
                    "monitor": data.get("monitor"),
                    "status": data.get("status"),
                    "detail": data.get("detail"),
                }
    except (OSError, json.JSONDecodeError):
        pass
    return None


def _backup_summary() -> dict[str, Any]:
    inbox = OPS_ROOT / "inbox"
    files = sorted(
        (path for path in inbox.glob("backup-*.json") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ) if inbox.is_dir() else []
    if not files:
        return {"ok": True, "status": "ok", "summary": "no backup issue file", "stale": True}
    newest = files[0]
    parsed = _parse_alert(newest) or {}
    age_h = (time.time() - newest.stat().st_mtime) / 3600
    status = str(parsed.get("status") or "warn").lower()
    return {
        "ok": status in {"ok", "info"},
        "status": status,
        "summary": parsed.get("detail") or parsed.get("monitor") or "backup alert",
        "name": newest.name,
        "mtime": newest.stat().st_mtime,
        "age_hours": round(age_h, 1),
        "stale": age_h > 26,
    }


def ops_workboard_data() -> dict[str, Any] | None:
    """Sanitized board for the preview hash. None when it cannot be read."""
    loaded = load_workboard(OPS_ROOT / "state" / "workboard.json")
    if not isinstance(loaded, dict) or loaded.get("ok") is not True:
        return None
    data = loaded.get("data")
    return data if isinstance(data, dict) else None


def ops_workboard() -> dict[str, Any]:
    return load_workboard(OPS_ROOT / "state" / "workboard.json")


def ops_inbox_summary() -> dict[str, Any]:
    inbox = OPS_ROOT / "inbox"
    state = OPS_ROOT / "state"
    recent = []
    if inbox.is_dir():
        candidates = sorted(
            (path for path in inbox.iterdir() if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )[:50]
        for path in candidates:
            row = {
                "name": path.name,
                "mtime": path.stat().st_mtime,
                "size": path.stat().st_size,
                "monitor": None,
                "status": None,
                "detail": None,
            }
            if path.suffix.lower() == ".json":
                row.update(_parse_alert(path) or {})
            recent.append(row)
    # Scan more than the recent-50 window so active_* reflects the full inbox age.
    all_rows: list[dict[str, Any]] = []
    if inbox.is_dir():
        for path in inbox.iterdir():
            if not path.is_file():
                continue
            row = {
                "name": path.name,
                "mtime": path.stat().st_mtime,
                "size": path.stat().st_size,
                "monitor": None,
                "status": None,
                "detail": None,
            }
            if path.suffix.lower() == ".json":
                row.update(_parse_alert(path) or {})
            all_rows.append(row)
    active_warnings = dedupe_active_alerts(
        all_rows or recent, statuses={"warn", "warning"}, max_age_s=24 * 3600
    )
    active_critical = dedupe_active_alerts(
        all_rows or recent, statuses={"crit", "critical"}, max_age_s=24 * 3600
    )
    critical = [
        row for row in recent if str(row.get("status") or "").lower() in {"crit", "critical"}
    ]
    audits = sorted(
        state.glob("port-audit-*.txt"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ) if state.is_dir() else []
    return {
        "ops_root": str(OPS_ROOT),
        "inbox_recent": recent,
        "critical_recent": critical,
        "active_warnings": active_warnings,
        "active_critical": active_critical,
        "backup": _backup_summary(),
        "port_audit_latest": (
            {"name": audits[0].name, "mtime": audits[0].stat().st_mtime} if audits else None
        ),
        "ts": time.time(),
    }


def ops_inbox_archive_stale(max_age_hours: float = 48.0) -> dict[str, Any]:
    """Move resolved (non-crit) inbox files older than max_age into inbox/archive/."""
    inbox = OPS_ROOT / "inbox"
    archive = inbox / "archive"
    if not inbox.is_dir():
        return {"ok": True, "moved": 0, "files": []}
    try:
        archive.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": str(exc), "http": 500}
    cutoff = time.time() - max(1.0, float(max_age_hours)) * 3600
    moved: list[str] = []
    for path in list(inbox.iterdir()):
        if not path.is_file():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime >= cutoff:
            continue
        status = None
        if path.suffix.lower() == ".json":
            parsed = _parse_alert(path) or {}
            status = str(parsed.get("status") or "").lower()
        # Keep active critical alerts even if old — operator must see them.
        if status in {"crit", "critical"}:
            continue
        dest = archive / path.name
        if dest.exists():
            dest = archive / f"{path.stem}-{int(mtime)}{path.suffix}"
        try:
            path.rename(dest)
            moved.append(path.name)
        except OSError:
            continue
    audit(f"ops-inbox archive-stale moved={len(moved)} max_age_h={max_age_hours}")
    return {"ok": True, "moved": len(moved), "files": moved[:100], "ts": time.time()}


class Handler(BaseHTTPRequestHandler):
    server_version = "NCTowerHostAgent/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, code: int, payload: dict[str, Any] | None, headers: dict[str, str] | None = None) -> None:
        if payload is None:  # 304: no body
            self.send_response(code)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        body = json.dumps(payload, default=str, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return {}
        if length < 0 or length > 1_000_000:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _get_authorized(self, path: str) -> bool:
        if not TOKEN:
            if path == "/health":
                return True
            self._send(401, {"ok": False, "error": "unauthorized", "reason": "token_not_configured"})
            return False
        if not hmac.compare_digest(self.headers.get("X-Ops-Token") or "", TOKEN):
            self._send(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def _post_authorized(self) -> bool:
        if not TOKEN:
            self._send(403, {"ok": False, "error": "token_required"})
            return False
        if not hmac.compare_digest(self.headers.get("X-Ops-Token") or "", TOKEN):
            self._send(401, {"ok": False, "error": "unauthorized"})
            return False
        return True

    def _result(self, result: dict[str, Any], success: int = 200) -> None:
        code = int(result.pop("http", success if result.get("ok", True) else 500))
        self._send(code, result)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if not self._get_authorized(path):
            return
        query = parse_qs(parsed.query)
        try:
            if path == "/health":
                self._send(
                    200,
                    {
                        "ok": True,
                        "service": "nc-tower-sidecar",
                        "version": SIDECAR_VERSION,
                        "capabilities": CAPABILITIES,
                        "ts": time.time(),
                    },
                )
            elif path == "/host/summary":
                self._send(200, host_summary())
            elif path == "/host/gpu":
                self._send(200, host_gpu())
            elif path == "/host/smart":
                self._send(200, host_smart())
            elif path == "/host/smart/attributes":
                device = (query.get("dev") or query.get("device") or [""])[0]
                self._result(host_smart_attributes(device))
            elif path == "/host/fan":
                self._send(200, host_fan_get())
            elif path == "/host/chassis-fan":
                self._send(200, host_chassis_fan())
            elif path == "/host/chassis-fan/history":
                try:
                    minutes = int((query.get("minutes") or ["60"])[0])
                except ValueError:
                    minutes = 60
                self._send(200, host_chassis_fan_history(minutes))
            elif path == "/host/mounts":
                self._send(200, host_mounts())
            elif path == "/host/packages":
                self._send(200, host_packages())
            elif path == "/host/proc":
                self._send(200, host_processes())
            elif path == "/host/net":
                self._send(200, {"ifaces": _interfaces(), "ts": time.time()})
            elif path == "/host/network":
                self._send(200, host_network())
            elif path == "/host/hardware":
                self._send(200, host_hardware())
            elif path == "/host/storage":
                self._send(200, host_storage())
            elif path == "/host/temperatures":
                self._send(200, host_temperatures())
            elif path == "/host/temperatures/history":
                try:
                    hours = int((query.get("hours") or ["24"])[0])
                except ValueError:
                    hours = 24
                self._send(200, host_temperatures_history(hours))
            elif path == "/host/posture":
                self._send(200, host_posture())
            elif path == "/host/kernel-log":
                try:
                    minutes = int((query.get("minutes") or ["60"])[0])
                except ValueError:
                    minutes = 60
                self._send(200, host_kernel_log_get(minutes))
            elif path == "/host/smart/history":
                try:
                    hours = int((query.get("hours") or ["24"])[0])
                except ValueError:
                    hours = 24
                self._send(200, host_smart_history(hours))
            elif path == "/host/ollama":
                self._send(200, host_ollama())
            elif path == "/host/systemd":
                self._send(200, host_systemd())
            elif path == "/host/cron":
                self._send(200, host_cron())
            elif path == "/containers":
                self._send(200, containers())
            elif (match := re.fullmatch(r"/containers/(.+)/logs", path)):
                name = unquote(match.group(1))
                try:
                    tail = int((query.get("tail") or ["100"])[0])
                except ValueError:
                    self._send(400, {"ok": False, "error": "invalid_tail"})
                    return
                self._result(container_logs(name, tail, (query.get("since") or [None])[0]))
            elif (match := re.fullmatch(r"/containers/(.+)/inspect", path)):
                self._result(container_inspect(unquote(match.group(1))))
            elif (match := re.fullmatch(r"/containers/(.+)/stats", path)):
                self._result(container_stats(unquote(match.group(1))))
            elif path == "/docker/info":
                self._result(docker_info())
            elif path == "/docker/df":
                self._result(docker_df())
            elif path == "/docker/events":
                self._result(docker_events(
                    (query.get("since") or ["1h"])[0],
                    (query.get("probes") or ["0"])[0] in ("1", "true", "yes"),
                ))
            elif path == "/docker/images":
                self._result(docker_images())
            elif path == "/docker/volumes":
                self._result(
                    docker_volumes((query.get("inspect") or query.get("name") or [None])[0])
                )
            elif path == "/docker/networks":
                self._result(
                    docker_networks((query.get("inspect") or query.get("name") or [None])[0])
                )
            elif path == "/stacks":
                self._send(200, stacks())
            elif path == "/ops/inbox-summary":
                self._send(200, ops_inbox_summary())
            elif path == "/ops/workboard":
                wb_query = parse_qs(parsed.query, keep_blank_values=True)
                if any(len(v) != 1 for v in wb_query.values()):
                    self._send(400, {"ok": False, "error": "bad_view", "reason": "repeated parameter"})
                    return
                code, payload, extra = load_workboard_view(
                    OPS_ROOT / "state" / "workboard.json",
                    (wb_query.get("view") or [None])[0],
                    {k: v[0] for k, v in wb_query.items() if k != "view"},
                    self.headers.get("If-None-Match"),
                )
                self._send(code, payload, extra)
            elif (match := re.fullmatch(r"/ops/workboard/command/([^/]+)", path)):
                self._result(workboard_command_get(unquote(match.group(1))))
            elif path == "/ops/workboard/preview":
                # Read-only: computes facts and a hash, writes nothing.
                self._result(workboard_command_preview(query, ops_workboard_data()))
            elif path == "/ops/workboard/audit":
                limit = query.get("limit") or ["100"]
                self._result(
                    workboard_audit_read(
                        limit[0] if len(limit) == 1 else "",
                        mask=lambda row: mask_secrets(row),
                    )
                )
            elif path == "/ops/timeline":
                try:
                    hours = int((query.get("hours") or ["24"])[0])
                except ValueError:
                    hours = 24
                self._send(200, ops_timeline(hours))
            elif path == "/ops/audit":
                try:
                    limit = int((query.get("limit") or ["200"])[0])
                except ValueError:
                    limit = 200
                self._send(200, ops_audit(limit))
            elif path == "/ops/backup":
                try:
                    retention = int((query.get("retention_days") or ["30"])[0])
                except ValueError:
                    retention = 30
                self._send(200, backup_inventory(retention))
            elif path == "/host/updates":
                self._send(200, host_updates())
            elif path == "/host/history":
                try:
                    limit = int((query.get("limit") or ["900"])[0])
                except ValueError:
                    limit = 900
                self._send(200, host_history(limit))
            elif path == "/services/probe":
                self._send(200, services_probe())
            elif path == "/jobs":
                self._result(job_list())
            elif (match := re.fullmatch(r"/jobs/(.+)", path)):
                self._result(job_get(unquote(match.group(1))))
            else:
                self._send(404, {"ok": False, "error": "not_found"})
        except Exception as exc:  # defensive HTTP boundary
            audit(f"GET path={path} exception={type(exc).__name__}:{exc}")
            self._send(500, {"ok": False, "error": "internal"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._post_authorized():
            return
        path = (urlparse(self.path).path.rstrip("/") or "/")
        body = self._read_json()
        try:
            if path == "/host/fan":
                self._result(host_fan_set(body))
                return
            if path == "/host/chassis-fan":
                self._result(host_chassis_fan_set(body))
                return
            if path == "/host/systemd/restart":
                self._result(host_systemd_restart(body))
                return
            if path == "/host/packages/hold":
                self._result(host_package_hold(body))
                return
            if path == "/host/cron":
                self._result(host_cron_save(body))
                return
            if path == "/host/ollama/models":
                self._result(host_ollama_models(body))
                return
            if path == "/docker/images/pull":
                self._result(job_start("image-pull", body), success=202)
                return
            if path == "/docker/images/remove":
                self._result(docker_image_remove(body))
                return
            if path == "/ops/backup/run":
                self._result(job_start("backup", {}), success=202)
                return
            if path == "/ops/backup/delete":
                self._result(backup_delete(body))
                return
            if path == "/ops/inbox/archive-stale":
                hours = float(body.get("max_age_hours") or 48)
                self._result(ops_inbox_archive_stale(hours))
                return
            if path == "/ops/workboard/command":
                result = workboard_command_post(body, board_loader=ops_workboard_data)
                if result.get("ok"):
                    # Ids only. Reason and note stay out of this line; the runner
                    # writes the masked audit record.
                    audit(
                        "workboard-command accept uuid=%s verb=%s user=%s"
                        % (result.get("uuid"), body.get("verb"), body.get("user"))
                    )
                self._result(result)
                return
            if path == "/ops/workboard/refusal":
                # Server-to-server from TowerController after a PHP-layer
                # refusal (WP-S1 fix R6d). Token-checked like every POST here;
                # only verb, user and reason are read, each as a safe token.
                self._result(workboard_php_refusal(body))
                return
            if match := re.fullmatch(r"/jobs/([a-z-]+)", path):
                self._result(job_start(match.group(1), body))
                return
            if match := re.fullmatch(r"/containers/(.+)/(start|stop|restart|kill)", path):
                self._result(container_action(unquote(match.group(1)), match.group(2)))
                return
            if match := re.fullmatch(r"/containers/(.+)/recreate", path):
                overrides = {
                    "env_set": body.get("env_set"),
                    "env_unset": body.get("env_unset"),
                    "memory": body.get("memory"),
                    "cpus": body.get("cpus"),
                    "restart_policy": body.get("restart_policy"),
                }
                self._result(
                    container_recreate(
                        unquote(match.group(1)),
                        bool(body.get("pull")),
                        overrides,
                    )
                )
                return
            if match := re.fullmatch(r"/containers/(.+)/rename", path):
                self._result(container_rename(unquote(match.group(1)), str(body.get("name") or body.get("new_name") or "")))
                return
            if match := re.fullmatch(r"/containers/(.+)/exec", path):
                self._result(container_exec(unquote(match.group(1)), body))
                return
            if match := re.fullmatch(r"/stacks/(up|down|restart|pull|rebuild)", path):
                self._result(job_start("stack-action", {**body, "action": match.group(1)}), success=202)
                return
            self._send(404, {"ok": False, "error": "not_found"})
        except Exception as exc:  # defensive HTTP boundary
            audit(f"POST path={path} exception={type(exc).__name__}:{exc}")
            self._send(500, {"ok": False, "error": "internal"})


def main() -> None:
    controller = _chassis()
    try:
        reapply = controller.re_apply()
        audit(f"chassis-fan startup re-apply ok={reapply.get('ok')}")
    except Exception as exc:  # noqa: BLE001
        audit(f"chassis-fan startup re-apply error={exc}")
    controller.start_sampler()
    global _SMART_SAMPLER
    try:
        _SMART_SAMPLER = SmartTrendSampler(
            OPS_ROOT / "state" / "smart-trend.jsonl",
            _smart_trend_disks,
            interval_s=600,
        )
        _SMART_SAMPLER.start()
        audit("smart-trend sampler started")
    except Exception as exc:  # noqa: BLE001
        audit(f"smart-trend sampler error={exc}")
    global _TEMP_SAMPLER
    try:
        _TEMP_SAMPLER = TempHistorySampler(
            OPS_ROOT / "state" / "temp-history.jsonl",
            _temp_history_sample,
            interval_s=60,
        )
        _TEMP_SAMPLER.start()
        audit("temp-history sampler started")
    except Exception as exc:  # noqa: BLE001
        audit(f"temp-history sampler error={exc}")
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    server.daemon_threads = True
    print(
        f"nc-tower-sidecar listening on {BIND}:{PORT} "
        f"version={SIDECAR_VERSION} "
        f"token={'configured' if TOKEN else 'missing-health-only'}",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
