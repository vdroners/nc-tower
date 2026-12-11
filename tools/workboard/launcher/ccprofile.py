#!/usr/bin/env python3
"""ccprofile.py : pick a Claude Code account profile for ccjob / jobqueue (ALF-49, 2026-12-02).

  ccprofile.py resolve [1|2|auto]  choose a profile and apply the 98% / no-overage launch gate
  ccprofile.py probe 1|2           fresh 5-hour usage reading for one profile
  ccprofile.py hold                print whether profile 1 is still on hold (no API call)

Exit 0 if the resolved profile passes the launch gate (or a probe succeeded).
Exit 3 if the launch gate blocks. Exit 2 for bad args.

Bash: eval "$(python3 ~/.local/bin/ccprofile.py resolve "${CC_PROFILE:-auto}")"

Profile 2 sets CLAUDE_CONFIG_DIR=~/.claude-profile2. Profile 1 uses the default ~/.claude
(CLAUDE_CONFIG_DIR is unset). Default CC_PROFILE is auto: use profile 2 while profile 1 is
on hold (until Thu Dec 3, 2026 4:00 AM PT, or CC_PROFILE1_HOLD_UNTIL / ~/claude-jobs
.cc-profile1-hold-until) or fails the launch gate; otherwise use profile 1.

Launch gate (per profile, same as jobqueue): 5-hour usage < 98% (CC_LAUNCH_UNDER), no
overage, weekly < 98%. allowed_warning is not a pass when util is at or above the cap.
A newer CCGUARD/job stamp overrides a stale lower probe. Fail closed if a reading is missing. The in-job
stop at 98% stays in ccguard.py and is already per-job.

Overage approval (WP-S2, Sarge 2026-12-03 9:36/9:39 AM PT): profile 2 overage is allowed
only while ~/claude-jobs/approvals/overage-p2.json is a valid approval written by the Work
page runner (overage_approval.py: account p2, until strictly in the future, at most 12 h
from its at stamp and from now). While approved, the launch gate skips the "overage in
use" block for profile 2 and accepts a status of "rejected". The 5-hour 98% and weekly
98% blocks always apply; an approval never lifts them. A missing, malformed, expired or
foreign file is no approval (fail closed). Profile 1 is never approved and its file is
never read. This replaces the expired P2_OVERAGE_OK_UNTIL date (2026-12-03 08:00 PT).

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
JOBS = os.environ.get("CCPROFILE_JOBS") or os.environ.get("JOBQUEUE_JOBS") or os.environ.get("JOBADVANCE_JOBS") or os.path.join(HOME, "claude-jobs")
HOLD_FILE = os.path.join(JOBS, ".cc-profile1-hold-until")
PROFILE2_DIR_DEFAULT = os.path.join(HOME, ".claude-profile2")
CLAUDE_BIN_DEFAULT = (
    "/home/vdroners/.nvm/versions/node/v24.18.0/lib/node_modules/"
    "@anthropic-ai/claude-code/node_modules/@anthropic-ai/claude-code-linux-x64/claude"
)
LAUNCH_UNDER = float(os.environ.get("CC_LAUNCH_UNDER", "0.98"))
WEEKLY_LIMIT = float(os.environ.get("CC_GUARD_WEEKLY", "0.98"))
# Tests point this at a temp dir; None means ~/claude-jobs/approvals. Not read from the env.
APPROVALS_DIR: str | None = None


def _approval_module():
    """overage_approval.py from this file's directory, or None (then: never approved)."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import overage_approval
        return overage_approval
    except Exception:
        return None


def p2_overage_approved(now: datetime | None = None) -> bool:
    """True only while the profile-2 approval file is valid (WP-S2). Fails closed."""
    mod = _approval_module()
    if mod is None:
        return False
    if now is None:
        epoch = time.time()
    else:
        epoch = (now if now.tzinfo is not None else now.replace(tzinfo=PT)).timestamp()
    try:
        ok, _why, _until = mod.check("p2", now=epoch, approvals_dir=APPROVALS_DIR)
    except Exception:
        return False
    return ok is True
