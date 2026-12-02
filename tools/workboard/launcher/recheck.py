#!/usr/bin/env python3
"""recheck : narrow re-verification after a SMALL fix round, instead of a full new paid review (no model use).

  recheck.py --job J --worktree W --gate-base SHA --findings FILE [--max-lines 60] [--max-files 3] [--slack 10]
             [--test-cmd CMD] [--tags a,b] [--out-dir DIR]

findings.json: [{"id": "F1", "severity": "major", "file": "apps/x/y.js", "lines": [120, 140],
                 "checks": [{"grep": "regex", "file": "optional other file", "expect": "absent" | "present"}]}]
`gate-base` is the commit the gate reviewed; the fix round is gate-base..HEAD.

Decision (exit code):
  2  FULL REVIEW   safety / gateway / seat / auth / permission slice (by job name, tags or touched paths), OR the
                   fix is not small (> max-lines changed lines or > max-files files), OR it touches a file/hunk the
                   gate did not flag (beyond --slack lines), OR a finding has no machine check.
  0  NARROW PASS   small, confined fix; the test command passed and every finding's grep checks hold.
  1  FIX ROUND     small, confined fix, but the tests or a finding check failed (details in RECHECK-<job>.md).
Writes <out-dir>/RECHECK-<job>.json and .md (default ~/claude-jobs/triage).
"""
import argparse, json, os, re, subprocess, sys
from datetime import datetime

HOME = os.path.expanduser("~")
OUT_DIR = os.environ.get("RECHECK_OUT_DIR") or f"{HOME}/claude-jobs/triage"
SAFETY_RE = re.compile(r"(?i)safety|gateway|seat|auth|permission|arm(ed)?\b|failsafe|geofence|\bsg[-_]?\d")


def git(wt, *args):
    return subprocess.run(["git", "-C", wt] + list(args), capture_output=True, text=True).stdout


