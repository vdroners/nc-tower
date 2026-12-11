#!/usr/bin/env python3
"""pregate : cheap checks that run BEFORE any paid gate review (no model use).

  pregate.py --job J --worktree W [--base main] [--config FILE] [--out-dir DIR] [--fail-fast] [--only a,b]

Steps (in order): gitleaks (base..HEAD), bundle guard (check-bundle-no-vite.mjs on the built js dir), eslint on the
changed frontend files, unit tests (fasttest). Each step is pass / fail / skip (skip = nothing to check, e.g. no
changed frontend files or no built bundle; a skip is reported, never counted as a pass of that check).
Exit 0 = every non-skipped step passed -> launch the gate. Exit 1 = a step failed -> SKIP the gate and go straight
to the fix round (PREGATE-<job>.md is the fix-round input: failing step, command, last lines of output).
Writes <out-dir>/PREGATE-<job>.json and .md (default ~/claude-jobs/triage). Output is secret-scrubbed and capped.
Override commands with --config {"steps": {"lint": {"cmd": "...", "skip_if_no": "frontend"}}} ; placeholders:
{wt} {base} {app} {changed_frontend} {jsdir} {gitleaks}.
"""
import argparse, json, os, re, shlex, subprocess, sys
from datetime import datetime

HOME = os.path.expanduser("~")
OUT_DIR = os.environ.get("PREGATE_OUT_DIR") or f"{HOME}/claude-jobs/triage"
GITLEAKS = os.environ.get("CLAWJOB_GITLEAKS") or f"{HOME}/claw/tools/bin/gitleaks"
ORDER = ["gitleaks", "bundle", "lint", "tests"]
DEFAULT_STEPS = {
    "gitleaks": {"cmd": "cd {wt} && {gitleaks} git --log-opts={base}..HEAD --redact --no-banner --exit-code 1 .", "timeout": 300},
    "bundle": {"cmd": "cd {app} && node scripts/check-bundle-no-vite.mjs {jsdir}", "skip_if": "no_bundle", "timeout": 120},
    "lint": {"cmd": "cd {app} && npx eslint --no-warn-ignored {changed_frontend}", "skip_if": "no_frontend", "timeout": 600},
    "tests": {"cmd": "fasttest {wt}", "timeout": 2700},
}
SECRET = re.compile(r"(?i)\b(key|token|secret|password|authorization)\b\s*[=:]\s*\S+|[A-Za-z0-9_\-]{40,}")


def scrub(t): return SECRET.sub("<redacted>", t)


def changed_files(wt, base):
    r = subprocess.run(["git", "-C", wt, "diff", "--name-only", "--diff-filter=ACMR", f"{base}...HEAD"], capture_output=True, text=True)
    return [l for l in r.stdout.splitlines() if l.strip()]


def run(job, wt, base="main", config=None, out_dir=None, fail_fast=False, only=None, now=None, files=None):
    out_dir = out_dir or OUT_DIR
    steps = {k: dict(v) for k, v in DEFAULT_STEPS.items()}
    for k, v in ((config or {}).get("steps") or {}).items(): steps.setdefault(k, {}).update(v)
    files = changed_files(wt, base) if files is None else files
    app = os.path.join(wt, "apps/nc_gcs")
    fe = [f[len("apps/nc_gcs/"):] for f in files if f.startswith("apps/nc_gcs/src/") and re.search(r"\.(js|mjs|vue|ts)$", f)]
    jsdir = os.path.join(app, "js")
    ctx = {"wt": shlex.quote(wt), "base": shlex.quote(base), "app": shlex.quote(app), "jsdir": shlex.quote(jsdir),
           "changed_frontend": " ".join(shlex.quote(f) for f in fe), "gitleaks": shlex.quote(GITLEAKS)}
    results, failed = [], []
    order = [s for s in ORDER if s in steps] + [s for s in steps if s not in ORDER]
    for name in order:
        if only and name not in only: continue
        st = steps[name]
        skip_if = st.get("skip_if")
        reason = None
        if skip_if == "no_frontend" and not fe: reason = "no changed frontend files"
        if skip_if == "no_bundle" and not os.path.isdir(jsdir): reason = "no built bundle (js/ missing)"
        if reason is None and not st.get("cmd"): reason = "no command"
        if reason is None and (fail_fast and failed): reason = "skipped after earlier failure (fail-fast)"
        if reason:
            results.append({"name": name, "status": "skip", "why": reason}); continue
        cmd = st["cmd"].format(**ctx)
        try:
            p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=st.get("timeout", 600))
            rc, text = p.returncode, (p.stdout or "") + (p.stderr or "")
        except subprocess.TimeoutExpired:
            rc, text = 124, f"timeout after {st.get('timeout', 600)}s"
        tail = "\n".join(scrub(text).splitlines()[-25:])
        ok = rc == 0
        results.append({"name": name, "status": "pass" if ok else "fail", "rc": rc, "tail": "" if ok else tail})
        if not ok: failed.append(name)
    now = now or datetime.now()
    verdict = "fail" if failed else "pass"
    res = {"job": job, "verdict": verdict, "action": "fix round (gate skipped)" if failed else "launch gate",
           "failed": failed, "results": results, "at": now.strftime("%Y-%m-%d %H:%M:%S PT")}
    os.makedirs(out_dir, exist_ok=True)
    tok = re.sub(r"[^A-Za-z0-9._-]", "_", job)
    with open(os.path.join(out_dir, f"PREGATE-{tok}.json"), "w") as f: json.dump(res, f, indent=1); f.write("\n")
    md = [f"# PREGATE {verdict.upper()} {job} ({res['at']})", f"action: {res['action']}", ""]
    for r in results:
        md.append(f"- {r['name']}: {r['status']}" + (f" ({r['why']})" if r.get("why") else ""))
    for r in results:
        if r["status"] == "fail": md += ["", f"## {r['name']} failed (rc={r['rc']}); last lines:", "```", r["tail"], "```"]
    with open(os.path.join(out_dir, f"PREGATE-{tok}.md"), "w") as f: f.write("\n".join(md) + "\n")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", required=True); ap.add_argument("--worktree", required=True); ap.add_argument("--base", default="main")
    ap.add_argument("--config"); ap.add_argument("--out-dir"); ap.add_argument("--fail-fast", action="store_true"); ap.add_argument("--only")
    a = ap.parse_args(argv)
    cfg = json.load(open(a.config)) if a.config else None
    r = run(a.job, a.worktree, a.base, cfg, a.out_dir, a.fail_fast, a.only.split(",") if a.only else None)
    print(f"pregate {r['verdict']} {a.job}: " + ", ".join(f"{x['name']}={x['status']}" for x in r["results"]) + f" -> {r['action']}")
    return 0 if r["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
