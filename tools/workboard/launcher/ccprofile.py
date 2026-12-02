#!/usr/bin/env python3
"""ccprofile.py : pick a Claude Code account profile for ccjob / jobqueue (ALF-49, 2026-12-02).

  ccprofile.py resolve [1|2|auto]  choose a profile and apply the 85% / no-overage launch gate
  ccprofile.py probe 1|2           fresh 5-hour usage reading for one profile
  ccprofile.py hold                print whether profile 1 is still on hold (no API call)

Exit 0 if the resolved profile passes the launch gate (or a probe succeeded).
Exit 3 if the launch gate blocks. Exit 2 for bad args.

Bash: eval "$(python3 ~/.local/bin/ccprofile.py resolve "${CC_PROFILE:-auto}")"

Profile 2 sets CLAUDE_CONFIG_DIR=~/.claude-profile2. Profile 1 uses the default ~/.claude
(CLAUDE_CONFIG_DIR is unset). Default CC_PROFILE is auto: use profile 2 while profile 1 is
on hold (until Thu Dec 3, 2026 4:00 AM PT, or CC_PROFILE1_HOLD_UNTIL / ~/claude-jobs
.cc-profile1-hold-until) or fails the launch gate; otherwise use profile 1.

Launch gate (per profile, same as jobqueue): 5-hour usage < 85% (CC_LAUNCH_UNDER), no
overage, status allowed, weekly < 98%. Fail closed if a reading is missing. The in-job
stop at 98% stays in ccguard.py and is already per-job.

Never prints tokens or credential files.
"""
from __future__ import annotations

import json, os, shlex, subprocess, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
# Standing hold on the original Claude account (Sarge: no Claude until Thu Dec 3, 4 AM PT).
DEFAULT_HOLD_UNTIL = datetime(2026, 12, 3, 4, 0, 0, tzinfo=PT)
HOME = os.path.expanduser("~")
JOBS = os.path.join(HOME, "claude-jobs")
HOLD_FILE = os.path.join(JOBS, ".cc-profile1-hold-until")
PROFILE2_DIR_DEFAULT = os.path.join(HOME, ".claude-profile2")
CLAUDE_BIN_DEFAULT = (
    "/home/vdroners/.nvm/versions/node/v24.18.0/lib/node_modules/"
    "@anthropic-ai/claude-code/node_modules/@anthropic-ai/claude-code-linux-x64/claude"
)
LAUNCH_UNDER = float(os.environ.get("CC_LAUNCH_UNDER", "0.85"))
WEEKLY_LIMIT = float(os.environ.get("CC_GUARD_WEEKLY", "0.98"))
FRESH_MAX_AGE_S = int(os.environ.get("CC_PROBE_MAX_AGE_S", "600"))
ALLOWED = ("allowed", "allowed_warning")


def profile2_dir() -> str:
    return os.path.expanduser(os.environ.get("CC_PROFILE2_DIR") or PROFILE2_DIR_DEFAULT)


def claude_bin() -> str:
    return os.environ.get("CC_BIN") or CLAUDE_BIN_DEFAULT


def config_dir_for(profile: int) -> str:
    """Empty string means the default (~/.claude): callers must UNSET CLAUDE_CONFIG_DIR."""
    return profile2_dir() if profile == 2 else ""


def _parse_when(raw: str) -> datetime:
    raw = raw.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PT)
    return dt


def profile1_hold_until() -> datetime:
    raw = (os.environ.get("CC_PROFILE1_HOLD_UNTIL") or "").strip()
    if not raw and os.path.isfile(HOLD_FILE):
        try:
            raw = open(HOLD_FILE, encoding="utf-8").read().strip()
        except OSError:
            raw = ""
    if raw:
        try:
            return _parse_when(raw)
        except ValueError:
            pass
    return DEFAULT_HOLD_UNTIL


def profile1_on_hold(now: datetime | None = None) -> bool:
    now = now or datetime.now(PT)
    if now.tzinfo is None:
        now = now.replace(tzinfo=PT)
    return now < profile1_hold_until()


def hold_reason() -> str:
    until = profile1_hold_until()
    return f"profile 1 on hold until {until.astimezone(PT).strftime('%Y-%m-%d %H:%M PT')}"


