#!/usr/bin/env python3
# ccguard.py <log> <shell_pid> : in-job usage guard for ccjob (Sarge 2026-11-14).
# Polls the job log every CC_GUARD_POLL_SEC seconds (default 1; was 2) so a single
# in-flight job can be stopped at 98%. Combined with 1 job per profile (Sarge 2026-12-02
# 8:11 AM PT) this is what keeps a 5-hour window from overshooting to 101%.
# Stops the claude child of <shell_pid> with SIGINT when the newest rate_limit_event shows
# five_hour >= 98% (Sarge 2026-11-19 8:50 AM PT; was 95%), isUsingOverage/overageInUse true,
# or a non-allowed status (blocked, rejected, ...) -- those three stop immediately.
import json, os, signal, sys, time
log, spid = sys.argv[1], int(sys.argv[2])
LIMIT = float(os.environ.get("CC_GUARD_LIMIT", "0.98"))
# Weekly stop (Alfred 2026-11-22, enforces Sarge weekly gate 98% + no overage): seven_day >= 98% stops the job.
WLIMIT = float(os.environ.get("CC_GUARD_WEEKLY", "0.98"))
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
def trip(info):
    fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
    u = fh.get("utilization", info.get("utilization") if info.get("rateLimitType") == "five_hour" else None)
    if info.get("isUsingOverage") or info.get("overageInUse"): return "overage in use"
    if info.get("status") not in (None, "allowed", "allowed_warning"): return "status " + str(info.get("status"))
    if fh.get("status") not in (None, "allowed", "allowed_warning"): return "five_hour status " + str(fh.get("status"))
    if u is not None and u >= LIMIT: return f"five_hour {u:.0%} >= {LIMIT:.0%}"
    sd = ((info.get("unifiedWindows") or {}).get("seven_day") or {}).get("utilization")
    if sd is None and info.get("rateLimitType") == "seven_day": sd = info.get("utilization")
    if sd is not None and sd >= WLIMIT: return f"seven_day {sd:.0%} >= {WLIMIT:.0%}"
    return None
pos, seen = 0, False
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
    for line in chunk.splitlines():
        if "rate_limit_info" not in line: continue
        try: info = json.loads(line).get("rate_limit_info") or {}
        except Exception: continue
        why = trip(info)
        if why:
            with open(log, "a") as f:
                f.write(f"\nCCGUARD STOP {time.strftime('%F %T')}: {why}\n")
            for p in kids():
                try: os.kill(p, signal.SIGINT)
                except Exception: pass
            time.sleep(5)
            for p in kids():
                try: os.kill(p, signal.SIGTERM)
                except Exception: pass
            sys.exit(3)
