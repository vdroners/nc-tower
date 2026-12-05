#!/usr/bin/env python3
# ccguard.py <log> <shell_pid> : in-job usage guard for ccjob (Sarge 2026-11-14).
# Polls the job log every CC_GUARD_POLL_SEC seconds (default 1; was 2) so a single
# in-flight job can be stopped at 98%. Combined with 1 job per profile (Sarge 2026-12-02
# 8:11 AM PT) this is what keeps a 5-hour window from overshooting to 101%.
# Stops the claude child of <shell_pid> with SIGINT when the newest rate_limit_event shows
# five_hour >= 98% (Sarge 2026-11-19 8:50 AM PT; was 95%), isUsingOverage/overageInUse true,
# or a non-allowed status (blocked, rejected, ...) -- those three stop immediately.
#
# Exception (Sarge 2026-12-02 11:38 PM PT): profile 2 (Pro) overage is allowed
# for ALL jobs until 2026-12-03 08:00 America/Los_Angeles, then auto-expires
# back to no overage (date-bounded config; no manual revert). Profile is detected
# via CC_PROFILE=2 or CLAUDE_CONFIG_DIR ending in .claude-profile2. Profile 1
# (Team) is never approved. When the exception applies, skip the five_hour 98%
# stop and the "overage in use" stop. If the included five-hour window is full
# (status/five_hour status "rejected" at util 1) but overageStatus is allowed,
# that is overage starting, not a billing refusal — do not stop. Stop if
# overageStatus itself is not allowed, or if status is blocked/payment_required/etc.
import json, os, signal, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
# Exclusive end: at 08:00:00 PT the window is closed.
OVERAGE_OK_UNTIL = datetime(2026, 12, 3, 8, 0, 0, tzinfo=PT)

LIMIT = float(os.environ.get("CC_GUARD_LIMIT", "0.98"))
# Weekly stop (Alfred 2026-11-22, enforces Sarge weekly gate 98% + no overage): seven_day >= 98% stops the job.
WLIMIT = float(os.environ.get("CC_GUARD_WEEKLY", "0.98"))


def _now_pt(now=None):
    if now is None:
        return datetime.now(PT)
    if now.tzinfo is None:
        return now.replace(tzinfo=PT)
    return now.astimezone(PT)


def p2_overage_window_open(now=None):
    """True until OVERAGE_OK_UNTIL (exclusive), America/Los_Angeles."""
    return _now_pt(now) < OVERAGE_OK_UNTIL


def _is_profile2():
    if os.environ.get("CC_PROFILE") == "2":
        return True
    cfg = (os.environ.get("CLAUDE_CONFIG_DIR") or "").rstrip("/")
    return cfg.endswith(".claude-profile2")


def p2_overage_allowed(now=None):
    """True for profile 2 jobs while the overnight overage window is open."""
    if not _is_profile2():
        return False
    return p2_overage_window_open(now)


def kids():
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try:
            st = open(f"/proc/{p}/stat").read()
            ppid = int(st.rsplit(")", 1)[1].split()[1])
            cmd = open(f"/proc/{p}/cmdline","rb").read().split(b"\0")[0].decode(errors="ignore")
            if ppid == spid and ("claude" in open(f"/proc/{p}/comm").read() or cmd.endswith("/claude")):
                out.append(int(p))
        except Exception: pass
    return out


def overage_is_allowed(info):
    """True when the account says extra usage is allowed (not when the included window is full)."""
    st = info.get("overageStatus")
    if st in ("allowed", "allowed_warning"):
        return True
    if info.get("overageEnabled") is True and st in (None, "allowed", "allowed_warning"):
        return True
    return False