def probe_log_path(profile: int) -> str:
    os.makedirs(os.path.join(JOBS, "queue"), exist_ok=True)
    return os.path.join(JOBS, "queue", f"usage-probe-p{profile}.log")


def _parse_rate_limit(text: str) -> dict | None:
    last = None
    for line in text.splitlines():
        if "rate_limit_info" in line:
            last = line
    if not last:
        return None
    try:
        info = json.loads(last)["rate_limit_info"]
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
    sd = ((info.get("unifiedWindows") or {}).get("seven_day") or {})
    return {
        "util": fh.get("utilization"),
        "weekly": sd.get("utilization"),
        "resets_at": fh.get("resetsAt") or info.get("resetsAt"),
        "overage": bool(info.get("isUsingOverage") or info.get("overageInUse")),
        "status": info.get("status"),
        "fh_status": fh.get("status"),
    }


def _reading_from_log(path: str) -> dict | None:
    try:
        age = time.time() - os.path.getmtime(path)
        text = open(path, errors="replace").read()
    except OSError:
        return None
    parsed = _parse_rate_limit(text)
    if not parsed or parsed.get("util") is None:
        return None
    parsed["source"] = os.path.basename(path)
    parsed["seen_epoch"] = os.path.getmtime(path)
    parsed["age_s"] = age
    return parsed


def probe(profile: int, force: bool | None = None) -> dict:
    """Fresh (or recently cached) usage reading for one profile. Never prints secrets."""
    if profile not in (1, 2):
        raise ValueError("profile must be 1 or 2")
    if force is None:
        force = os.environ.get("CC_FORCE_PROBE") == "1"
    path = probe_log_path(profile)
    if not force:
        cached = _reading_from_log(path)
        if cached and cached["age_s"] <= FRESH_MAX_AGE_S:
            cached["note"] = f"reused probe age {int(cached['age_s'])}s"
            return cached
    env = os.environ.copy()
    cfg = config_dir_for(profile)
    if cfg:
        env["CLAUDE_CONFIG_DIR"] = cfg
    else:
        env.pop("CLAUDE_CONFIG_DIR", None)
    cmd = [
        claude_bin(), "-p", "Reply with the single word OK.",
        "--model", "haiku", "--max-turns", "1",
        "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
        "--no-session-persistence", "--output-format", "stream-json", "--verbose",
    ]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, cwd="/tmp", timeout=120, env=env)
        out, rc = r.stdout, r.returncode
        if r.stderr:
            out = out + ("\n" if out and not out.endswith("\n") else "") + r.stderr
    except Exception as ex:
        return {"util": None, "note": f"fresh probe failed: {type(ex).__name__}", "seen_epoch": None, "source": "probe"}
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"===== usage probe profile={profile} {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} rc={rc} =====\n")
            f.write(out)
    except OSError:
        pass
    parsed = _parse_rate_limit(out)
    if not parsed:
        return {"util": None, "note": f"fresh probe gave no rate_limit_info (rc={rc})", "seen_epoch": None, "source": "probe"}
    parsed.update(source="fresh probe", seen_epoch=t0, profile=profile)
    return parsed


def gate_reasons(reading: dict | None, launch_under: float = LAUNCH_UNDER) -> list[str]:
    why: list[str] = []
    if not reading or reading.get("util") is None:
        why.append((reading or {}).get("note") or "fresh usage unreadable")
        return why
    seen = reading.get("seen_epoch")
    if seen is None or time.time() - seen > FRESH_MAX_AGE_S:
        why.append(f"fresh usage reading older than {FRESH_MAX_AGE_S // 60} min")
    if reading["util"] >= launch_under:
        why.append(f"fresh 5h {reading['util']:.0%} >= launch limit {launch_under:.0%}")
    if reading.get("overage"):
        why.append("fresh reading: overage in use")
    weekly = reading.get("weekly")
    if weekly is not None and weekly >= WEEKLY_LIMIT:
        why.append(f"fresh weekly {weekly:.0%} >= {WEEKLY_LIMIT:.0%} (weekly gate)")
    if reading.get("status") not in ALLOWED or reading.get("fh_status") not in (None,) + ALLOWED:
        why.append(f"fresh usage status {reading.get('status')}/{reading.get('fh_status')}")
    return why


def profile2_ready() -> str | None:
    d = profile2_dir()
    if not os.path.isdir(d):
        return f"profile 2 config dir missing: {d}"
    return None


