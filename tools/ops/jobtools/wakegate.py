#!/usr/bin/env python3
"""wakegate : decide whether a builder finish event may wake the Grok Bot 'Builder job finished' routine.

Runs the local triage classifier (finish_triage.py) BEFORE any webhook POST. Only wake=true events are POSTed;
the rest are appended to a local suppressed log and go out in the scripted digest.

  wakegate.py decide --job J --tool T [--status S] [--notify-file F] [--chained] [--guard] [--overage] [--json]
  wakegate.py digest [--post] [--dry-run] [--now YYYY-mm-dd HH:MM:SS]

Policy (fail-open: any error in the classifier means wake=true, so a real problem is never swallowed):
  wake=true   triage level PROBLEM; guard stop / overage; non-normal status; ACT whose next step needs a model
              (requeue, fix round, review, check done rows); anything the classifier cannot parse;
              a job matching always_wake in ~/.config/jobqueue/wakegate.json; WAKEGATE_DISABLE=1.
  wake=false  triage level OK; ACT that is AUTO (scripted next step: merge test / launch gate / log-only) for an
              auto job (name has 'auto', free-tier ft-*, chained NO_WEBHOOK, never_wake in the config, or a watcher-owned Track A/C / auto-gate-merge job).
Never prints or logs the webhook URL, key or secret.
"""
import argparse, fnmatch, json, os, re, sys, time
from datetime import datetime

HOME = os.path.expanduser("~")
JOBS = os.environ.get("WAKEGATE_JOBS_DIR") or f"{HOME}/claude-jobs"
TRIAGE_DIR = os.environ.get("WAKEGATE_TRIAGE_DIR") or f"{JOBS}/triage"
CONFIG = os.environ.get("WAKEGATE_CONFIG") or f"{HOME}/.config/jobqueue/wakegate.json"
SUPPRESSED = "suppressed.jsonl"
SUPPRESSED_LOG = "suppressed.log"
DIGEST_CURSOR = ".digest.cursor"
OWNED_DIR = os.environ.get("WAKEGATE_OWNED_DIR") or os.path.join(
    os.environ.get("WAKEGATE_TRIAGE_DIR") or f"{JOBS}/triage", "watcher-owned")
# Lists of jobs a watcher will gate. Overridable (tests inject a fixture).
DEFAULT_OWNED_LISTS = (
    f"{JOBS}/alf51-track-a.list",
    f"{JOBS}/alf51-track-c.list",
)

PROBLEM_NEXT_MODEL = {"requeue", "fix round", "review", "check done rows"}
AUTO_NEXT = {"merge test", "launch gate", "log-only", "none"}
NORMAL_STATUS = ("ok", "ended", "success")


def _stub_scrub():
    import types
    m = types.ModuleType("scrub")
    def scrub_line(text, cap=160):
        t = re.sub(r"(?i)\b(key|token|secret|password|authorization)\b\s*[=:]\s*\S+", r"\1=<redacted>", str(text or ""))
        t = re.sub(r"[A-Za-z0-9_\-]{32,}", "<redacted>", t)
        t = re.sub(r"https?://\S+", "<url>", t)
        return t[:cap]
    m.scrub_line = scrub_line
    return m


def load_triage():
    """Import finish_triage from the launcher dir (next to this file, then ~/.local/bin). Stub scrub if absent."""
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.environ.get("WAKEGATE_TRIAGE_MODULE_DIR"), here, f"{HOME}/.local/bin"):
        if d and os.path.isfile(os.path.join(d, "finish_triage.py")):
            if d not in sys.path: sys.path.insert(0, d)
            try:
                import scrub  # noqa: F401
            except ImportError:
                sys.modules["scrub"] = _stub_scrub()
            import finish_triage
            return finish_triage
    raise ImportError("finish_triage.py not found")


def load_config():
    try:
        c = json.load(open(CONFIG))
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def _matches(name, pats):
    return any(fnmatch.fnmatch(name, p) for p in (pats or []))


def _safe_token(name):
    t = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "")
    return t if t and t not in {".", ".."} and ".." not in t else None


def _owned_lists():
    env = os.environ.get("WAKEGATE_OWNED_LISTS")
    if env is not None:
        return [p for p in env.split(":") if p]
    return list(DEFAULT_OWNED_LISTS)


def load_watcher_owned():
    """Names a Track A / Track C / auto-gate-merge watcher will gate (plus fix-round children)."""
    names = set()
    for path in _owned_lists():
        try:
            for ln in open(path, encoding="utf-8", errors="replace"):
                n = ln.split("#", 1)[0].strip()
                if n:
                    names.add(n)
        except OSError:
            pass
    try:
        for fn in os.listdir(OWNED_DIR):
            if not fn.startswith(".") and _safe_token(fn) == fn:
                names.add(fn)
    except OSError:
        pass
    return names


