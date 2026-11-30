"""
Progress file parser for Work Board collector.

Format A (checklist):
```
# some-job progress
STARTED 2026-11-16T22:50:00-08:00  CAP 280
- [x] S1 — done — f5f77b7e7 — turns≈25
- [ ] S2 — partial — none — left: tests
- [ ] S3 — pending
- [ ] S4 — blocked — needs ruling
## Found, not fixed
- a.py:3 thing
STATUS: DONE
```
(The separator is an em dash `—`; also accept ` - ` and ` -- `.)
Also accept the short OpenClaw form `- [x] B-1 sidecar/workboard.py 82a942e`
and `- [x] BF1-1 2010baf — note`.

Format B (table, grokjob r2 style):
```
Branch: `fix/w5-x` from `be5adb3a0`
Builder: Grok grok-4.7
| # | Item | Status | Commit |
|---|---|---|---|
| 4 | F4 signed guard | done | |
| 5 | F5 thing | done | 2e28ceb6a |
| 6 | F6 other | pending | |
```
"""

import re
import subprocess
from typing import Callable


HEX_COMMIT_RE = re.compile(r"[0-9a-f]{7,40}")

FULL_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


def _extract_commit(text: str) -> str | None:
    """Extract the first valid hex commit hash (7-40 lowercase hex chars) from text.
    Only accepts tokens that fully match the hex pattern (no surrounding punctuation)."""
    # Split on whitespace and check each token - token must fully match
    for token in text.split():
        if FULL_COMMIT_RE.fullmatch(token):
            return token
    return None


def _parse_state(text: str) -> str:
    """Parse state from text, returning done|partial|pending|blocked|unknown."""
    text_lower = text.lower().strip()
    if text_lower in ("done", "partial", "pending", "blocked"):
        return text_lower
    return "unknown"


def _split_row_text(row_text: str) -> tuple[str, str | None, str | None, str]:
    """
    Split a Format A row text into (id, state, commit, label).
    Returns (id, state_or_None, commit_or_None, label).
    State is ONLY taken from the second field (second token after splitting on
    whitespace and the separators —, - , --).
    Commit is the FIRST token anywhere in the row (after the box) that fullmatches
    [0-9a-f]{7,40}, once split on whitespace and the separators. Glued/punctuated
    tokens (abc1234, (abc1234) fix-abc1234) never count as a commit and are dropped
    from the label.
    """
    # Normalize separators to a single space, then split on whitespace into flat tokens
    normalized = re.sub(r"\s+—\s+|\s+--\s+|\s+-\s+", " ", row_text)
    tokens = normalized.split()

    if not tokens:
        return "", None, None, row_text[:140]

    id_token = tokens[0]

    # State comes from the second token only
    state = None
    state_idx = None
    if len(tokens) > 1 and tokens[1].lower() in ("done", "partial", "pending", "blocked"):
        state = tokens[1].lower()
        state_idx = 1

    # Commit: first hex token anywhere (after id, skipping the state token)
    commit = None
    commit_idx = None
    start = 2 if state_idx is not None else 1
    for i in range(start, len(tokens)):
        if FULL_COMMIT_RE.fullmatch(tokens[i]):
            commit = tokens[i]
            commit_idx = i
            break

    def looks_like_punctuated_commit(token: str) -> bool:
        stripped = token.strip(".,()[]{}")
        return FULL_COMMIT_RE.fullmatch(stripped) is not None

    # Label: everything except id, the state token, the commit token,
    # and punctuated commit-like tokens
    label_parts = []
    for i, t in enumerate(tokens):
        if i == 0:
            continue
        if state_idx is not None and i == state_idx:
            continue
        if commit_idx is not None and i == commit_idx:
            continue
        if looks_like_punctuated_commit(t):
            continue
        if t.lower() == "none":
            continue
        label_parts.append(t)

    label = " ".join(label_parts)
    return id_token, state, commit, label[:140]