FRESH_MAX_AGE_S = int(os.environ.get("CC_PROBE_MAX_AGE_S", "600"))
ALLOWED = ("allowed", "allowed_warning")



def usage_stamp_path(profile: int) -> str:
    return os.path.join(JOBS, "queue", "usage-stamp-p%d.json" % profile)


def write_usage_stamp(profile: int, reading: dict) -> None:
    """Persist a launch-gate reading (from a probe or a CCGUARD stop). No secrets."""
    if profile not in (1, 2) or not isinstance(reading, dict) or reading.get("util") is None:
        return
    rec = {
        "util": reading.get("util"),
        "weekly": reading.get("weekly"),
        "status": reading.get("status"),
        "fh_status": reading.get("fh_status"),
        "overage": bool(reading.get("overage")),
        "resets_at": reading.get("resets_at"),
        "seen_epoch": reading.get("seen_epoch") or time.time(),
        "source": reading.get("source") or "stamp",
        "profile": profile,
    }
    path = usage_stamp_path(profile)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
            fh.write("\n")
    except OSError:
        pass


def read_usage_stamp(profile: int) -> dict | None:
    path = usage_stamp_path(profile)
    try:
        rec = json.loads(open(path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(rec, dict) or rec.get("util") is None:
        return None
    rec.setdefault("source", "usage-stamp")
    return rec


def merge_usage_readings(*readings):
    """Conservative merge for the launch gate.

    A stale lower probe must not hide a newer higher reading (ccguard / job log)
    for the same un-reset 5-hour window. After resets_at, those readings expire.
    """
    now = time.time()
    live = []
    for r in readings:
        if not isinstance(r, dict) or r.get("util") is None:
            continue
        reset = r.get("resets_at")
        try:
            if reset is not None and now >= float(reset):
                continue
        except (TypeError, ValueError):
            pass
        live.append(r)
    if not live:
        return None
    return max(live, key=lambda r: (float(r.get("util") or 0), float(r.get("seen_epoch") or 0)))


def stamp_expired_by_reset(reading, now=None) -> bool:
    """True when a stamp/reading has a resets_at that is already in the past."""
    if not isinstance(reading, dict) or reading.get("resets_at") is None:
        return False
    if now is None:
        now = time.time()
    try:
        return float(now) >= float(reading["resets_at"])
    except (TypeError, ValueError):
        return False


def post_reset_probe_marker_path(profile: int) -> str:
    return os.path.join(JOBS, "queue", "post-reset-probe-p%d.json" % profile)


def already_probed_after_reset(profile: int, resets_at, now=None) -> bool:
    """True if we already ran the one allowed post-reset probe for this resets_at."""
    try:
        rec = json.loads(open(post_reset_probe_marker_path(profile), encoding="utf-8").read())
    except (OSError, json.JSONDecodeError, TypeError):
        return False
    if not isinstance(rec, dict):
        return False
    try:
        return rec.get("resets_at") is not None and float(rec["resets_at"]) == float(resets_at)
    except (TypeError, ValueError):
        return False


def mark_probed_after_reset(profile: int, resets_at, now=None) -> None:
    if resets_at is None:
        return
    path = post_reset_probe_marker_path(profile)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "profile": profile,
                "resets_at": resets_at,
                "probed_at": now if now is not None else time.time(),
            }, fh)
            fh.write("\n")
    except OSError:
        pass


def needs_post_reset_probe(profile: int, stamp, merged, now=None) -> bool:
    """True when the only reading expired at resets_at and we have not probed this reset yet.

    A missing stamp (never seen usage) is not a post-reset case and must not
    trigger a probe or be treated as under the cap.
    """
    if merged is not None and merged.get("util") is not None:
        return False
    if not stamp_expired_by_reset(stamp, now=now):
        return False
    return not already_probed_after_reset(profile, stamp.get("resets_at"), now=now)


