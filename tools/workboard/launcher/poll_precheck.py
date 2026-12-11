#!/usr/bin/env python3
"""poll_precheck : cron/timer pre-check for polling routines (no model use).

  poll_precheck.py [--name NAME ...] [--all] [--out-dir DIR]

For each check it computes a state hash and writes ~/claude-jobs/triage/POLL-<name>.json:
  {"name", "changed": bool, "summary": str, "hash", "prev_hash", "checked_at", "items": n}
A polling routine reads that one file and goes back to sleep when changed=false. The first run is changed=true.
The previous state is kept in <out-dir>/.poll-state/<name>.json (only a hash and the item lines, no secrets).

Built-in checks (name -> what it hashes):
  cursor-agents   running cursorjob / cursor-agent processes (pid + short cmd), cursor queue entries that are
                  launched/queued/paid_wait/held, and the last 5 cursor rows of done.log  ('Keep tabs on Cursor agents')
  builders        every running builder process (cc/grok/cursor/codex/claw) + queue status counts
  done-log        the last 20 done.log rows
Extra checks: ~/.config/jobqueue/poll.json {"checks": {"name": {"cmd": "shell command printing state lines"}}}.
"""
import argparse, hashlib, json, os, re, subprocess, sys
from datetime import datetime

HOME = os.path.expanduser("~")
JOBS = os.environ.get("POLL_JOBS_DIR") or f"{HOME}/claude-jobs"
OUT_DIR = os.environ.get("POLL_OUT_DIR") or f"{JOBS}/triage"
CONFIG = os.environ.get("POLL_CONFIG") or f"{HOME}/.config/jobqueue/poll.json"
PS_CMD = os.environ.get("POLL_PS_CMD")  # tests inject a fixture file path


def _slug(n): return re.sub(r"[^A-Za-z0-9._-]+", "-", n.strip().lower()).strip("-") or "poll"


def _ps_lines(pat):
    if PS_CMD and os.path.isfile(PS_CMD):
        raw = open(PS_CMD).read()
    else:
        raw = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
    out = []
    me = os.getpid()
    for ln in raw.splitlines():
        m = re.match(r"\s*(\d+)\s+(.*)", ln)
        if not m or int(m.group(1)) == me: continue
        cmd = m.group(2)
        if re.search(pat, cmd) and "poll_precheck" not in cmd and not re.search(r"\b(grep|pgrep|ps)\b", cmd.split()[0] if cmd.split() else ""):
            out.append(f"proc {m.group(1)} {cmd[:100]}")
    return sorted(out)


def _queue():
    try: return json.load(open(f"{JOBS}/queue/queue.json")).get("jobs", [])
    except Exception: return []


def _done_tail(n, source=None):
    try: lines = open(f"{JOBS}/done.log", errors="replace").read().splitlines()
    except Exception: return []
    if source: lines = [l for l in lines if re.match(r"\S+ \S+ " + source + r" ", l)]
    return [f"done {l[:200]}" for l in lines[-n:]]


def chk_cursor_agents():
    q = [f"queue {e.get('name')} {e.get('status')}" for e in _queue()
         if (e.get("builder") == "cursor" or str(e.get("type", "")).startswith("cursor"))
         and e.get("status") in ("launched", "queued", "paid_wait", "held")]
    return _ps_lines(r"cursorjob|cursor-agent|/agent( |$)") + sorted(q) + _done_tail(5, "cursor")


def chk_builders():
    st = {}
    for e in _queue(): st[e.get("status")] = st.get(e.get("status"), 0) + 1
    return _ps_lines(r"(^|/)(ccjob|grokjob|cursorjob|codexjob|clawjob)\b|clawjob --name") + [f"queue-status {k}={v}" for k, v in sorted(st.items(), key=lambda x: str(x[0]))]


def chk_done_log(): return _done_tail(20)


BUILTIN = {"cursor-agents": chk_cursor_agents, "builders": chk_builders, "done-log": chk_done_log}


def config_checks():
    try:
        c = json.load(open(CONFIG)).get("checks", {})
    except Exception:
        return {}
    def mk(cmd):
        def f():
            r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=60)
            return sorted(l for l in r.stdout.splitlines() if l.strip())
        return f
    return {_slug(k): mk(v["cmd"]) for k, v in c.items() if isinstance(v, dict) and v.get("cmd")}


def _atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: f.write(text)
    os.replace(tmp, path)


def summarize(prev, cur):
    ps, cs = set(prev or []), set(cur)
    add, rem = sorted(cs - ps), sorted(ps - cs)
    def short(l): return l if len(l) <= 90 else l[:87] + "..."
    parts = []
    if add: parts.append(f"+{len(add)}: " + "; ".join(short(x) for x in add[:4]) + (" ..." if len(add) > 4 else ""))
    if rem: parts.append(f"-{len(rem)}: " + "; ".join(short(x) for x in rem[:4]) + (" ..." if len(rem) > 4 else ""))
    return " | ".join(parts) or "no change"


def run_check(name, fn, out_dir=None, now=None):
    out_dir = out_dir or OUT_DIR
    now = now or datetime.now()
    state_dir = os.path.join(out_dir, ".poll-state"); os.makedirs(state_dir, exist_ok=True)
    sp = os.path.join(state_dir, name + ".json")
    prev = None
    try: prev = json.load(open(sp))
    except Exception: pass
    try:
        items = fn(); err = None
    except Exception as e:
        items, err = [], type(e).__name__
    h = hashlib.sha256("\n".join(items).encode()).hexdigest()[:16]
    if err:   # a failed check never claims "no change": surface it
        res = {"name": name, "changed": True, "summary": f"check failed: {err}", "hash": h, "prev_hash": (prev or {}).get("hash"),
               "checked_at": now.strftime("%Y-%m-%d %H:%M:%S PT"), "items": 0, "error": err}
        _atomic(os.path.join(out_dir, f"POLL-{name}.json"), json.dumps(res) + "\n")
        return res
    changed = prev is None or prev.get("hash") != h
    summary = ("first run: %d item(s)" % len(items)) if prev is None else summarize(prev.get("items"), items)
    res = {"name": name, "changed": changed, "summary": summary if changed else "no change", "hash": h,
           "prev_hash": (prev or {}).get("hash"), "checked_at": now.strftime("%Y-%m-%d %H:%M:%S PT"), "items": len(items)}
    _atomic(sp, json.dumps({"hash": h, "items": items}) + "\n")
    _atomic(os.path.join(out_dir, f"POLL-{name}.json"), json.dumps(res) + "\n")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", action="append"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)
    checks = dict(BUILTIN); checks.update(config_checks())
    names = list(checks) if (a.all or not a.name) else [_slug(n) for n in a.name]
    rc = 0
    for n in names:
        if n not in checks: print(f"unknown check {n}", file=sys.stderr); rc = 2; continue
        r = run_check(n, checks[n], a.out_dir)
        print(f"POLL-{n}.json changed={str(r['changed']).lower()} {r['summary'][:100]}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
