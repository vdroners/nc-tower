# -*- coding: utf-8 -*-
"""
Grade Pass 1 - first-pass build grading
"""

import argparse
import fnmatch
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional


def _run_git(worktree: str, args: List[str]) -> subprocess.CompletedProcess:
    """Run git command in worktree with safety checks."""
    worktree_path = Path(worktree).resolve()
    if not worktree_path.exists():
        return subprocess.CompletedProcess([], 1, "", "worktree not found")
    
    for arg in args:
        if arg.startswith("-"):
            continue
        if re.fullmatch(r'[0-9a-f]{7,40}', arg):
            continue
        if re.fullmatch(r'[A-Za-z0-9._/-]+', arg):
            continue
        return subprocess.CompletedProcess([], 1, "", f"invalid ref: {arg}")
    
    cmd = ["git", "-C", str(worktree_path)] + args
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout")
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def commits_not_on_main(worktree: str, branch: str, main: str = "main") -> List[str]:
    """Get short hashes of commits on branch but not on main, newest first."""
    if branch.startswith("-") or main.startswith("-"):
        return []
    if not branch or not main:
        return []
    result = _run_git(worktree, ["rev-list", "--abbrev-commit", "--end-of-options", f"{main}..{branch}"])
    if result.returncode != 0:
        return []
    lines = result.stdout.strip().splitlines()
    return [line.strip() for line in lines if line.strip()]


def uncommitted(worktree: str) -> List[str]:
    """Get paths of uncommitted files from git status --porcelain."""
    result = _run_git(worktree, ["status", "--porcelain"])
    if result.returncode != 0:
        return []
    paths = []
    for line in result.stdout.strip().splitlines():
        if not line:
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            path = parts[1].strip()
            if path:
                paths.append(path)
    return paths[:200]


def changed_files(worktree: str, base: str, branch: str) -> List[str]:
    """Get list of files changed between base and branch."""
    if base.startswith("-") or branch.startswith("-"):
        return []
    result = _run_git(worktree, ["diff", "--name-only", "--end-of-options", f"{base}...{branch}"])
    if result.returncode != 0:
        return []
    lines = result.stdout.strip().splitlines()
    return [line.strip() for line in lines if line.strip()]


def scope_check(files: List[str], allowed: List[str]) -> Dict[str, Any]:
    """Check if all files match at least one allowed pattern (exact or fnmatch glob)."""
    outside = []
    for f in files:
        matched = False
        for pattern in allowed:
            if fnmatch.fnmatch(f, pattern) or f == pattern:
                matched = True
                break
        if not matched:
            outside.append(f)
    return {"ok": len(outside) == 0, "outside": outside}


def done_rows(progress_text: str) -> List[Dict[str, Any]]:
    """Extract done rows from progress text: - [x] ... lines and markdown table rows with Status=done."""
    rows = []
    
    parts = progress_text.split("## Found", 1)
    relevant_text = parts[0]
    
    # Pattern 1: - [x] ... lines
    checkbox_pattern = re.compile(r'^-\s*\[x\]\s*(.*)$', re.MULTILINE)
    for match in checkbox_pattern.finditer(relevant_text):
        full_row = match.group(0)
        label = match.group(1).strip()[:140]
        # Match only tokens that are exactly fullmatched by [0-9a-f]{7,40} when split by non-alphanumeric or punctuation
        # Specifically, check words/tokens bounded by whitespace or non-alphanumeric separators
        # Let's split by non-alphanumeric / whitespace or use regex finding strictly delimited 7-40 hex chars
        tokens = re.findall(r'(?i)(?:^|[^0-9a-fA-F])([0-9a-f]{7,40})(?:$|[^0-9a-fA-F])', full_row)
        # Note: re.findall with capturing group returns the group. If there are overlapping boundaries or adjacent non-hex chars,
        # let's be precise: iterate over all whitespace/separator delimited tokens:
        raw_tokens = re.split(r'[\s,;|()[\]{}]+', full_row)
        hashes = [t for t in raw_tokens if re.fullmatch(r'[0-9a-f]{7,40}', t, re.IGNORECASE)]
        rows.append({"label": label, "hashes": hashes})
    
    # Pattern 2: Markdown table rows with Status cell = done
    table_lines = [line.strip() for line in relevant_text.splitlines() if line.strip().startswith('|') and line.strip().endswith('|')]
    if table_lines:
        header_cells = None
        status_col_idx = None
        for line in table_lines:
            cells = [c.strip() for c in line.split('|')[1:-1]]
            if all(re.fullmatch(r':?-+:?', c) for c in cells if c):
                continue
            lower_cells = [c.lower() for c in cells]
            if "status" in lower_cells:
                header_cells = cells
                status_col_idx = lower_cells.index("status")
                continue
            
            if header_cells is not None and status_col_idx is not None:
                if len(cells) > status_col_idx:
                    status_val = cells[status_col_idx].lower()
                    if status_val == "done":
                        label_cells = [c for c in cells if c and c.lower() != "done"]
                        label = (label_cells[0] if label_cells else "|".join(cells))[:140]
                        raw_tokens = re.split(r'[\s,;|()[\]{}]+', line)
                        hashes = [t for t in raw_tokens if re.fullmatch(r'[0-9a-f]{7,40}', t, re.IGNORECASE)]
                        rows.append({"label": label, "hashes": hashes})
            else:
                pass

    return rows


