r"""
Work board collector string scrubber.

Purpose:
    Sanitize every string the Work board collector shows ("now doing", reasons, titles)
    so no secret or token can reach the board.

Drop words (case-insensitive, whole-line drop if any appears):
    generic-api-key, secret, password, token, apikey, authorization

Mask patterns (replaced with [MASKED], in order):
    1. sk-[A-Za-z0-9_-]{8,}                    (OpenAI-style keys)
    2. xai-[A-Za-z0-9_-]{8,}                   (xAI keys)
    3. gh[po]_[A-Za-z0-9_]{8,}                 (GitHub tokens)
    4. AIza[A-Za-z0-9_-]{20,}                  (Google API keys)
    5. nvapi-[A-Za-z0-9_-]{8,}                 (NVIDIA API keys)
    6. Bearer\s+\S+                            (Bearer tokens, case-insensitive)
    7. URL userinfo: scheme://user:pass@host -> scheme://[MASKED]@host
       Also masks scheme://user@host -> scheme://[MASKED]@host
    8. Long opaque runs bounded by string edge or char outside run's class:
       a) [A-Za-z0-9+=]{32,}                   (hex/base64 without separators)
       b) [A-Za-z0-9+/]{40,}={0,2}             (base64 with / and +)
       c) [A-Za-z0-9_-]{32,}                   (base64url tokens) ONLY when run
          contains at least one uppercase letter AND at least one digit.
          Lowercase kebab job names like
          revc1-composer-w5-signed-checklist-amend-void must survive.

Cap:
    Default 140 characters. If longer, cut to cap-1 and append '…' (U+2026),
    so result is at most cap chars.
"""

import re
from typing import Iterable, Optional

DROP_WORDS = ("generic-api-key", "secret", "password", "token", "apikey", "authorization")

# Compiled regex patterns for masking, in order
_PATTERNS = [
    # 1. OpenAI-style keys
    (re.compile(r'sk-[A-Za-z0-9_-]{8,}'), '[MASKED]'),
    # 2. xAI keys
    (re.compile(r'xai-[A-Za-z0-9_-]{8,}'), '[MASKED]'),
    # 3. GitHub tokens (ghp_ or gho_)
    (re.compile(r'gh[po]_[A-Za-z0-9_]{8,}'), '[MASKED]'),
    # 4. Google API keys
    (re.compile(r'AIza[A-Za-z0-9_-]{20,}'), '[MASKED]'),
    # 5. NVIDIA API keys
    (re.compile(r'nvapi-[A-Za-z0-9_-]{8,}'), '[MASKED]'),
    # 6. Bearer tokens (case-insensitive). Extra folded chunks are absorbed
    # by _mask_split_keys before this pattern runs.
    (re.compile(r'Bearer\s+\S+', re.IGNORECASE), '[MASKED]'),
    # 7. URL userinfo: scheme://user:pass@host -> scheme://[MASKED]@host
    # Also handles scheme://user@host (no password).
    # After newline collapse, one optional space is allowed at each folded
    # point inside user:pass@host (inside the password, before '@', after '@').
    # The host group stops at '@', so a password that itself contains '@'
    # stays inside the masked userinfo. The path stays outside the match.
    (re.compile(
        r'([a-zA-Z][a-zA-Z0-9+.-]*://)'
        r'(?:[^@/\s]+(?: [^@/\s]+)? ?@ ?)+'
        r'([^@/\s:]+)'
    ), r'\1[MASKED]@\2'),
]

# Key prefixes that may be split by collapsed newlines. The prefix's own run
# is masked together with each following single-space chunk that is >= 4
# chars of the key class and contains a digit or an uppercase letter.
# Ordinary words (please, now) do not qualify and stay outside the mask.
# A prefix with no qualifying chunk is left for the main patterns.
_SPLIT_ABSORB = (
    (re.compile(r'sk-[A-Za-z0-9_-]{4,}'), re.compile(r'[A-Za-z0-9_-]{4,}')),
    (re.compile(r'xai-[A-Za-z0-9_-]{4,}'), re.compile(r'[A-Za-z0-9_-]{4,}')),
    (re.compile(r'gh[po]_[A-Za-z0-9_]{4,}'), re.compile(r'[A-Za-z0-9_]{4,}')),
    (re.compile(r'AIza[A-Za-z0-9_-]{10,}'), re.compile(r'[A-Za-z0-9_-]{4,}')),
    (re.compile(r'nvapi-[A-Za-z0-9_-]{4,}'), re.compile(r'[A-Za-z0-9_-]{4,}')),
    (re.compile(r'Bearer\s+\S+', re.IGNORECASE), re.compile(r'[A-Za-z0-9_-]{4,}')),
)

# Patterns for finding long opaque runs (item 8) - capture groups for span extraction
# 8c: base64url tokens (32+ chars, with uppercase AND digit)
_OPAQUE_8C_PATTERN = re.compile(r'(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{32,})(?![A-Za-z0-9_-])')
# 8a: hex/base64 without separators, 32+ chars (no - or _ in class)
_OPAQUE_8A_PATTERN = re.compile(r'(?<![A-Za-z0-9+=])([A-Za-z0-9+=]{32,})(?![A-Za-z0-9+=])')
# 8b: base64 with / and +, 40+ chars, optional padding
_OPAQUE_8B_PATTERN = re.compile(r'(?<![A-Za-z0-9+/])([A-Za-z0-9+/]{40,}={0,2})(?![A-Za-z0-9+/])')


