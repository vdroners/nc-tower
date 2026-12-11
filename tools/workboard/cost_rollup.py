"""
Cost roll-up for Work Board items.

Run from repo root: python3 -m unittest tools/workboard/tests/test_cost_rollup.py
"""

import re
from collections import defaultdict


# Prefix patterns to strip (builder/attempt affixes)
_PREFIX_PATTERNS = [
    r"^(?:(?:claude|cc|ccjob):)?p[12]:",
    r"^grok-",
    r"^cursor-",
    r"^cur-",
    r"^revc\d+-grok-",
    r"^revc\d+-composer-",
    r"^revc\d+-",
    r"^(?:rev|gate|cg)-",
    r"^chain-",
    r"^ft-",
]

# Suffix patterns to strip (ftq lane suffixes must come before generic -aN/-gN)
_SUFFIX_PATTERNS = [
    r"-zai$",
    r"-nvidia$",
    r"-gemini$",
    r"-r\d+$",
    r"-[a-z0-9]+-a\d+$",
    r"-[a-z0-9]+-g\d+$",
    r"-a\d+$",
    r"-g\d+$",
    r"\.try\d+-\d{4}$",
    r"-prev-\d{4}$",
]

_COMPILED_PREFIXES = [re.compile(p) for p in _PREFIX_PATTERNS]
_COMPILED_SUFFIXES = [re.compile(p) for p in _SUFFIX_PATTERNS]


def item_id(name: str) -> str:
    """Strip builder/attempt affixes from an item name so attempts roll up together.

    Prefixes stripped: grok-, cursor-, cur-, revc1-..revc9- (and revc<N>-grok- / revc<N>-composer-),
    rev-, gate-, cg-, chain-, ft-.
    Suffixes stripped: -zai, -nvidia, -gemini, -rN, -aN, -gN, .tryN-HHMM, -prev-HHMM,
    and ftq lane suffix -<lane>-aN / -<lane>-gN (lane = lowercase letters/digits).

    Examples:
        >>> item_id("revc2-grok-wb-b-fix5")
        'wb-b-fix5'
        >>> item_id("wb-b-fix6-zai")
        'wb-b-fix6'
        >>> item_id("ft-wb-a2-ledger-kimi-a2")
        'wb-a2-ledger'
    """
    if not isinstance(name, str):
        return str(name)

    result = name

    # Loop prefix stripping until no prefix matches (handles combined prefixes like ft-revc3-...)
    max_loops = 10
    for _ in range(max_loops):
        changed = False
        for pattern in _COMPILED_PREFIXES:
            new_result = pattern.sub("", result)
            if new_result != result:
                result = new_result
                changed = True
                break
        if not changed:
            break

    # Strip suffixes
    for pattern in _COMPILED_SUFFIXES:
        result = pattern.sub("", result)

    return result


def rollup(rows, merged_items=(), checklists=None):
    """Roll up ledger rows per item.

    Args:
        rows: iterable of dicts with keys run_id, item, kind, builder, status, outcome,
              cost_usd (float or None), cost_kind (free|api_equiv|estimate), started
        merged_items: set of item names that are merged
        checklists: dict[item] -> {"total": int, "verified": int}

    Returns:
        dict[item] -> {
            "builds": int,
            "gates": int,
            "reruns": int,
            "merge_tests": int,
            "cost_usd": float,
            "cost_kind": "free" | "estimate" | "api_equiv",
            "merged": bool,
            "to_merge_usd": float | None,
        }
    """
    if checklists is None:
        checklists = {}

    merged_set = set(merged_items) if merged_items else set()

    # Accumulators per item_id
    builds = defaultdict(int)
    gates = defaultdict(int)
    merge_tests = defaultdict(int)
    cost_usd = defaultdict(float)
    cost_kinds = defaultdict(set)
    builders_seen = defaultdict(set)

    for row in rows:
        if not isinstance(row, dict):
            continue

        item_name = row.get("item")
        if not item_name:
            continue

        iid = item_id(item_name)
        kind = row.get("kind")
        builder = row.get("builder")
        cusd = row.get("cost_usd")
        ckind = row.get("cost_kind")

        if kind == "build":
            builds[iid] += 1
            if builder:
                builders_seen[iid].add(builder)
        elif kind == "gate":
            gates[iid] += 1
        elif kind == "merge_test":
            merge_tests[iid] += 1

        if isinstance(cusd, (int, float)):
            cost_usd[iid] += cusd

        if ckind in ("free", "api_equiv", "estimate"):
            cost_kinds[iid].add(ckind)

    # Determine cost_kind per item
    def decide_kind(kinds):
        if not kinds:
            return "free"
        if "estimate" in kinds:
            return "estimate"
        if "api_equiv" in kinds:
            return "api_equiv"
        return "free"

    result = {}
    all_items = set(builds) | set(gates) | set(merge_tests) | set(cost_usd) | set(cost_kinds)
    for iid in all_items:
        b = builds.get(iid, 0)
        g = gates.get(iid, 0)
        m = merge_tests.get(iid, 0)
        c = cost_usd.get(iid, 0.0)
        k = decide_kind(cost_kinds.get(iid, set()))
        merged = iid in merged_set
        to_merge = c if merged else None

        result[iid] = {
            "builds": b,
            "gates": g,
            "reruns": max(0, b - 1),
            "merge_tests": m,
            "cost_usd": c,
            "cost_kind": k,
            "merged": merged,
            "to_merge_usd": to_merge,
        }

    return result


def per_builder(rows, checklists=None):
    """Compute per-builder cost and verified items.

    Args:
        rows: iterable of dicts with keys item, builder, cost_usd, cost_kind, kind
        checklists: dict[item] -> {"total": int, "verified": int}

    Returns:
        dict[builder] -> {
            "cost_usd": float,
            "verified_items": int,
            "usd_per_verified_item": float | None,
        }
    """
    if checklists is None:
        checklists = {}

    builder_cost = defaultdict(float)
    builder_items = defaultdict(set)

    for row in rows:
        if not isinstance(row, dict):
            continue

        builder = row.get("builder")
        item_name = row.get("item")
        kind = row.get("kind")
        cusd = row.get("cost_usd")

        if not builder or not item_name:
            continue

        iid = item_id(item_name)
        
        # Only credit item to builder if kind == "build" (or kind is not specified / build row)
        # Task rule: "items that builder built at least once"
        if kind == "build":
            builder_items[builder].add(iid)

        if isinstance(cusd, (int, float)):
            builder_cost[builder] += cusd

    result = {}
    # All builders that have cost or built items
    all_builders = set(builder_cost) | set(builder_items)
    for builder in all_builders:
        total_verified = 0
        for iid in builder_items.get(builder, set()):
            cl = checklists.get(iid)
            if cl and isinstance(cl, dict):
                verified = cl.get("verified")
                if isinstance(verified, int):
                    total_verified += verified

        cost = builder_cost.get(builder, 0.0)
        usd_per = cost / total_verified if total_verified > 0 else None

        result[builder] = {
            "cost_usd": cost,
            "verified_items": total_verified,
            "usd_per_verified_item": usd_per,
        }

    return result