def parse_progress(text: str) -> dict:
    """Parse a progress file text into structured data."""
    result = {
        "format": None,
        "rows": [],
        "status": None,
        "branch": None,
        "base": None,
        "builder": None,
        "started": None,
        "cap": None,
    }

    lines = text.splitlines()

    # Check for Format B first (table with Status header)
    table_rows = []
    in_table = False
    table_header_seen = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and "Status" in stripped and "Item" in stripped:
            table_header_seen = True
            in_table = True
            continue
        if in_table and re.match(r"^\|\s*-+", stripped):
            continue
        if in_table and stripped.startswith("|"):
            table_rows.append(stripped)
        elif in_table and not stripped.startswith("|"):
            in_table = False

    if table_header_seen and table_rows:
        result["format"] = "B"
        # Parse metadata (scan entire text for both formats)
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("STARTED"):
                parts = stripped.split()
                if len(parts) >= 2:
                    result["started"] = parts[1]
                if "CAP" in parts:
                    cap_idx = parts.index("CAP")
                    if cap_idx + 1 < len(parts):
                        try:
                            result["cap"] = int(parts[cap_idx + 1])
                        except ValueError:
                            pass
            elif stripped.upper().startswith("STATUS:"):
                result["status"] = stripped[len("STATUS:"):].strip()
            elif stripped.startswith("Branch:"):
                # Branch: `fix/w5-x` from `be5adb3a0` or Branch: x · Base: main y
                branch_match = re.search(r"Branch:\s*[`]?([^`\s]+)[`]?\s*(?:from|·\s*Base:\s*main)\s*[`]?([^`\s]+)?", stripped)
                if branch_match:
                    result["branch"] = branch_match.group(1)
                    result["base"] = branch_match.group(2) if branch_match.group(2) else None
            elif stripped.startswith("Builder:"):
                result["builder"] = stripped[len("Builder:"):].strip()
        # Parse table rows
        for row in table_rows:
            cells = [c.strip() for c in row.split("|")[1:-1]]  # Skip empty first/last
            if len(cells) >= 3:
                id_cell = cells[0]
                label = cells[1]
                state = _parse_state(cells[2])
                commit = _extract_commit(cells[3]) if len(cells) > 3 else None
                result["rows"].append({
                    "id": id_cell,
                    "label": label[:140],
                    "state": state,
                    "commit": commit,
                })
        return result

    # Check for Format A (checklist)
    checklist_rows = []
    found_heading = False
    for line in lines:
        stripped = line.strip()
        # Match only ## Found or ## Found, not fixed - not ## Foundation
        if re.match(r"^##\s+Found(?:,\s*not\s*fixed)?$", stripped, re.IGNORECASE):
            found_heading = True
            continue
        if found_heading:
            continue
        # Match - [x] or - [ ] at start of line
        match = re.match(r"^-\s*\[([ x])\]\s+(.+)$", stripped)
        if match:
            checked = match.group(1) == "x"
            row_text = match.group(2)
            id_token, state, commit, label = _split_row_text(row_text)
            if state is None:
                state = "done" if checked else "unknown"
            checklist_rows.append({
                "id": id_token,
                "label": label,
                "state": state,
                "commit": commit,
            })

    if checklist_rows:
        result["format"] = "A"
        result["rows"] = checklist_rows
        # Parse metadata (scan entire text for both formats)
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("STARTED"):
                # STARTED 2026-11-16T22:50:00-08:00  CAP 280
                parts = stripped.split()
                if len(parts) >= 2:
                    result["started"] = parts[1]
                if "CAP" in parts:
                    cap_idx = parts.index("CAP")
                    if cap_idx + 1 < len(parts):
                        try:
                            result["cap"] = int(parts[cap_idx + 1])
                        except ValueError:
                            pass
            elif stripped.upper().startswith("STATUS:"):
                result["status"] = stripped[len("STATUS:"):].strip()
            elif stripped.startswith("Branch:"):
                branch_match = re.search(r"Branch:\s*[`]?([^`\s]+)[`]?\s*(?:from|·\s*Base:\s*main)\s*[`]?([^`\s]+)?", stripped)
                if branch_match:
                    result["branch"] = branch_match.group(1)
                    result["base"] = branch_match.group(2) if branch_match.group(2) else None
            elif stripped.startswith("Builder:"):
                result["builder"] = stripped[len("Builder:"):].strip()
        return result

    # Neither format
    return result


def read_progress(path: str, max_bytes: int = 262144) -> dict:
    """Read a progress file (up to max_bytes) and parse it. Never raises."""
    try:
        with open(path, "rb") as f:
            data = f.read(max_bytes)
        text = data.decode("utf-8", errors="replace")
    except (OSError, IOError):
        text = ""
    return parse_progress(text)


def verify_rows(rows: list[dict], is_ancestor: Callable[[str], bool]) -> dict:
    """Verify rows against an is_ancestor callable."""
    total = len(rows)
    verified = 0
    claimed_unverified = 0
    enriched_rows = []

    for row in rows:
        row_copy = row.copy()
        row_verified = False
        if row.get("state") == "done":
            commit = row.get("commit")
            if commit:
                try:
                    if is_ancestor(commit):
                        row_verified = True
                        verified += 1
                    else:
                        claimed_unverified += 1
                except Exception:
                    claimed_unverified += 1
            else:
                # Done row with no commit
                claimed_unverified += 1
        row_copy["verified"] = row_verified
        enriched_rows.append(row_copy)

    percent = round(100 * verified / total) if total else None

    return {
        "total": total,
        "verified": verified,
        "claimed_unverified": claimed_unverified,
        "rows": enriched_rows,
        "percent": percent,
    }


def git_is_ancestor(worktree: str, branch: str) -> Callable[[str], bool]:
    """Return a callable that checks if a commit is an ancestor of branch in worktree."""
    def check(commit: str) -> bool:
        # Only call git with valid hex commits
        if not HEX_COMMIT_RE.fullmatch(commit):
            return False
        try:
            result = subprocess.run(
                ["git", "-C", worktree, "merge-base", "--is-ancestor", commit, branch],
                timeout=5,
                capture_output=True,
            )
            return result.returncode == 0
        except Exception:
            return False
    return check