def _collect_opaque_spans(text: str) -> list[tuple[int, int, str]]:
    """
    Collect all opaque run spans from the original text.
    Returns list of (start, end, type) where type is '8a', '8b', or '8c'.
    For 8c, only includes spans that have uppercase AND digit.
    """
    spans = []
    
    # 8c: base64url - only if contains uppercase AND digit
    for match in _OPAQUE_8C_PATTERN.finditer(text):
        run = match.group(1)
        if any(c.isupper() for c in run) and any(c.isdigit() for c in run):
            spans.append((match.start(1), match.end(1), '8c'))
    
    # 8a: hex/base64 without separators
    for match in _OPAQUE_8A_PATTERN.finditer(text):
        spans.append((match.start(1), match.end(1), '8a'))
    
    # 8b: base64 with / and +, 40+ chars
    # Skip spans with 2+ '/' and no '+' and no '=' (repo paths)
    for match in _OPAQUE_8B_PATTERN.finditer(text):
        run = match.group(1)
        slash_count = run.count('/')
        has_plus = '+' in run
        has_equals = '=' in run
        if slash_count >= 2 and not has_plus and not has_equals:
            continue  # Skip repo-like paths
        spans.append((match.start(1), match.end(1), '8b'))
    
    return spans


def _chunk_has_upper_or_digit(chunk: str) -> bool:
    """True when the chunk itself contains an uppercase letter or a digit."""
    for ch in chunk:
        if ch.isupper() or ch.isdigit():
            return True
    return False


def _absorb_split_key(text: str, prefix: re.Pattern[str], chunk: re.Pattern[str]) -> str:
    """Mask a key prefix plus qualifying single-space continuation chunks.

    Continuation chunks must be a full match of `chunk` (>= 4 of the key
    class) and must contain a digit or an uppercase letter. Masking happens
    only when at least one such chunk is absorbed, so a bare short prefix
    is left for the main patterns.
    """
    parts: list[str] = []
    pos = 0
    for match in prefix.finditer(text):
        if match.start() < pos:
            continue
        end = match.end()
        absorbed = False
        while end < len(text) and text[end] == ' ':
            chunk_match = chunk.match(text, end + 1)
            if chunk_match is None or not _chunk_has_upper_or_digit(chunk_match.group(0)):
                break
            end = chunk_match.end()
            absorbed = True
        if not absorbed:
            continue
        parts.append(text[pos:match.start()])
        parts.append('[MASKED]')
        pos = end
    if not parts:
        return text
    parts.append(text[pos:])
    return ''.join(parts)


def _mask_split_keys(text: str) -> str:
    """Absorb folded key and Bearer chunks after newline collapse."""
    for prefix, chunk in _SPLIT_ABSORB:
        text = _absorb_split_key(text, prefix, chunk)
    return text


def _resolve_overlapping_spans(spans: list[tuple[int, int, str]]) -> list[tuple[int, int]]:
    """
    Merge overlapping or touching spans into unions.
    Sort by start. If the next span overlaps or touches the current one
    (start <= cur_end), extend cur_end = max(cur_end, end); otherwise emit.
    One [MASKED] replaces each merged union.
    Returns non-overlapping (start, end) tuples, sorted by start.
    """
    if not spans:
        return []

    spans_sorted = sorted(spans, key=lambda s: (s[0], s[1]))
    cur_start, cur_end, _type = spans_sorted[0]
    merged: list[tuple[int, int]] = []
    for start, end, _type in spans_sorted[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            merged.append((cur_start, cur_end))
            cur_start, cur_end = start, end
    merged.append((cur_start, cur_end))
    return merged


def _mask_opaque_runs(text: str) -> str:
    """Mask long opaque runs per rule 8, with overlap resolution."""
    spans = _collect_opaque_spans(text)
    resolved = _resolve_overlapping_spans(spans)
    
    if not resolved:
        return text
    
    # Build result by replacing spans with [MASKED]
    result_parts = []
    last_end = 0
    for start, end in resolved:
        result_parts.append(text[last_end:start])
        result_parts.append('[MASKED]')
        last_end = end
    result_parts.append(text[last_end:])
    
    return ''.join(result_parts)


def scrub_line(text: str, cap: int = 140) -> str | None:
    """
    Scrub a single line of text for work board display.
    
    Args:
        text: Input text (must be str, otherwise returns None)
        cap: Maximum output length (default 140)
    
    Returns:
        Scrubbed string, or None if input is not str or contains drop words.
    """
    # 1. Not a str -> return None
    if not isinstance(text, str):
        return None
    
    # 2. Drop words check (case-insensitive)
    lower_text = text.lower()
    for word in DROP_WORDS:
        if word in lower_text:
            return None
    
    # 3. Collapse newlines/tabs/carriage returns to single spaces and strip
    # Do this BEFORE masking so split secrets are caught
    result = re.sub(r'[\n\r\t]+', ' ', text)
    result = re.sub(r' {2,}', ' ', result).strip()
    
    # 4. Absorb keys split across collapsed newlines before main patterns
    # consume only the first piece and leave a tail visible.
    result = _mask_split_keys(result)
    
    # 5. Apply main mask patterns in order (specific patterns 1-7)
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    
    # 6. Mask opaque runs (rule 8) with overlap resolution
    result = _mask_opaque_runs(result)
    
    # 6. Cap to cap characters
    if len(result) > cap:
        result = result[:cap - 1] + '…'
    
    return result


def scrub_lines(lines: Iterable[object], cap: int = 140) -> list[str]:
    """
    Apply scrub_line to each item of an iterable, keep only non-None results, in order.
    
    Args:
        lines: Iterable of input items
        cap: Maximum output length per line (default 140)
    
    Returns:
        List of scrubbed strings (None results dropped)
    """
    result = []
    for line in lines:
        scrubbed = scrub_line(line, cap)
        if scrubbed is not None:
            result.append(scrubbed)
    return result