def trip(info, now=None):
    allow = p2_overage_allowed(now)
    ov_ok = overage_is_allowed(info)
    fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
    u = fh.get("utilization", info.get("utilization") if info.get("rateLimitType") == "five_hour" else None)
    ov_st = info.get("overageStatus")
    if ov_st not in (None, "allowed", "allowed_warning"):
        return "overage status " + str(ov_st)
    if info.get("isUsingOverage") or info.get("overageInUse"):
        if not (allow and ov_ok):
            return "overage in use"
    st = info.get("status")
    # When p2 overage is in force and the account allows overage, a
    # top-level or five_hour status of "rejected" at a full included window
    # means the included quota is exhausted and overage is starting — not a
    # billing refusal. Other statuses (blocked, payment_required, ...) still stop.
    ok_st = (None, "allowed", "allowed_warning")
    if allow and ov_ok:
        ok_st = ok_st + ("rejected",)
    if st not in ok_st:
        return "status " + str(st)
    fh_st = fh.get("status")
    if fh_st not in ok_st:
        return "five_hour status " + str(fh_st)
    if u is not None and u >= LIMIT:
        if not (allow and ov_ok):
            return f"five_hour {u:.0%} >= {LIMIT:.0%}"
    sd = ((info.get("unifiedWindows") or {}).get("seven_day") or {}).get("utilization")
    if sd is None and info.get("rateLimitType") == "seven_day": sd = info.get("utilization")
    skip_weekly = allow and os.environ.get("CC_GUARD_SKIP_WEEKLY") == "1"
    if sd is not None and sd >= WLIMIT and not skip_weekly:
        return f"seven_day {sd:.0%} >= {WLIMIT:.0%}"
    return None


# --- Fresh-reading stop (Alfred 2026-12-04 14:52 PT incident) ---------------
# The job log only carries rate_limit_info at message boundaries and only for
# this job's own traffic. Other p1 users (e.g. an interactive Claude Code
# session on the same ~/.claude) can push the window past 98% unseen: on
# 2026-12-04 the log said 82% while a fresh probe said 101% + overage.
# So the guard also (a) watches the shared usage stamp written by every fresh
# probe / ccguard, and (b) runs its own fresh probe every CC_GUARD_PROBE_SEC
# (default 180 s; 60 s once the last known util >= 0.80).
STAMP_DIR = os.path.expanduser("~/claude-jobs/queue")
PROBE_SEC = float(os.environ.get("CC_GUARD_PROBE_SEC", "180"))
PROBE_SEC_HOT = float(os.environ.get("CC_GUARD_PROBE_SEC_HOT", "60"))


def _profile():
    return 2 if _is_profile2() else 1


def info_from_reading(rec):
    """ccprofile reading/stamp dict -> rate_limit_info-shaped dict for trip()."""
    if not isinstance(rec, dict) or rec.get("util") is None:
        return None
    return {
        "status": rec.get("status"),
        "isUsingOverage": bool(rec.get("overage")),
        "overageStatus": rec.get("overage_status") or "allowed",
        "unifiedWindows": {
            "five_hour": {"utilization": rec.get("util"), "status": rec.get("fh_status")},
            "seven_day": {"utilization": rec.get("weekly")},
        },
    }


def fresh_stamp_info(profile, since, now=None):
    """Usage stamp newer than `since` and not past its reset -> info, else None."""
    now = time.time() if now is None else now
    try:
        rec = json.load(open(os.path.join(STAMP_DIR, "usage-stamp-p%d.json" % profile)))
    except Exception:
        return None
    try:
        if float(rec.get("seen_epoch") or 0) < since:
            return None
        if rec.get("resets_at") is not None and now >= float(rec["resets_at"]):
            return None
    except (TypeError, ValueError):
        return None
    return info_from_reading(rec)


def fresh_probe_info(profile):
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ccprofile
        return info_from_reading(ccprofile.probe(profile, force=True))
    except Exception:
        return None


def probe_due(last_probe, last_util, now):
    every = PROBE_SEC_HOT if (last_util is not None and last_util >= 0.80) else PROBE_SEC
    return now - last_probe >= every