def resolve_with_readings(want: str, readings: dict, now: datetime | None = None) -> dict:
    """Pick a profile from already-fetched readings. No API call. Testable."""
    want = (want or "auto").strip().lower()
    if want not in ("1", "2", "auto"):
        return {
            "profile": None, "reason": f"invalid CC_PROFILE={want} (use 1, 2, or auto)",
            "config_dir": "", "gate": "blocked", "gate_reasons": [f"invalid CC_PROFILE={want}"],
            "reading": None,
        }
    r1 = readings.get(1)
    r2 = readings.get(2)
    reason_parts: list[str] = []
    if want in ("1", "auto") and profile1_on_hold(now):
        profile, reading = 2, r2
        reason_parts.append(hold_reason() + f" (CC_PROFILE={want} -> profile 2)")
    elif want == "1":
        profile, reading = 1, r1
        reason_parts.append("CC_PROFILE=1")
    elif want == "2":
        profile, reading = 2, r2
        reason_parts.append("CC_PROFILE=2")
    else:
        w1 = gate_reasons(r1, profile=1, now=now)
        if not w1:
            return _result(1, ["auto: profile 1 under launch gate"], "ok", [], r1)
        profile, reading = 2, r2
        reason_parts.append("auto: profile 1 capped or unreadable (" + "; ".join(w1) + ")")
    why = gate_reasons(reading, profile=profile, now=now)
    return _result(profile, reason_parts, "ok" if not why else "blocked", why, reading)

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
        stamp = read_usage_stamp(profile)
        if cached and cached["age_s"] <= FRESH_MAX_AGE_S:
            cached["note"] = f"reused probe age {int(cached['age_s'])}s"
            merged = merge_usage_readings(cached, stamp)
            if merged is not None:
                if merged is not cached:
                    merged["note"] = (cached.get("note") or "") + "; merged newer/higher usage stamp"
                return merged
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
        stamp = read_usage_stamp(profile)
        if stamp and stamp.get("util") is not None:
            stamp["note"] = "fresh probe gave no rate_limit_info; using usage stamp"
            return stamp
        return {"util": None, "note": f"fresh probe gave no rate_limit_info (rc={rc})", "seen_epoch": None, "source": "probe"}
    parsed.update(source="fresh probe", seen_epoch=t0, profile=profile)
    merged = merge_usage_readings(parsed, read_usage_stamp(profile)) or parsed
    write_usage_stamp(profile, merged)
    return merged


def gate_reasons(reading: dict | None, launch_under: float = LAUNCH_UNDER, profile: int | None = None, now: datetime | None = None) -> list[str]:
    why: list[str] = []
    if not reading or reading.get("util") is None:
        why.append((reading or {}).get("note") or "fresh usage unreadable")
        return why
    seen = reading.get("seen_epoch")
    if seen is None or time.time() - seen > FRESH_MAX_AGE_S:
        why.append(f"fresh usage reading older than {FRESH_MAX_AGE_S // 60} min")
    # Profile 1 never consults an approval file (Sarge: Team overage never).
    allow_p2 = profile == 2 and p2_overage_approved(now)
    # 5 h 98% always blocks, approved or not (WP-S2 plan 6.2).
    if reading["util"] >= launch_under:
        why.append(f"fresh 5h {reading['util']:.0%} >= launch limit {launch_under:.0%}")
    if reading.get("overage"):
        if not allow_p2:
            why.append("fresh reading: overage in use")
    weekly = reading.get("weekly")
    if weekly is not None and weekly >= WEEKLY_LIMIT:
        why.append(f"fresh weekly {weekly:.0%} >= {WEEKLY_LIMIT:.0%} (weekly gate)")
    ok_st = ALLOWED
    if allow_p2:
        # Approved overage: "rejected" is the included window filling, not a billing refusal.
        ok_st = ALLOWED + ("rejected",)
    if reading.get("status") not in ok_st or reading.get("fh_status") not in (None,) + ok_st:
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
            # Sarge 2026-12-04 18:01: profile 1 hold is absolute; a forced 1 is redirected to 2.
            profile = 2
            reason_parts.append(hold_reason() + " (CC_PROFILE=1 forced -> redirected to profile 2)")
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
            r1 = probe(1, force=True)
            r2 = None
            w1 = gate_reasons(r1, profile=1)
            if not w1:
                return _result(1, ["auto: profile 1 under launch gate"], "ok", [], r1)
            r2 = probe(2, force=True)
            return resolve_with_readings("auto", {1: r1, 2: r2})

    if profile == 2:
        missing = profile2_ready()
        if missing:
            return _result(2, reason_parts, "blocked", [missing], None)

    reading = None
    why: list[str] = []
    if do_probe:
        reading = probe(profile, force=True)
        why = gate_reasons(reading, profile=profile)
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