def is_watcher_owned(name, owned=None):
    """True when this job (or a fix-round / rev- child of one) is gated by a watcher."""
    n = name or ""
    # Strip a review prefix so rev-alf51-sim-ed matches the slice list.
    raw = re.sub(r"^(revc\d+-|rev-|gate-|cg-)", "", n)
    owned = load_watcher_owned() if owned is None else owned
    if n in owned or raw in owned:
        return True
    for o in owned:
        if n.startswith(o + "-") or raw.startswith(o + "-"):
            return True
    return False


def mark_watcher_owned(name, source="watcher", now=None):
    """Write a marker so a later finish event is AUTO/never_wake. Never raises."""
    tok = _safe_token(name)
    if not tok:
        return False
    try:
        os.makedirs(OWNED_DIR, exist_ok=True)
        when = now.strftime("%Y-%m-%d %H:%M:%S") if now else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec = {"name": name, "source": source, "ts": when}
        with open(os.path.join(OWNED_DIR, tok), "w") as f:
            json.dump(rec, f)
            f.write("\n")
        return True
    except Exception:
        return False


def is_auto_job(name, chained=False, cfg=None):
    cfg = cfg or {}
    if chained: return True
    if _matches(name, cfg.get("never_wake")): return True
    if is_watcher_owned(name): return True
    n = name or ""
    return bool(re.search(r"(^|[-_.])auto([-_.]|$)|^ft-|revauto", n))