def resolve(want: str = "auto", do_probe: bool = True) -> dict:
    """Pick a profile and (by default) apply the per-profile launch gate."""
    want = (want or "auto").strip().lower()
    if want not in ("1", "2", "auto"):
        return {
            "profile": None, "reason": f"invalid CC_PROFILE={want} (use 1, 2, or auto)",
            "config_dir": "", "gate": "blocked", "gate_reasons": [f"invalid CC_PROFILE={want}"],
            "reading": None,
        }
    reason_parts: list[str] = []
    if want == "1":
        profile = 1
        if profile1_on_hold():
            reason_parts.append(hold_reason() + " (CC_PROFILE=1 forced)")
        else:
            reason_parts.append("CC_PROFILE=1")
    elif want == "2":
        profile = 2
        reason_parts.append("CC_PROFILE=2")
    else:
        if profile1_on_hold():
            profile = 2
            reason_parts.append(hold_reason())
        elif not do_probe:
            profile = 1
            reason_parts.append("auto: profile 1 preferred (hold over; probe skipped)")
        else:
            r1 = probe(1)
            w1 = gate_reasons(r1)
            if not w1:
                profile = 1
                reason_parts.append("auto: profile 1 under launch gate")
                out = _result(profile, reason_parts, "ok", [], r1)
                return out
            profile = 2
            reason_parts.append("auto: profile 1 capped or unreadable (" + "; ".join(w1) + ")")

    if profile == 2:
        missing = profile2_ready()
        if missing:
            return _result(2, reason_parts, "blocked", [missing], None)

    reading = None
    why: list[str] = []
    if do_probe:
        reading = probe(profile)
        why = gate_reasons(reading)
    gate = "ok" if not why else "blocked"
    if not do_probe:
        gate = "skipped"
    return _result(profile, reason_parts, gate, why, reading)


def _result(profile, reason_parts, gate, why, reading) -> dict:
    return {
        "profile": profile,
        "reason": "; ".join(reason_parts + (["; ".join(why)] if why else [])),
        "config_dir": config_dir_for(profile) if profile else "",
        "gate": gate,
        "gate_reasons": why,
        "reading": reading,
    }


def _fmt_pct(v):
    if v is None:
        return ""
    try:
        return f"{float(v):.4f}"
    except (TypeError, ValueError):
        return ""


def emit_bash(result: dict) -> None:
    """Print KEY=VALUE lines safe for eval. No secrets."""
    r = result.get("reading") or {}
    pairs = {
        "cc_profile": "" if result.get("profile") is None else str(result["profile"]),
        "cc_profile_reason": result.get("reason") or "",
        "cc_profile_config_dir": result.get("config_dir") or "",
        "cc_profile_gate": result.get("gate") or "",
        "cc_profile_util": _fmt_pct(r.get("util")),
        "cc_profile_weekly": _fmt_pct(r.get("weekly")),
        "cc_profile_overage": "1" if r.get("overage") else "0",
        "cc_profile_status": str(r.get("status") or ""),
    }
    for k, v in pairs.items():
        print(f"{k}={shlex.quote(str(v))}")


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    cmd = a[0]
    if cmd == "hold":
        on = profile1_on_hold()
        print(f"cc_profile1_on_hold={1 if on else 0}")
        print(f"cc_profile1_hold_until={shlex.quote(profile1_hold_until().astimezone(PT).strftime('%Y-%m-%d %H:%M PT'))}")
        return 0
    if cmd == "probe":
        if len(a) < 2 or a[1] not in ("1", "2"):
            print("usage: ccprofile.py probe 1|2", file=sys.stderr)
            return 2
        reading = probe(int(a[1]), force=True)
        emit_bash(_result(int(a[1]), [f"probe profile {a[1]}"], "ok" if not gate_reasons(reading) else "blocked", gate_reasons(reading), reading))
        return 0 if reading.get("util") is not None else 3
    if cmd == "resolve":
        want = a[1] if len(a) > 1 and not a[1].startswith("-") else os.environ.get("CC_PROFILE", "auto")
        do_probe = "--no-probe" not in a
        result = resolve(want, do_probe=do_probe)
        emit_bash(result)
        if result["gate"] == "blocked":
            return 3
        return 0
    print("usage: ccprofile.py resolve [1|2|auto] | probe 1|2 | hold", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