def diff_hunks(wt, base):
    """{file: [(start, end)]} new-side changed line ranges, and total changed lines."""
    d = git(wt, "diff", "-U0", f"{base}..HEAD")
    hunks, cur, total = {}, None, 0
    for ln in d.splitlines():
        if ln.startswith("+++ "):
            cur = ln[6:] if ln.startswith("+++ b/") else None
            if cur: hunks.setdefault(cur, [])
        elif ln.startswith("--- a/") and cur is None: pass
        elif ln.startswith("@@") and cur:
            m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", ln)
            if m:
                old_s, old_n = int(m.group(1)), int(m.group(2) or 1)
                s, n = int(m.group(3)), int(m.group(4) if m.group(4) is not None else 1)
                # deletions have n == 0: anchor at the old position
                hunks[cur].append((s, s + max(n, 1) - 1) if n else (old_s, old_s))
        elif (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---")):
            total += 1
    # deleted files
    for ln in git(wt, "diff", "--name-only", "--diff-filter=D", f"{base}..HEAD").splitlines():
        hunks.setdefault(ln, [(1, 10**9)])
    return hunks, total


def is_safety(job, tags, paths):
    if SAFETY_RE.search(job or ""): return True
    if any(SAFETY_RE.search(t) for t in tags): return True
    return any(SAFETY_RE.search(p) for p in paths)


def overlaps(hunk, rng, slack):
    return hunk[0] <= rng[1] + slack and hunk[1] >= rng[0] - slack


def decide_scope(job, tags, hunks, total, findings, max_lines, max_files, slack):
    """Return (eligible, reasons)."""
    reasons = []
    if is_safety(job, tags, list(hunks)): reasons.append("safety/gateway/seat/auth slice: always full review")
    if not hunks: reasons.append("empty fix diff")
    if total > max_lines: reasons.append(f"fix is {total} changed lines (> {max_lines})")
    if len(hunks) > max_files: reasons.append(f"fix touches {len(hunks)} files (> {max_files})")
    flagged = {}
    for f in findings:
        flagged.setdefault(f.get("file"), []).append(tuple(f.get("lines") or [1, 10**9]))
    for path, hs in hunks.items():
        if path not in flagged: reasons.append(f"touches {path}, which no finding flagged"); continue
        for h in hs:
            if not any(overlaps(h, r, slack) for r in flagged[path]):
                reasons.append(f"hunk {path}:{h[0]}-{h[1]} is outside the flagged lines")
    for f in findings:
        if not f.get("checks"): reasons.append(f"finding {f.get('id')} has no machine check")
    return not reasons, reasons


def verify(wt, findings, test_cmd):
    out, ok = [], True
    if test_cmd:
        p = subprocess.run(["bash", "-c", test_cmd], capture_output=True, text=True, cwd=wt, timeout=2700)
        t_ok = p.returncode == 0
        out.append({"check": "tests", "ok": t_ok, "detail": "" if t_ok else "\n".join(((p.stdout or "") + (p.stderr or "")).splitlines()[-20:])})
        ok &= t_ok
    for f in findings:
        for c in f.get("checks", []):
            path = os.path.join(wt, c.get("file") or f.get("file") or "")
            try: text = open(path, errors="replace").read()
            except OSError: text = None
            hit = bool(text is not None and re.search(c["grep"], text, re.M))
            want_absent = c.get("expect", "absent") == "absent"
            good = (text is not None) and (not hit if want_absent else hit)
            if text is None and want_absent: good = True  # file removed: pattern is gone
            out.append({"check": f"{f.get('id')} grep {c['grep']!r} {'absent' if want_absent else 'present'}", "ok": good,
                        "detail": "" if good else f"{c.get('file') or f.get('file')}: pattern {'still present' if want_absent else 'missing'}"})
            ok &= good
    return ok, out


def run(job, wt, gate_base, findings, max_lines=60, max_files=3, slack=10, test_cmd=None, tags=(), out_dir=None, now=None):
    out_dir = out_dir or OUT_DIR
    hunks, total = diff_hunks(wt, gate_base)
    eligible, reasons = decide_scope(job, list(tags), hunks, total, findings, max_lines, max_files, slack)
    res = {"job": job, "gate_base": gate_base, "changed_lines": total, "files": sorted(hunks), "checks": []}
    if not eligible:
        res.update(decision="FULL REVIEW", code=2, reasons=reasons)
    else:
        ok, checks = verify(wt, findings, test_cmd)
        res.update(checks=checks, decision="NARROW PASS" if ok else "FIX ROUND", code=0 if ok else 1, reasons=[])
    res["at"] = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S PT")
    os.makedirs(out_dir, exist_ok=True)
    tok = re.sub(r"[^A-Za-z0-9._-]", "_", job)
    json.dump(res, open(os.path.join(out_dir, f"RECHECK-{tok}.json"), "w"), indent=1)
    md = [f"# RECHECK {res['decision']} {job} ({res['at']})", f"fix diff: {total} changed lines in {len(hunks)} file(s)"]
    md += [f"- why: {r}" for r in res["reasons"]]
    md += [f"- {'ok' if c['ok'] else 'FAIL'}: {c['check']}" + (f"\n  {c['detail']}" if c["detail"] else "") for c in res["checks"]]
    open(os.path.join(out_dir, f"RECHECK-{tok}.md"), "w").write("\n".join(md) + "\n")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", required=True); ap.add_argument("--worktree", required=True); ap.add_argument("--gate-base", required=True)
    ap.add_argument("--findings", required=True); ap.add_argument("--max-lines", type=int, default=60); ap.add_argument("--max-files", type=int, default=3)
    ap.add_argument("--slack", type=int, default=10); ap.add_argument("--test-cmd"); ap.add_argument("--tags", default=""); ap.add_argument("--out-dir")
    a = ap.parse_args(argv)
    findings = json.load(open(a.findings))
    test_cmd = a.test_cmd if a.test_cmd is not None else f"fasttest {a.worktree}"
    r = run(a.job, a.worktree, a.gate_base, findings, a.max_lines, a.max_files, a.slack, test_cmd, [t for t in a.tags.split(",") if t], a.out_dir)
    print(f"recheck {r['decision']} {a.job}: {r['changed_lines']} lines, {len(r['files'])} file(s)" + (f"; {r['reasons'][0]}" if r["reasons"] else ""))
    return r["code"]


if __name__ == "__main__":
    sys.exit(main())