def _read(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        return None


def decide(job, tool, status="", notify_file=None, chained=False, guard=False, overage=False,
           reviews_dir=None, cfg=None, now=None, triage_mod=None):
    """Return {"wake", "level", "reason", "line", "job", "tool", "status"}. Never raises (fail-open)."""
    cfg = load_config() if cfg is None else cfg
    now = now or datetime.now()
    base = {"job": job, "tool": tool, "status": status or "", "wake": True, "level": "PROBLEM",
            "reason": "", "next": "review"}
    def out(wake, level, reason, nxt):
        base.update(wake=wake, level=level, reason=reason, next=nxt)
        base["line"] = f"{'WAKE' if wake else 'AUTO'} {level} {job} {status or '-'} - {reason} -> {nxt}"
        return base
    try:
        if os.environ.get("WAKEGATE_DISABLE") == "1":
            return out(True, "PROBLEM", "wakegate disabled", "review")
        if _matches(job, cfg.get("always_wake")):
            return out(True, "ACT", "always_wake pattern", "review")
        if guard: return out(True, "PROBLEM", "usage guard stop", "review")
        if overage: return out(True, "PROBLEM", "overage", "review")
        ft = triage_mod or load_triage()
        notify_text = _read(notify_file) if notify_file else None
        line = f"{now:%Y-%m-%d %H:%M:%S} {tool} {job} {notify_file or '-'}" + (f" status={status}" if status else "")
        review_text = None
        if reviews_dir is None: reviews_dir = f"{JOBS}/reviews"
        parsed = ft.parse_line(line)
        if parsed:
            try: review_text, _err = ft._read_review(reviews_dir, parsed["name"])
            except Exception: review_text = None
        res = ft.triage(line, notify_text, review_text, [])
        level, why, nxt = res.get("level", "PROBLEM"), res.get("why") or "-", res.get("next") or "review"
        try:
            why = ft._public_field(why, "redacted"); nxt = ft._public_field(nxt, "review")
        except Exception:
            pass
        st = status or res.get("status") or ""
        base["status"] = st
        if level == "PROBLEM": return out(True, level, why, nxt)
        if level == "OK": return out(False, level, why, nxt)
        # ACT
        if nxt in PROBLEM_NEXT_MODEL or nxt not in AUTO_NEXT:
            return out(True, level, why, nxt)
        if is_auto_job(job, chained, cfg) or ft.is_gate_job(job, None):
            return out(False, level, why, nxt)
        return out(True, level, why, nxt)
    except Exception as e:  # fail-open
        return out(True, "PROBLEM", f"classifier error {type(e).__name__}", "review")


def _now_s(now=None):
    return (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def log_suppressed(d, triage_dir=None, now=None):
    """Append one suppressed event to suppressed.jsonl (digest input) and suppressed.log (human). Never raises."""
    try:
        td = triage_dir or TRIAGE_DIR
        os.makedirs(td, exist_ok=True)
        rec = {"ts": _now_s(now), "job": d.get("job"), "tool": d.get("tool"), "status": d.get("status"),
               "level": d.get("level"), "reason": d.get("reason"), "next": d.get("next")}
        with open(os.path.join(td, SUPPRESSED), "a") as f: f.write(json.dumps(rec) + "\n")
        with open(os.path.join(td, SUPPRESSED_LOG), "a") as f:
            f.write(f"{rec['ts']} PT SUPPRESSED {rec['level']} {rec['job']} {rec['status'] or '-'} - {rec['reason']} -> {rec['next']}\n")
        return True
    except Exception:
        return False


# ---- digest -------------------------------------------------------------------------------------------------

def read_new_suppressed(triage_dir=None):
    td = triage_dir or TRIAGE_DIR
    p = os.path.join(td, SUPPRESSED)
    try: cur = int(open(os.path.join(td, DIGEST_CURSOR)).read().strip() or 0)
    except Exception: cur = 0
    try: size = os.path.getsize(p)
    except OSError: return [], 0, 0
    if cur > size: cur = 0
    with open(p, "rb") as f:
        f.seek(cur); raw = f.read()
    # only complete lines
    end = raw.rfind(b"\n") + 1
    recs = []
    for ln in raw[:end].decode("utf-8", "replace").splitlines():
        try: recs.append(json.loads(ln))
        except Exception: continue
    return recs, cur, cur + end


def build_digest(recs, now=None):
    """Return (markdown, wake, wake_lines). wake=true only when the window holds an event that needs a look (non-OK)."""
    now = now or datetime.now()
    counts = {"OK": 0, "ACT": 0, "PROBLEM": 0}
    for r in recs: counts[r.get("level", "OK")] = counts.get(r.get("level", "OK"), 0) + 1
    needs = [r for r in recs if r.get("level") in ("ACT", "PROBLEM")]
    wake_lines = [f"WAKE {r['level']} {r['job']} {r.get('status') or '-'} - {r.get('reason')} -> {r.get('next')}" for r in needs]
    md = [f"# Builder digest {now:%Y-%m-%d %H:%M} PT", "",
          f"events: {len(recs)}  OK {counts.get('OK',0)}  ACT {counts.get('ACT',0)}  PROBLEM {counts.get('PROBLEM',0)}",
          f"wake: {'true' if needs else 'false'}", ""]
    md += wake_lines or ["(nothing needs a look)"]
    ok = [r for r in recs if r.get("level") == "OK"]
    if ok:
        md += ["", "OK (log only):"] + [f"- {r['job']} {r.get('status') or '-'}: {r.get('reason')}" for r in ok[:40]]
    return "\n".join(md) + "\n", bool(needs), wake_lines


def post_webhook(payload):
    """POST using the jobqueue credentials. Imported lazily; returns HTTP status or None. Never logs secrets."""
    import importlib.machinery, importlib.util
    path = os.environ.get("WAKEGATE_JOBQUEUE") or f"{HOME}/.local/bin/jobqueue"
    l = importlib.machinery.SourceFileLoader("jq_wg", path)
    spec = importlib.util.spec_from_loader("jq_wg", l); jq = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True; l.exec_module(jq)
    return jq.notify_webhook(job=payload["job"], status=payload["status"], summary=payload["summary"],
                             notify_file=payload["notify_file"], extra=payload.get("extra"))


def run_digest(post=False, dry_run=False, now=None, triage_dir=None, poster=None):
    td = triage_dir or TRIAGE_DIR
    now = now or datetime.now()
    recs, start, end = read_new_suppressed(td)
    md, wake, lines = build_digest(recs, now)
    result = {"events": len(recs), "wake": wake, "posted": False, "file": None}
    if dry_run:
        sys.stdout.write(md); return result
    os.makedirs(td, exist_ok=True)
    if recs:
        fp = os.path.join(td, f"DIGEST-{now:%Y%m%d-%H%M}.md")
        with open(fp, "w") as f: f.write(md)
        result["file"] = fp
    if post and wake:
        payload = {"job": f"digest-{now:%Y%m%d-%H%M}", "status": "digest",
                   "summary": f"builder digest: {len(lines)} item(s) need a look",
                   "notify_file": result["file"] or "", "extra": {"wake": True, "wake_lines": lines, "digest": True}}
        code = (poster or post_webhook)(payload)
        result["posted"] = code is not None and 200 <= int(code) < 300
        if not result["posted"]:
            return result   # keep the cursor so the next run retries
    with open(os.path.join(td, DIGEST_CURSOR), "w") as f: f.write(str(end))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide")
    d.add_argument("--job", required=True); d.add_argument("--tool", default="cc"); d.add_argument("--status", default="")
    d.add_argument("--notify-file"); d.add_argument("--chained", action="store_true")
    d.add_argument("--guard", action="store_true"); d.add_argument("--overage", action="store_true")
    d.add_argument("--json", action="store_true")
    g = sub.add_parser("digest"); g.add_argument("--post", action="store_true"); g.add_argument("--dry-run", action="store_true")
    m = sub.add_parser("mark"); m.add_argument("--job", required=True); m.add_argument("--source", default="watcher")
    a = ap.parse_args(argv)
    if a.cmd == "mark":
        print("owned" if mark_watcher_owned(a.job, a.source) else "mark-failed")
        return 0
    if a.cmd == "decide":
        r = decide(a.job, a.tool, a.status, a.notify_file, a.chained, a.guard, a.overage)
        print(json.dumps(r) if a.json else f"wake={'true' if r['wake'] else 'false'}\n{r['line']}")
        return 0
    r = run_digest(post=a.post, dry_run=a.dry_run)
    if not a.dry_run: print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