def _self_test() -> int:
    """Dry check of the profile-2 approval-file gate in a temp dir. No API, no credentials."""
    import tempfile
    global APPROVALS_DIR
    fails: list[str] = []

    def check(name, got, expect):
        if got != expect:
            fails.append(f"{name}: got {got!r}, expected {expect!r}")

    def stamp(epoch):
        return datetime.fromtimestamp(epoch, ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")

    now_s = float(int(time.time()))
    now = datetime.fromtimestamp(now_s, PT)
    reading = {"util": 0.50, "weekly": 0.50, "overage": True, "status": "rejected",
               "fh_status": "allowed", "seen_epoch": time.time(), "note": "test"}
    saved = APPROVALS_DIR
    APPROVALS_DIR = tempfile.mkdtemp(prefix="ccprofile-selftest-")
    try:
        os.chmod(APPROVALS_DIR, 0o700)

        def approve(account, at, until):
            path = os.path.join(APPROVALS_DIR, f"overage-{account}.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"account": account, "user": "selftest", "at": stamp(at), "until": stamp(until),
                           "duration_s": int(until - at), "reason": ""}, fh)
            os.chmod(path, 0o600)

        check("p2 no file blocks overage", "fresh reading: overage in use" in gate_reasons(reading, profile=2, now=now), True)
        approve("p2", now_s - 60, now_s + 3600)
        approve("p1", now_s - 60, now_s + 3600)
        check("p2 approved allows overage/rejected", gate_reasons(reading, profile=2, now=now), [])
        check("p2 approved 5h 98% still blocks",
              any("launch limit" in w for w in gate_reasons(dict(reading, util=0.985), profile=2, now=now)), True)
        check("p2 approved weekly 98% still blocks",
              any("weekly" in w for w in gate_reasons(dict(reading, weekly=0.99), profile=2, now=now)), True)
        check("p1 with a file still blocked", "fresh reading: overage in use" in gate_reasons(reading, profile=1, now=now), True)
        late = datetime.fromtimestamp(now_s + 3600, PT)
        check("p2 at until is expired", "fresh reading: overage in use" in gate_reasons(reading, profile=2, now=late), True)
    finally:
        APPROVALS_DIR = saved

    if fails:
        print("ccprofile self-test FAIL")
        for f in fails:
            print("  " + f)
        return 1
    print("ccprofile self-test OK: p2 overage only with a valid approval file; 5 h and weekly 98% always block; p1 never")
    print(f"  p2 approved now: {p2_overage_approved()}")
    return 0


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
        _probe_why = gate_reasons(reading, profile=int(a[1]))
        emit_bash(_result(int(a[1]), [f"probe profile {a[1]}"], "ok" if not _probe_why else "blocked", _probe_why, reading))
        return 0 if reading.get("util") is not None else 3
    if cmd == "resolve":
        want = a[1] if len(a) > 1 and not a[1].startswith("-") else os.environ.get("CC_PROFILE", "auto")
        do_probe = "--no-probe" not in a
        result = resolve(want, do_probe=do_probe)
        emit_bash(result)
        if result["gate"] == "blocked":
            return 3
        return 0
    if cmd in ("--self-test", "self-test"):
        return _self_test()
    print("usage: ccprofile.py resolve [1|2|auto] | probe 1|2 | hold | --self-test", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