def check_done_rows(worktree: str, rows: List[Dict[str, Any]], ref: str) -> Dict[str, Any]:
    """Verify each row's hashes are ancestors of ref."""
    verified = 0
    unverified_labels = []
    
    if ref.startswith("-"):
        return {"verified": 0, "unverified": [row.get("label", "unknown") for row in rows]}
    
    for row in rows:
        hashes = row.get("hashes", [])
        label = row.get("label", "unknown")
        
        if not hashes:
            unverified_labels.append(label)
            continue
        
        all_verified = True
        for h in hashes:
            if h.startswith("-"):
                all_verified = False
                break
            result = _run_git(worktree, ["merge-base", "--is-ancestor", "--end-of-options", h, ref])
            if result.returncode != 0:
                all_verified = False
                break
        
        if all_verified:
            verified += 1
        else:
            unverified_labels.append(label)
    
    return {"verified": verified, "unverified": unverified_labels}


def grade(worktree: str, branch: str, progress_path: str, allowed: List[str], base: str = "main") -> Dict[str, Any]:
    """Run all checks and return grade result."""
    progress_text = ""
    has_progress_file = True
    try:
        progress_p = Path(progress_path)
        if not progress_p.exists():
            has_progress_file = False
        else:
            with open(progress_p, "rb") as f:
                content_bytes = f.read(262144)
                progress_text = content_bytes.decode("utf-8", errors="ignore")
    except Exception:
        has_progress_file = False
    
    commits = commits_not_on_main(worktree, branch, base)
    uncommitted_files = uncommitted(worktree)
    changed = changed_files(worktree, base, branch)
    scope = scope_check(changed, allowed)
    rows = done_rows(progress_text)
    checked_branch = check_done_rows(worktree, rows, branch)
    checked_base = check_done_rows(worktree, rows, base)
    
    reasons = []
    if not has_progress_file:
        reasons.append("no progress file")
    if not commits:
        reasons.append("no commits")
    if uncommitted_files:
        reasons.append("uncommitted files")
    if not scope["ok"]:
        reasons.append("outside scope")
    if checked_branch["unverified"]:
        reasons.append("claimed, unverified")
    
    suggest = "fail" if (not has_progress_file or reasons) else "pass"
    
    return {
        "commits_not_on_main": commits,
        "uncommitted": uncommitted_files,
        "changed_files": changed,
        "scope": scope,
        "done_rows": rows,
        "checked_branch": checked_branch,
        "checked_base": checked_base,
        "suggest": suggest,
        "reasons": reasons,
    }


def render_md(item: str, result: Dict[str, Any]) -> str:
    """Render grade result as markdown."""
    lines = []
    lines.append(f"# {item} pass1 (grade-pass1, no model)")
    lines.append(f"SUGGEST: {result['suggest']}")
    lines.append("")
    lines.append("> This is a suggestion. The grade is confirmed with `workstage <item> grade`.")
    lines.append("")
    
    lines.append("## Commits not on main")
    commits = result["commits_not_on_main"]
    if commits:
        for c in commits:
            lines.append(f"- {c}")
    else:
        lines.append("(none)")
    lines.append("")
    
    lines.append("## Uncommitted files")
    uncommitted_files = result["uncommitted"]
    if uncommitted_files:
        for f in uncommitted_files:
            lines.append(f"- {f}")
    else:
        lines.append("(none)")
    lines.append("")
    
    lines.append("## Scope check")
    scope = result["scope"]
    if scope["ok"]:
        lines.append("OK - all changed files within allowed patterns")
    else:
        lines.append("FAIL - files outside allowed patterns:")
        for f in scope["outside"]:
            lines.append(f"- {f}")
    lines.append("")
    
    lines.append("## Checklist verification (branch)")
    checked_branch = result["checked_branch"]
    lines.append(f"Verified: {checked_branch['verified']}")
    if checked_branch["unverified"]:
        lines.append("Unverified:")
        for label in checked_branch["unverified"]:
            lines.append(f"- {label}")
    else:
        lines.append("All verified")
    lines.append("")
    
    lines.append("## Checklist verification (base)")
    checked_base = result["checked_base"]
    lines.append(f"Verified: {checked_base['verified']}")
    if checked_base["unverified"]:
        lines.append("Unverified:")
        for label in checked_base["unverified"]:
            lines.append(f"- {label}")
    else:
        lines.append("All verified")
    lines.append("")
    
    if result["reasons"]:
        lines.append("## Reasons for fail")
        for r in result["reasons"]:
            lines.append(f"- {r}")
        lines.append("")
    
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Grade Pass 1 - first-pass build grading")
    parser.add_argument("--item", required=True, help="Work item name")
    parser.add_argument("--worktree", required=True, help="Path to git worktree")
    parser.add_argument("--branch", required=True, help="Branch name to grade")
    parser.add_argument("--progress", required=True, help="Path to progress file")
    parser.add_argument("--allow", action="append", default=[], help="Allowed path pattern (can repeat)")
    parser.add_argument("--base", default="main", help="Base branch (default: main)")
    parser.add_argument("--out", help="Output file (default: stdout)")
    
    args = parser.parse_args()
    
    if not args.allow:
        print("error: at least one --allow pattern required", file=sys.stderr)
        sys.exit(2)
    
    result = grade(args.worktree, args.branch, args.progress, args.allow, args.base)
    md = render_md(args.item, result)
    
    if args.out:
        try:
            with open(args.out, "w") as f:
                f.write(md)
        except Exception as e:
            print(f"error writing output: {e}", file=sys.stderr)
            sys.exit(2)
    else:
        print(md)
    
    sys.exit(0)


if __name__ == "__main__":
    main()