def _self_test() -> int:
    """Dry check of the date-bounded profile-2 overage window. No credentials."""
    fails = []

    def check(name, got, expect):
        if got != expect:
            fails.append(f"{name}: got {got!r}, expected {expect!r}")

    before = datetime(2026, 12, 3, 7, 59, 59, tzinfo=PT)
    at_end = datetime(2026, 12, 3, 8, 0, 0, tzinfo=PT)
    after = datetime(2026, 12, 3, 8, 0, 1, tzinfo=PT)
    check("window 07:59:59", p2_overage_window_open(before), True)
    check("window 08:00:00", p2_overage_window_open(at_end), False)
    check("window 08:00:01", p2_overage_window_open(after), False)

    mid = {
        "isUsingOverage": True,
        "overageInUse": True,
        "overageStatus": "allowed",
        "overageEnabled": True,
        "status": "rejected",
        "unifiedWindows": {
            "five_hour": {"utilization": 1.0, "status": "rejected"},
            "seven_day": {"utilization": 0.50},
        },
    }
    weekly = dict(mid)
    weekly["unifiedWindows"] = {
        "five_hour": {"utilization": 1.0, "status": "rejected"},
        "seven_day": {"utilization": 0.99},
    }
    pay = dict(mid)
    pay["overageStatus"] = "payment_required"

    saved = {k: os.environ.get(k) for k in ("CC_PROFILE", "CLAUDE_CONFIG_DIR", "CC_GUARD_MDU", "CC_GUARD_ALLOW_OVERAGE", "CC_GUARD_SKIP_WEEKLY")}

    def setenv(**kwargs):
        for k in ("CC_PROFILE", "CLAUDE_CONFIG_DIR", "CC_GUARD_MDU", "CC_GUARD_ALLOW_OVERAGE", "CC_GUARD_SKIP_WEEKLY"):
            if k in kwargs and kwargs[k] is None:
                os.environ.pop(k, None)
            elif k in kwargs:
                os.environ[k] = kwargs[k]

    try:
        # Profile 2, no MDU/overage flags, during the window: allow overage.
        setenv(CC_PROFILE="2", CLAUDE_CONFIG_DIR=None, CC_GUARD_MDU=None, CC_GUARD_ALLOW_OVERAGE=None, CC_GUARD_SKIP_WEEKLY=None)
        check("p2 via CC_PROFILE", _is_profile2(), True)
        check("p2 allow before 8am", p2_overage_allowed(before), True)
        check("p2 trip overage during window", trip(mid, now=before), None)
        check("p2 trip weekly still stops", trip(weekly, now=before), "seven_day 99% >= 98%")
        check("p2 payment_required still stops", trip(pay, now=before), "overage status payment_required")
        check("p2 trip after 8am", trip(mid, now=at_end), "overage in use")

        # Identified only by CLAUDE_CONFIG_DIR.
        setenv(CC_PROFILE=None, CLAUDE_CONFIG_DIR="/home/vdroners/.claude-profile2")
        check("p2 via config dir", _is_profile2(), True)
        check("p2 config-dir trip during window", trip(mid, now=before), None)

        # Profile 1 never approved, even during the window, even with old MDU flags.
        setenv(CC_PROFILE="1", CLAUDE_CONFIG_DIR=None, CC_GUARD_MDU="1", CC_GUARD_ALLOW_OVERAGE="1")
        check("p1 is not profile 2", _is_profile2(), False)
        check("p1 never allowed", p2_overage_allowed(before), False)
        check("p1 trip during window", trip(mid, now=before), "overage in use")
        check("p1 five_hour 98%", trip({
            "status": "allowed",
            "unifiedWindows": {"five_hour": {"utilization": 0.99, "status": "allowed"}},
        }, now=before), "five_hour 99% >= 98%")
        # Fresh-reading stop: stamp/probe readings feed trip().
        setenv(CC_PROFILE="1", CLAUDE_CONFIG_DIR=None, CC_GUARD_MDU=None, CC_GUARD_ALLOW_OVERAGE=None)
        r101 = {"util": 1.01, "weekly": 0.69, "status": "rejected", "fh_status": "rejected", "overage": True}
        check("p1 fresh 101% overage stops", trip(info_from_reading(r101), now=at_end) is not None, True)
        r82 = {"util": 0.82, "weekly": 0.66, "status": "allowed_warning", "fh_status": "allowed", "overage": False}
        check("p1 fresh 82% runs", trip(info_from_reading(r82), now=at_end), None)
        r98 = dict(r82, util=0.98)
        check("p1 fresh 98% stops", trip(info_from_reading(r98), now=at_end), "five_hour 98% >= 98%")
        rov = dict(r82, overage=True)
        check("p1 overage flag alone stops", trip(info_from_reading(rov), now=at_end), "overage in use")
        check("none reading", info_from_reading({"util": None}), None)
        check("probe due cold", probe_due(0, 0.5, PROBE_SEC - 1), False)
        check("probe due cold elapsed", probe_due(0, 0.5, PROBE_SEC), True)
        check("probe due hot", probe_due(0, 0.85, PROBE_SEC_HOT), True)
        import tempfile
        global STAMP_DIR
        _sd = STAMP_DIR
        STAMP_DIR = tempfile.mkdtemp()
        try:
            t = 1_000_000.0
            json.dump(dict(r101, seen_epoch=t, resets_at=t + 3600), open(os.path.join(STAMP_DIR, "usage-stamp-p1.json"), "w"))
            check("stamp newer than start used", fresh_stamp_info(1, t - 10, now=t + 1) is not None, True)
            check("stamp older than start ignored", fresh_stamp_info(1, t + 10, now=t + 11), None)
            check("stamp after reset ignored", fresh_stamp_info(1, t - 10, now=t + 3601), None)
            check("missing p2 stamp", fresh_stamp_info(2, 0, now=t), None)
        finally:
            STAMP_DIR = _sd
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    if fails:
        print("ccguard self-test FAIL")
        for f in fails:
            print("  " + f)
        return 1
    print("ccguard self-test OK: p2 overage for all jobs until 2026-12-03 08:00 PT, then auto-expires; p1 never")
    print(f"  now PT: {_now_pt().strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"  window open: {p2_overage_window_open()}")
    print(f"  expires: {OVERAGE_OK_UNTIL.strftime('%Y-%m-%d %H:%M %Z')}")
    return 0


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] in ("--self-test", "--dry-check"):
        sys.exit(_self_test())
    log, spid = sys.argv[1], int(sys.argv[2])
    pos, seen = 0, False
    started = time.time()
    last_probe, last_util = started, None
    while True:
        time.sleep(float(os.environ.get('CC_GUARD_POLL_SEC', '1')))
        k = kids()
        if k: seen = True
        elif seen: sys.exit(0)
        try:
            with open(log) as f:
                f.seek(pos); chunk = f.read(); pos = f.tell()
        except FileNotFoundError:
            continue
        infos = []
        for line in chunk.splitlines():
            if "rate_limit_info" not in line: continue
            try: infos.append((json.loads(line).get("rate_limit_info") or {}, "job log"))
            except Exception: continue
        if seen:
            si = fresh_stamp_info(_profile(), started)
            if si: infos.append((si, "fresh usage stamp"))
            nowt = time.time()
            if probe_due(last_probe, last_util, nowt):
                last_probe = nowt
                pi = fresh_probe_info(_profile())
                if pi: infos.append((pi, "fresh probe"))
        for info, src in infos:
            try:
                fhu = ((info.get("unifiedWindows") or {}).get("five_hour") or {}).get("utilization")
                if fhu is not None: last_util = max(last_util or 0, float(fhu))
            except Exception: pass
            why = trip(info)
            if why and src != "job log": why = f"{why} ({src})"
            if why:
                with open(log, "a") as f:
                    f.write(f"\nCCGUARD STOP {time.strftime('%F %T')}: {why}\n")
                # Stamp the profile so jobqueue/ccprofile will not reuse a stale
                # under-cap probe (2026-12-04 5:53-5:56 PT p1 relaunch).
                try:
                    fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
                    sd = (info.get("unifiedWindows") or {}).get("seven_day") or {}
                    rec = {
                        "util": fh.get("utilization"),
                        "weekly": sd.get("utilization"),
                        "status": info.get("status"),
                        "fh_status": fh.get("status"),
                        "overage": bool(info.get("isUsingOverage") or info.get("overageInUse")),
                        "resets_at": fh.get("resetsAt") or info.get("resetsAt"),
                        "seen_epoch": time.time(),
                        "source": "ccguard-stamp",
                        "profile": 2 if _is_profile2() else 1,
                    }
                    stamp = os.path.join(os.path.expanduser("~/claude-jobs/queue"),
                                         "usage-stamp-p%d.json" % rec["profile"])
                    os.makedirs(os.path.dirname(stamp), exist_ok=True)
                    with open(stamp, "w", encoding="utf-8") as sf:
                        json.dump(rec, sf)
                        sf.write("\n")
                except Exception:
                    pass
                for p in kids():
                    try: os.kill(p, signal.SIGINT)
                    except Exception: pass
                time.sleep(5)
                for p in kids():
                    try: os.kill(p, signal.SIGTERM)
                    except Exception: pass
                sys.exit(3)
