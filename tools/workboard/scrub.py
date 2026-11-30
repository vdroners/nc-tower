"""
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
    # 6. Bearer tokens (case-insensitive)
    (re.compile(r'Bearer\s+\S+', re.IGNORECASE), '[MASKED]'),
    # 7. URL userinfo: scheme://user:pass@host -> scheme://[MASKED]@host
    # This needs a function replacement to preserve scheme and host
    (re.compile(r'([a-zA-Z][a-zA-Z0-9+.-]*://)[^:@/]+:[^:@/]+(@[^:/\\s]+)([^\s]*)'), r'\1[MASKED]\2\3'),
]

# Patterns for long opaque runs (item 8)
# These are applied after the specific patterns above
# Order: 8c first (base64url tokens), then 8a, then 8b
# 8c must run first to protect base64url tokens from 8a/8b partial matches
_OPAQUE_PATTERNS = [
    # 8c: base64url tokens (32+ chars, with uppercase AND digit)
    # Only mask if contains at least one uppercase letter AND at least one digit
    # Lowercase kebab job names like revc1-composer-w5-signed-checklist-amend-void must survive
    re.compile(r'(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{32,})(?![A-Za-z0-9_-])'),
    # 8a: hex/base64 without separators, 32+ chars
    # Exclude runs adjacent to - or _ (those are base64url, handled by 8c)
    # Hyphen at start of char class to avoid range interpretation
    re.compile(r'(?<![-A-Za-z0-9+=_])([A-Za-z0-9+=]{32,})(?![-A-Za-z0-9+=_])'),
    # 8b: base64 with / and +, 40+ chars, optional padding
    re.compile(r'(?<![A-Za-z0-9+/])([A-Za-z0-9+/]{40,}={0,2})(?![A-Za-z0-9+/])'),
]


def _mask_opaque_runs(text: str) -> str:
    """Mask long opaque runs per rule 8."""
    # 8c: base64url - only mask if contains uppercase AND digit
    # Must run first to protect base64url tokens from 8a/8b partial matches
    def replace_base64url(match):
        run = match.group(1)
        has_upper = any(c.isupper() for c in run)
        has_digit = any(c.isdigit() for c in run)
        if has_upper and has_digit:
            return '[MASKED]'
        return run
    
    text = _OPAQUE_PATTERNS[0].sub(replace_base64url, text)
    
    # 8a and 8b: mask unconditionally
    for pattern in _OPAQUE_PATTERNS[1:]:
        text = pattern.sub('[MASKED]', text)
    
    return text


def scrub_line(text: object, cap: int = 140) -> Optional[str]:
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
    
    # 3. Apply mask patterns in order
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    
    # Mask opaque runs
    result = _mask_opaque_runs(result)
    
    # 4. Collapse newlines/tabs/carriage returns to single spaces and strip
    result = re.sub(r'[\n\r\t]+', ' ', result)
    result = re.sub(r' {2,}', ' ', result).strip()
    
    # 5. Cap to cap characters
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