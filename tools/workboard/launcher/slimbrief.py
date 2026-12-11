#!/usr/bin/env python3
"""slimbrief : render a per-slice builder brief with ONLY the relevant plan section and the known traps that
match the slice's touched paths / tags, instead of the full docs (no model use).

  slimbrief.py --job J --worktree W --branch B [--base main] [--builder LABEL] [--model M] [--turns N]
               --section FILE|-  [--paths a,b] [--tags seat,gateway] [--traps KNOWN-TRAPS.md] [--rulings FILE]
               [--always-sections H,I,J] [--out FILE | --stdout]

Always kept (mandatory lines): own worktree + branch, `Push allowed: NO`, the Co-authored-by trailer rule,
no deploy / restart / sudo / push, stage by explicit path, never commit secrets, no npm install in a worktree.
Traps (numbered bullets `N. **Title.** ... [ref]` under `## X.` headings of KNOWN-TRAPS.md) are inlined when:
  their section letter is in --always-sections (default H,I,J: rulings, wave rules, box hygiene), or
  the bullet text names a touched file (basename), a touched dir, or a --tags word.
The builder is told which trap numbers were NOT inlined and where the full file is, so nothing is hidden.
"""
import argparse, os, re, sys
from datetime import datetime

HOME = os.path.expanduser("~")
DEFAULT_TRAPS = f"{HOME}/claude-jobs/plans/KNOWN-TRAPS.md"

MANDATORY = """Push allowed: NO
Work only in the worktree and on the branch above. The launcher created it; if it is missing, stop and say so. Never use the live checkout `/media/4TB/nc-gcs`.
Every commit message ends with a trailer line: `Co-authored-by: {builder} (model: {model})`.
Never push, deploy, restart, use sudo, drive a browser, or read `.claude/settings*.json`. Never spawn a review or another builder CLI.
Stage files by explicit path (`git add <file>`); never `git add -A`, `git add .` or `commit -a`. Never commit keys, tokens, `.env`, webhook files, `events.jsonl`, `sim.env*`.
Never run `npm install`/`npm ci`/`npm update` or write into `node_modules` (it is shared with the live checkout). No force-push, no `git reset --hard`, `git stash` or `git clean`.
Do not touch `gcs_sitl`, `gf_*` containers, live Deck data, live sessions, seats, profiles or the Nextcloud DB. Never print secrets."""

COST = """Cost rules: batch reads; read each region once (~200 lines); cap output with `| head -n 40`; use grep, not rg; never search node_modules, vendor, dist, js/.
Use `fasttest {worktree}` while working and `fasttest --full {worktree}` once before you report. Commit when green. At {wrapup} turns commit what is green, mark the rest partial, write the progress file, stop."""

PATH_RE = re.compile(r"[\w@./-]+\.(?:php|vue|js|mjs|ts|py|sh|md|json|lua|yml|yaml|css|scss)\b")


def parse_traps(text):
    """[(section_letter, number, text)] from numbered bullets under '## X.' headings."""
    out, sec = [], ""
    cur = None
    for line in text.splitlines():
        m = re.match(r"^##\s+([A-Z])\.", line)
        if m: sec = m.group(1); cur = None; continue
        m = re.match(r"^(\d+)\.\s+(.*)", line)
        if m:
            cur = [sec, int(m.group(1)), m.group(2)]; out.append(cur); continue
        if cur is not None and line.startswith("   ") and line.strip(): cur[2] += " " + line.strip()
        elif not line.strip(): cur = None
    return [(s, n, t) for s, n, t in out]


def match_traps(traps, paths, tags, always=("H", "I", "J")):
    keys = set()
    for p in paths:
        b = os.path.basename(p)
        if b: keys.add(b.lower())
        d = os.path.basename(os.path.dirname(p))
        if d and d not in (".", "src", "lib"): keys.add(d.lower())
    tg = {t.lower() for t in tags if t}
    picked, skipped = [], []
    for s, n, t in traps:
        low = t.lower()
        hit = s in always or any(k in low for k in keys) or any(re.search(r"\b" + re.escape(x) + r"\b", low) for x in tg)
        (picked if hit else skipped).append((s, n, t))
    return picked, skipped


def render(job, worktree, branch, base, builder, model, turns, section, paths, tags, traps_text, rulings="", always=("H", "I", "J"), progress=None):
    paths = list(paths) + [m.group(0) for m in PATH_RE.finditer(section)]
    picked, skipped = match_traps(parse_traps(traps_text or ""), paths, tags, always)
    wrap = int(turns * 0.85)
    progress = progress or f"{worktree}/docs/plans/{job}.progress.md"
    o = [f"<!-- {job} slim brief, rendered by slimbrief {datetime.now():%Y-%m-%d %H:%M} PT. Do not commit this file. -->",
         f"# Builder brief `{job}`",
         f"**Builder** {builder} · **Worktree** `{worktree}` · **Branch** `{branch}` from `{base}` · **Turn cap** {turns} · **Wrap-up at** {wrap}",
         f"**Progress file** `{progress}` (commit it with your work)", "",
         MANDATORY.format(builder=builder, model=model), "",
         COST.format(worktree=worktree, wrapup=wrap), ""]
    if rulings.strip(): o += ["## Rulings (do not re-decide)", rulings.strip(), ""]
    o += ["## Your slice", section.strip(), ""]
    o += ["## Known traps that apply to this slice (mandatory)"]
    if picked:
        o += [f"{n}. {t}" for _s, n, t in picked]
    else:
        o += ["(none matched this slice's paths/tags)"]
    if skipped:
        o += ["", f"Traps not inlined (no path/tag match): {', '.join(str(n) for _s, n, _t in skipped)}. Full list: `{DEFAULT_TRAPS}` (read a trap only if your change touches its area).",
              "In the progress file add a `Known traps` line: the trap numbers that apply and how your change avoids each."]
    return "\n".join(o).rstrip() + "\n", {"picked": [n for _s, n, _t in picked], "skipped": [n for _s, n, _t in skipped]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", required=True); ap.add_argument("--worktree", required=True); ap.add_argument("--branch", required=True)
    ap.add_argument("--base", default="main"); ap.add_argument("--builder", default="builder"); ap.add_argument("--model", default="unknown")
    ap.add_argument("--turns", type=int, default=150); ap.add_argument("--section", required=True)
    ap.add_argument("--paths", default=""); ap.add_argument("--tags", default="")
    ap.add_argument("--traps", default=DEFAULT_TRAPS); ap.add_argument("--rulings")
    ap.add_argument("--always-sections", default="H,I,J"); ap.add_argument("--progress")
    ap.add_argument("--out"); ap.add_argument("--stdout", action="store_true")
    a = ap.parse_args(argv)
    section = sys.stdin.read() if a.section == "-" else open(a.section).read()
    traps = open(a.traps).read() if os.path.isfile(a.traps) else ""
    rul = open(a.rulings).read() if a.rulings else ""
    txt, info = render(a.job, a.worktree, a.branch, a.base, a.builder, a.model, a.turns, section,
                       [p for p in a.paths.split(",") if p], [t for t in a.tags.split(",") if t], traps, rul,
                       tuple(x for x in a.always_sections.split(",") if x), a.progress)
    if a.stdout or not a.out: sys.stdout.write(txt)
    else:
        open(a.out, "w").write(txt)
        print(f"wrote {a.out} ({len(txt)} bytes; traps inlined {len(info['picked'])}, skipped {len(info['skipped'])})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
