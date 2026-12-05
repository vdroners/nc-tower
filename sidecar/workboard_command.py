#!/usr/bin/env python3
"""Allowlisted work-board commands.

The sidecar validates one request and writes one JSON file. It does not
run the verb. The host runner (tools/workboard/runner.py) imports this
module and re-validates the same allowlist before it does anything.

Free text (reason, note, confirm text, an answer) is length-capped and
stored for the audit. It is never a shell argument and never a model prompt.

WP-S1: HARD_LIMITS (never-verbs, never-account p1) is checked before the
allowlist at the sidecar and again at the runner. Preview verbs carry a hash
over board facts; sidecar and runner recompute it with preview_facts().
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import hmac
import json
import os
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

DEFAULT_COMMANDS_DIR = "/media/4TB/ops/workboard/commands"
IDEMPOTENCY_WINDOW_S = 600
TEXT_MAX = 500

# Ids only. Same pattern for an item id, a queue-row id and a Needs-Sarge
# question id (those ids are already this shape, e.g. t2078s13681).
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
BUILDER_RE = re.compile(r"^(grok|cursor|openclaw)$")
GRADE_RE = re.compile(r"^[ABCDF]$")
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$")
IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
# WP-S1 argument kinds. Enums, not free text: none of these can carry a path.
REPO_RE = re.compile(r"^(gcs|tower)$")
PD_MODE_RE = re.compile(r"^(push-only|deploy-only)$")
# A triage flag id as the collector emits it: the lowercased file stem of an
# uncleared STOP-*.md or PUSHDEPLOY-*.md (tools/workboard/pipeline.py).
FLAG_RE = re.compile(r"^(stop|pushdeploy)-[a-z0-9][a-z0-9._-]{0,79}$")
# Overage-capable accounts. p1 is never in this set (see HARD_LIMITS).
OVERAGE_ACCOUNTS = ("p2", "codex", "cursor")
ACCOUNT_RE = re.compile(r"^(p2|codex|cursor)$")
UNTIL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PREVIEW_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
# Full git SHA of main (collector repos[*].head, WP-S1 fix R1).
HEAD_RE = re.compile(r"^[0-9a-f]{40}$")

OVERAGE_MAX_S = 12 * 3600
PREVIEW_TTL_S = 600
PREVIEW_SKEW_S = 30

# Hard limits (Sarge 9:21 and 9:36 AM PT 12/3). Code, not config: nothing a
# request, a board or an env var says can add to VERBS what is listed here.
# Checked before the allowlist so the reason names the limit.
HARD_LIMITS: dict[str, frozenset[str]] = {
    "never_verbs": frozenset(
        {
            # release and git
            "merge", "rebase", "push", "force_push", "deploy", "release",
            "version_bump", "bump_version",
            # services and the gateway
            "restart", "restart_service", "restart_gateway", "gateway_restart",
            "restart_container", "container_restart", "gateway", "gcs_sitl",
            # aircraft
            "aircraft", "arm", "disarm", "vehicle_command", "sign",
            # gates, models, prompts, secrets, shell
            "skip_gate", "gate_skip", "opus", "launch_opus", "edit_prompt",
            "run_prompt", "read_secret", "shell",
            # profile 1 overage in any spelling
            "approve_overage_p1", "p1_overage", "overage_p1",
        }
    ),
    # Compared after lowercasing and dropping everything but [a-z0-9].
    "never_accounts": frozenset({"p1", "profile1", "claudep1", "claudeteam", "team"}),
}

# Removed by Sarge's 9:36/9:39 AM PT ruling (FU queue retired; the dormant
# approve_deploy log line is not the deploy path). A request naming one is a 400.
RETIRED_VERBS = frozenset({"fu_queue_pause", "fu_queue_resume", "reorder_queue", "approve_deploy"})

# One source of truth. The runner imports VERBS; it does not keep a second list.
# Class: C0 read-only, C1 reversible, C2 running work or spend, C3 release/spend.
# "args" are required. "optional" may be omitted and may not be null.
# "preview": the POST must carry a preview hash that still matches the board.
# "confirm": "phrase" means confirm_text must equal confirm_phrase().
# "needs_board": False lets a safety-reducing verb (pause, revoke) run when the
# board is unreadable.
# "flight_check": the runner also refuses on an open (or unknown) flight
# session. Every C2/C3 write that adds permission has it (plan 6.3 item 6);
# pause, revoke and shorten only reduce permission and do not.
VERBS: dict[str, dict[str, Any]] = {
    "ack_problem": {"class": "C0", "args": {"item": "id"}, "optional": {}},
    "mark_grade": {"class": "C1", "args": {"item": "id", "grade": "grade"}, "optional": {}},
    "answer_needs_sarge": {
        "class": "C1",
        "args": {"id": "id"},
        "optional": {},
        "note_required": True,
    },
    "stop_job": {
        "class": "C2",
        "args": {"item": "id"},
        "optional": {},
        "reason_required": True,
        "touches_running": True,
    },
    "requeue_findings": {"class": "C2", "args": {"item": "id"}, "optional": {"builder": "builder"}},
    "move_builder": {"class": "C2", "args": {"row": "id", "builder": "builder"}, "optional": {}},
    "pushdeploy_pause": {"class": "C1", "args": {}, "optional": {}, "needs_board": False},
    "pushdeploy_resume": {
        "class": "C3",
        "args": {},
        "optional": {},
        "preview": True,
        "confirm": "phrase",
        "flight_check": True,
    },
    "pushdeploy_run_now": {
        "class": "C3",
        "args": {"repo": "repo"},
        "optional": {"mode": "pd_mode"},
        "preview": True,
        "confirm": "phrase",
        "flight_check": True,
    },
    "pushdeploy_clear_flag": {
        "class": "C2",
        "args": {"flag": "flag"},
        "optional": {},
        "preview": True,
        "touches_running": True,
        "flight_check": True,
    },
    "approve_overage": {
        "class": "C3",
        "args": {"account": "account", "until": "until"},
        "optional": {},
        "preview": True,
        "confirm": "phrase",
        "flight_check": True,
    },
    "revoke_overage": {"class": "C1", "args": {"account": "account"}, "optional": {}, "needs_board": False},
    # Plan 6.2: a sooner until is one confirm. Only ever reduces an active
    # approval; an extension or a new approval is approve_overage (C3, typed).
    "shorten_overage": {
        "class": "C1",
        "args": {"account": "account", "until": "until"},
        "optional": {},
        "preview": True,
    },
}

if set(VERBS) & (HARD_LIMITS["never_verbs"] | RETIRED_VERBS):  # pragma: no cover - import guard
    raise RuntimeError("a never or retired verb is in VERBS")

_BODY_FIELDS = {
    "verb",
    "args",
    "user",
    "idempotency_key",
    "confirm_text",
    "reason",
    "note",
    "preview_hash",
    "preview_at",
}
_STORED_FIELDS = _BODY_FIELDS | {"requested_at"}

# Held across prune + lookup + insert. flock is per-process, so a threaded
# sidecar also needs this lock (trap 68).
_WRITE_LOCK = threading.Lock()

NowFn = Callable[[], float]


def verb_names() -> frozenset[str]:
    return frozenset(VERBS)


def verb_class(verb: str) -> str | None:
    spec = VERBS.get(verb)
    return None if spec is None else str(spec["class"])


def touches_running(verb: str) -> bool:
    spec = VERBS.get(verb)
    if spec is None:
        return False
    return bool(spec.get("touches_running")) or spec.get("class") == "C3"


def commands_dir_from_env() -> Path:
    return Path(os.environ.get("WORKBOARD_COMMANDS_DIR", DEFAULT_COMMANDS_DIR))


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_requested_at(value: Any) -> float | None:
    """Parse a stored requested_at. None if it is not a UTC stamp we wrote."""
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return dt.timestamp()


def _fail(reason: str, http: int = 400) -> dict[str, Any]:
    return {"ok": False, "error": "bad_request", "reason": reason, "http": http}


def never_account(value: Any) -> bool:
    """True when a value names a never-account (p1) in any spelling."""
    if not isinstance(value, str):
        return False
    folded = re.sub(r"[^a-z0-9]", "", value.lower())
    return folded in HARD_LIMITS["never_accounts"]


def parse_until(value: Any) -> float | None:
    """Parse an args.until stamp. Only the exact UTC form we document."""
    if not isinstance(value, str) or UNTIL_RE.fullmatch(value) is None:
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return dt.timestamp()


def _check_kind(kind: str, value: Any) -> str | None:
    if not isinstance(value, str):
        return f"bad_type:{kind}"
    if kind == "account" and never_account(value):
        return "never_account"
    patterns = {
        "id": ID_RE,
        "builder": BUILDER_RE,
        "grade": GRADE_RE,
        "repo": REPO_RE,
        "pd_mode": PD_MODE_RE,
        "flag": FLAG_RE,
        "account": ACCOUNT_RE,
    }
    if kind == "until":
        return None if parse_until(value) is not None else "bad_arg:until"
    pattern = patterns.get(kind)
    if pattern is None:
        return "bad_arg:unknown"
    return None if pattern.fullmatch(value) else f"bad_arg:{kind}"


def _check_text(value: Any, field: str, required: bool) -> str | None:
    if value is None:
        return f"missing_field:{field}" if required else None
    if not isinstance(value, str):
        return f"bad_type:{field}"
    if len(value) > TEXT_MAX:
        return f"text_too_long:{field}"
    if required and value.strip() == "":
        return f"missing_field:{field}"
    return None


def _check_args(spec: dict[str, Any], args: Any) -> str | None:
    if not isinstance(args, dict):
        return "bad_type:args"
    required: dict[str, str] = spec["args"]
    optional: dict[str, str] = spec.get("optional") or {}
    allowed = set(required) | set(optional)
    for key in args:
        if key not in allowed:
            return f"extra_arg:{key}"
    for key, kind in list(required.items()) + list(optional.items()):
        if key not in args:
            if key in required:
                return f"missing_arg:{key}"
            continue
        reason = _check_kind(kind, args[key])
        if reason == "never_account":
            return reason
        if reason and reason.startswith("bad_type:"):
            return f"bad_type:{key}"
        if reason:
            return f"bad_arg:{key}"
    return None


def check_until(until: float, now: float) -> str | None:
    """Window for approve_overage: strictly future, at most 12 hours away."""
    if until <= now:
        return "until_past"
    if until - now > OVERAGE_MAX_S:
        return "until_over_cap"
    return None


def verb_refusal(verb: Any) -> str | None:
    """Hard limits first, then retired verbs, then the allowlist."""
    if not isinstance(verb, str):
        return "bad_type:verb"
    if verb in HARD_LIMITS["never_verbs"] or never_account(verb):
        return "never_verb"
    if verb in RETIRED_VERBS:
        return "retired_verb"
    if verb not in VERBS:
        return "unknown_verb"
    return None


def validate_request(body: Any, now: float | None = None) -> dict[str, Any]:
    """Validate a POST body. On success the dict has ok True and a normalized record body.

    The returned record has no requested_at yet; the writer adds that under the lock.
    ``now`` is the clock for the overage window; the runner passes its own.
    """
    if not isinstance(body, dict):
        return _fail("bad_type:body")
    extra = set(body) - _BODY_FIELDS
    if extra:
        name = sorted(extra)[0]
        return _fail(f"extra_field:{name}")
    verb = body.get("verb")
    if not isinstance(verb, str):
        return _fail("bad_type:verb" if "verb" in body else "missing_field:verb")
    refusal = verb_refusal(verb)
    if refusal:
        return _fail(refusal)
    spec = VERBS[verb]
    if "args" not in body:
        return _fail("missing_field:args")
    reason = _check_args(spec, body.get("args"))
    if reason:
        return _fail(reason)
    user = body.get("user")
    if not isinstance(user, str):
        return _fail("bad_type:user" if "user" in body else "missing_field:user")
    if USER_RE.fullmatch(user) is None:
        return _fail("bad_user")
    key = body.get("idempotency_key")
    if not isinstance(key, str):
        return _fail(
            "bad_type:idempotency_key" if "idempotency_key" in body else "missing_field:idempotency_key"
        )
    if IDEMPOTENCY_RE.fullmatch(key) is None:
        return _fail("bad_idempotency_key")
    if "confirm_text" not in body:
        return _fail("missing_field:confirm_text")
    confirm = body.get("confirm_text")
    text_reason = _check_text(confirm, "confirm_text", required=False)
    if text_reason:
        return _fail(text_reason)
    if not isinstance(confirm, str):
        return _fail("bad_type:confirm_text")
    reason_text = body.get("reason") if "reason" in body else None
    note_text = body.get("note") if "note" in body else None
    if "reason" in body:
        text_reason = _check_text(reason_text, "reason", required=False)
        if text_reason:
            return _fail(text_reason)
    if "note" in body:
        text_reason = _check_text(note_text, "note", required=False)
        if text_reason:
            return _fail(text_reason)
    if spec.get("reason_required"):
        text_reason = _check_text(reason_text, "reason", required=True)
        if text_reason:
            return _fail("reason_required" if text_reason.startswith("missing") else text_reason)
    if spec.get("note_required"):
        text_reason = _check_text(note_text, "note", required=True)
        if text_reason:
            return _fail("note_required" if text_reason.startswith("missing") else text_reason)
    clock = time_now() if now is None else float(now)
    if "until" in body["args"]:
        window = check_until(float(parse_until(body["args"]["until"]) or 0.0), clock)
        if window:
            return _fail(window)
    preview_hash = body.get("preview_hash")
    preview_at = body.get("preview_at")
    if spec.get("preview"):
        if "preview_hash" not in body or "preview_at" not in body:
            return _fail("preview_required")
    if ("preview_hash" in body) != ("preview_at" in body):
        return _fail("preview_required")
    if "preview_hash" in body and (
        not isinstance(preview_hash, str) or PREVIEW_HASH_RE.fullmatch(preview_hash) is None
    ):
        return _fail("bad_preview_hash")
    if "preview_at" in body and parse_requested_at(preview_at) is None:
        return _fail("bad_preview_at")
    if spec.get("confirm") == "phrase":
        if confirm != confirm_phrase(verb, body["args"]):
            return _fail("confirm_mismatch")
    record: dict[str, Any] = {
        "verb": verb,
        "args": dict(body["args"]),
        "user": user,
        "idempotency_key": key,
        "confirm_text": confirm,
        "reason": reason_text if isinstance(reason_text, str) else None,
        "note": note_text if isinstance(note_text, str) else None,
    }
    if "preview_hash" in body:
        record["preview_hash"] = preview_hash
        record["preview_at"] = preview_at
    return {"ok": True, "record": record}


def validate_stored(record: Any, now: float | None = None) -> dict[str, Any]:
    """Re-validate a file the sidecar wrote. Extra keys are a tampered file."""
    if not isinstance(record, dict):
        return _fail("bad_type:body")
    extra = set(record) - _STORED_FIELDS
    if extra:
        return _fail(f"extra_field:{sorted(extra)[0]}")
    checked = validate_request({k: v for k, v in record.items() if k != "requested_at"}, now=now)
    if not checked.get("ok"):
        return checked
    stamp = parse_requested_at(record.get("requested_at"))
    if stamp is None:
        return _fail("bad_requested_at")
    out = dict(checked["record"])
    out["requested_at"] = record["requested_at"]
    return {"ok": True, "record": out}


def _pt_clock(epoch: float) -> str:
    """'5:00 PM' in America/Los_Angeles, with the US DST rule written out.

    No tzdata lookup: the sidecar image and the host must print the same
    phrase, and the slim image may not ship zoneinfo.
    """
    dt = datetime.fromtimestamp(epoch, timezone.utc)

    def sunday(month: int, nth: int, hour_utc: int) -> datetime:
        first = datetime(dt.year, month, 1, tzinfo=timezone.utc)
        day = 1 + (6 - first.weekday()) % 7 + 7 * (nth - 1)
        return datetime(dt.year, month, day, hour_utc, tzinfo=timezone.utc)

    # 2:00 AM local: 10:00 UTC in March (PST), 09:00 UTC in November (PDT).
    dst = sunday(3, 2, 10) <= dt < sunday(11, 1, 9)
    local = dt + timedelta(hours=-7 if dst else -8)
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def confirm_phrase(verb: str, args: dict[str, Any]) -> str | None:
    """The exact text a typed-confirm verb needs. None for click-confirm verbs."""
    spec = VERBS.get(verb)
    if spec is None or spec.get("confirm") != "phrase":
        return None
    if verb == "pushdeploy_resume":
        return "resume pushdeploy"
    if verb == "pushdeploy_run_now":
        mode = args.get("mode")
        return f"run {args.get('repo')} now" + (f" {mode}" if isinstance(mode, str) else "")
    if verb == "approve_overage":
        until = parse_until(args.get("until"))
        if until is None:
            return None
        return f"overage {args.get('account')} until {_pt_clock(until)}"
    return None


class PreviewError(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _block(board: Any, key: str) -> Any:
    return board.get(key) if isinstance(board, dict) else None


def _num_map(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {str(k): value[k] for k in sorted(value) if isinstance(value[k], (int, float)) and not isinstance(value[k], bool)}


def preview_facts(verb: str, args: dict[str, Any], board: Any) -> tuple[dict[str, Any], list[str]]:
    """Facts the hash covers, and blockers to show. Read-only.

    ``board`` is the sanitized board (load_workboard()["data"]). Sidecar and
    runner both call this, so the same file gives the same hash. Volatile
    numbers (ages, remaining seconds) are left out so a collector pass alone
    does not make a preview stale.
    """
    if not isinstance(board, dict):
        raise PreviewError("board_unavailable")
    blockers: list[str] = []
    if verb.startswith("pushdeploy_") and verb != "pushdeploy_clear_flag":
        pd = _block(board, "pushdeploy")
        if not isinstance(pd, dict):
            raise PreviewError("pushdeploy_not_reported")
        facts: dict[str, Any] = {"enabled": pd.get("enabled") is True}
        if verb == "pushdeploy_run_now":
            repos = pd.get("repos") if isinstance(pd.get("repos"), dict) else {}
            repo = repos.get(args.get("repo"))
            if not isinstance(repo, dict):
                raise PreviewError("repo_not_reported")
            flags = _num_map(pd.get("flags"))
            head = repo.get("head")
            if not isinstance(head, str) or HEAD_RE.fullmatch(head) is None:
                # Fail closed: run-now is bound to the reviewed revision.
                raise PreviewError("head_not_reported")
            facts.update(
                {
                    "repo": args.get("repo"),
                    "head": head,
                    "mode": args.get("mode") or "push-and-deploy",
                    "ahead": repo.get("ahead") if isinstance(repo.get("ahead"), int) else None,
                    "flags": flags,
                    "blocked_since": _num_map(pd.get("blocked_since")),
                    "last_result": pd.get("last_result") if isinstance(pd.get("last_result"), str) else None,
                }
            )
            if facts["ahead"] == 0:
                blockers.append("nothing_ahead")
            if flags:
                blockers.append("pushdeploy_flag_set")
            blockers.append("armed_and_flight_checked_on_host")
        return facts, blockers
    if verb == "pushdeploy_clear_flag":
        triage = _block(board, "triage")
        rows = triage.get("flags") if isinstance(triage, dict) else None
        if not isinstance(rows, list):
            raise PreviewError("flags_not_reported")
        for row in rows:
            if isinstance(row, dict) and row.get("id") == args.get("flag"):
                return {"flag": {k: row.get(k) for k in ("id", "kind", "since") if isinstance(row.get(k), str)}}, blockers
        raise PreviewError("flag_not_on_board")
    if verb in {"approve_overage", "revoke_overage", "shorten_overage"}:
        account = args.get("account")
        if never_account(account) or account not in OVERAGE_ACCOUNTS:
            raise PreviewError("never_account" if never_account(account) else "bad_arg:account")
        accounts = _block(board, "accounts")
        if not isinstance(accounts, list):
            raise PreviewError("accounts_not_reported")
        row = next((r for r in accounts if isinstance(r, dict) and r.get("id") == account), None)
        if row is None:
            raise PreviewError("account_not_reported")
        overage = row.get("overage") if isinstance(row.get("overage"), dict) else {}
        if verb == "approve_overage" and overage.get("capable") is not True:
            raise PreviewError("account_not_capable")
        facts = {
            "account": account,
            "plan": row.get("plan") if isinstance(row.get("plan"), str) else None,
            "state": overage.get("state") if isinstance(overage.get("state"), str) else None,
            "current_until": overage.get("until") if isinstance(overage.get("until"), str) else None,
        }
        if verb == "approve_overage":
            facts["requested_until"] = args.get("until")
        if verb == "shorten_overage":
            # Only a sooner until on an active approval. Board facts here; the
            # runner repeats the test against the live file under its lock.
            current = parse_stamp(facts["current_until"])
            requested = parse_until(args.get("until"))
            if facts["state"] not in ACTIVE_OVERAGE or current is None or requested is None:
                raise PreviewError("not_a_shortening")
            if int(requested) >= int(current):
                raise PreviewError("not_a_shortening")
            facts = {
                "account": account,
                "state": facts["state"],
                "current_until": facts["current_until"],
                "requested_until": args.get("until"),
                "direction": "shorter",
            }
        return facts, blockers
    raise PreviewError("no_preview")


ACTIVE_OVERAGE = frozenset({"on", "expiring"})


def parse_stamp(value: Any) -> float | None:
    """An ISO stamp with an explicit offset (the collector's overage until and
    flag since forms), to epoch seconds. None for anything without an offset."""
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.timestamp()


def preview_hash(verb: str, args: dict[str, Any], facts: dict[str, Any], preview_at: str) -> str:
    payload = {"v": 1, "verb": verb, "args": args, "facts": facts, "at": preview_at}
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def build_preview(query: Any, board: Any, now: float | None = None) -> dict[str, Any]:
    """GET /ops/workboard/preview. No side effects. ``query`` is parse_qs output."""
    if not isinstance(query, dict):
        return _fail("bad_query")
    flat: dict[str, str] = {}
    for key, values in query.items():
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str):
            return _fail("repeated_key")
        flat[str(key)] = values[0]
    verb = flat.pop("verb", None)
    refusal = verb_refusal(verb) if verb is not None else "missing_field:verb"
    if refusal:
        return _fail(refusal)
    spec = VERBS[str(verb)]
    reason = _check_args(spec, flat)
    if reason:
        return _fail(reason)
    clock = time_now() if now is None else float(now)
    if "until" in flat:
        window = check_until(float(parse_until(flat["until"]) or 0.0), clock)
        if window:
            return _fail(window)
    try:
        facts, blockers = preview_facts(str(verb), flat, board)
    except PreviewError as exc:
        return _fail(exc.reason, http=409)
    at = _iso(clock)
    out: dict[str, Any] = {
        "ok": True,
        "verb": verb,
        "args": flat,
        "class": spec["class"],
        "facts": facts,
        "blockers": blockers,
        "confirm": "typed" if spec.get("confirm") == "phrase" else "single",
        "phrase": confirm_phrase(str(verb), flat),
        "preview_at": at,
        "preview_hash": preview_hash(str(verb), flat, facts, at),
        "expires_at": _iso(clock + PREVIEW_TTL_S),
    }
    if "until" in flat:
        until = float(parse_until(flat["until"]) or 0.0)
        out["duration_s"] = int(until - clock)
        out["cap_remaining_s"] = int(OVERAGE_MAX_S - (until - clock))
    return out


def check_preview(record: dict[str, Any], board: Any, now: float) -> str | None:
    """Re-derive the facts and compare hashes. Sidecar and runner both call this."""
    spec = VERBS.get(record.get("verb"))
    if spec is None:
        return "unknown_verb"
    if not spec.get("preview"):
        return None
    stamp = parse_requested_at(record.get("preview_at"))
    given = record.get("preview_hash")
    if stamp is None or not isinstance(given, str):
        return "preview_required"
    if stamp > now + PREVIEW_SKEW_S or now - stamp > PREVIEW_TTL_S:
        return "preview_expired"
    try:
        facts, _blockers = preview_facts(record["verb"], record["args"], board)
    except PreviewError as exc:
        return exc.reason
    expected = preview_hash(record["verb"], record["args"], facts, record["preview_at"])
    if not hmac.compare_digest(expected, given):
        return "stale_preview"
    return None


# Audit mirror: the sidecar container cannot see ~/claude-jobs, so the runner
# writes each masked line here too and the audit endpoint reads only this file.
AUDIT_MIRROR_NAME = "audit.jsonl"
AUDIT_KEYS = ("at", "source", "uuid", "user", "verb", "args", "outcome", "reason", "detail", "preview_hash")
AUDIT_READ_BYTES = 262144
_SAFE_WORD = re.compile(r"^[a-z0-9_]{1,40}$")


def audit_mirror_path(commands_dir: str | Path | None = None) -> Path:
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    return root.parent / AUDIT_MIRROR_NAME


# Shared files: the sidecar runs as root and the runner as vdroners. The
# commands tree is setgid group vdroners, so a new file inherits the group and
# gets 0660 by explicit fchmod (the umask never decides; WP-S1 fix R6a).
SHARED_FILE_MODE = 0o660
SHARED_DIR_MODE = 0o2770


def _share_fd(fd: int) -> None:
    """0660 on a file we own. A file another identity created keeps its mode."""
    st = os.fstat(fd)
    if (st.st_mode & 0o7777) != SHARED_FILE_MODE and st.st_uid == os.geteuid():
        os.fchmod(fd, SHARED_FILE_MODE)


def ensure_shared_dir(path: Path) -> None:
    """mkdir -p; a directory this call creates is 2770 (setgid, group rwx)."""
    path = Path(path)
    if path.is_dir():
        return
    ensure_shared_dir(path.parent)
    try:
        os.mkdir(str(path), SHARED_DIR_MODE)
    except FileExistsError:
        return
    os.chmod(str(path), SHARED_DIR_MODE)


def write_all(fd: int, data: bytes) -> None:
    """Write every byte of ``data`` (os.write may write fewer; fix r2 S1).

    A call that makes no progress, or any error, raises OSError. The runner
    imports this one helper too.
    """
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if not isinstance(written, int) or written <= 0:
            raise OSError(errno.EIO, "short write")
        view = view[written:]


def append_record(path: Path, data: bytes, mode: int) -> None:
    """Append one newline-terminated record under a lock on the destination."""
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, mode)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            if mode == SHARED_FILE_MODE:
                _share_fd(fd)
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                write_all(fd, b"\n")
                size += 1
            try:
                write_all(fd, data)
                os.fsync(fd)
            except OSError:
                try:
                    os.ftruncate(fd, size)
                except OSError:
                    pass
                raise
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(fd)


def append_audit(path: Path, entry: dict[str, Any]) -> bool:
    """Append a shared mirror line. Return False on an I/O failure."""
    line = {k: entry[k] for k in AUDIT_KEYS if k in entry}
    data = (json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    try:
        ensure_shared_dir(path.parent)
        append_record(path, data, SHARED_FILE_MODE)
    except OSError:
        return False
    return True


_REASON_RE = re.compile(r"^[a-z0-9_]{1,40}(:[A-Za-z0-9._-]{1,40})?$")


def safe_reason(reason: Any) -> str | None:
    """A refusal word for the audit. The part after ':' can echo a client key
    name (extra_arg:<key>); anything that is not a plain token is dropped."""
    if reason is None:
        return None
    text = str(reason)
    if _REASON_RE.fullmatch(text):
        return text
    head = text.split(":", 1)[0]
    return head if re.fullmatch(r"[a-z0-9_]{1,40}", head) else "invalid"


def _audit_refusal(root: Path, body: Any, reason: str, now: float, detail: str | None = None) -> bool:
    """Sidecar-layer refusal. Ids and fixed words only: no free text, no args.

    ``detail`` is a fixed word naming the layer ("php" for a PHP refusal).
    """
    verb = body.get("verb") if isinstance(body, dict) else None
    user = body.get("user") if isinstance(body, dict) else None
    entry = {
        "at": _iso(now),
        "source": "sidecar",
        "user": user if isinstance(user, str) and USER_RE.fullmatch(user) else None,
        "verb": verb if isinstance(verb, str) and _SAFE_WORD.fullmatch(verb) else "invalid",
        "outcome": "refused",
        "reason": safe_reason(reason),
    }
    if detail is not None:
        entry["detail"] = detail
    return append_audit(audit_mirror_path(root), entry)


def record_php_refusal(
    body: Any, commands_dir: str | Path | None = None, now: NowFn | None = None
) -> dict[str, Any]:
    """POST /ops/workboard/refusal: a refusal the PHP layer already sent.

    Three fields are read (verb, user, reason), each through the same token
    patterns as a sidecar refusal; anything else in the body is ignored. A
    forged verb is written as "invalid". Best effort for the caller.
    """
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    clock = (now or time_now)()
    fields = body if isinstance(body, dict) else {}
    reason = fields.get("reason")
    _audit_refusal(
        root,
        {"verb": fields.get("verb"), "user": fields.get("user")},
        reason if isinstance(reason, str) else "invalid",
        clock,
        detail="php",
    )
    return {"ok": True}


def read_audit(limit: Any = 100, commands_dir: str | Path | None = None, mask: Callable[[Any], Any] | None = None) -> dict[str, Any]:
    """GET /ops/workboard/audit. Newest first, bounded tail read, known keys only."""
    try:
        count = int(limit)
    except (TypeError, ValueError):
        return _fail("bad_limit")
    if count < 1 or count > 500:
        return _fail("bad_limit")
    path = audit_mirror_path(commands_dir)
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {"ok": True, "entries": [], "reported": False}
    except OSError:
        return {"ok": False, "error": "unavailable", "http": 503}
    try:
        size = os.fstat(fd).st_size
        os.lseek(fd, max(0, size - AUDIT_READ_BYTES), os.SEEK_SET)
        raw = os.read(fd, AUDIT_READ_BYTES)
    finally:
        os.close(fd)
    lines = raw.decode("utf-8", "replace").splitlines()
    if size > AUDIT_READ_BYTES and lines:
        lines = lines[1:]  # first line may be cut
    entries: list[dict[str, Any]] = []
    for text in reversed(lines):
        try:
            row = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict):
            continue
        clean = {k: row[k] for k in AUDIT_KEYS if k in row}
        if mask is not None:
            clean = mask(clean)
            if not isinstance(clean, dict):
                continue
        entries.append(clean)
        if len(entries) >= count:
            break
    return {"ok": True, "entries": entries, "reported": True}


def _atomic_write(final: Path, payload: dict[str, Any]) -> None:
    """Write JSON via a temp file in <commands>/tmp, then os.replace.

    Mode 0660 by fchmod before the rename, group from the setgid directory,
    O_NOFOLLOW on the temp name (R6a): the runner (vdroners) must read it.
    """
    root = final.parent.parent
    tmp_dir = root / "tmp"
    ensure_shared_dir(tmp_dir)
    ensure_shared_dir(final.parent)
    tmp = tmp_dir / f".{final.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, SHARED_FILE_MODE)
    try:
        os.fchmod(fd, SHARED_FILE_MODE)
        write_all(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, final)


# The runner moves a command pending -> processing -> done, without the
# submit lock, and writes done/ before it removes processing/ (fix r2 S4).
COMMAND_FOLDERS = ("pending", "processing", "done")


def _list_folder(root: Path, folder: str) -> list[Path]:
    """One listing of <root>/<folder>: uuid-named .json entries, sorted."""
    directory = root / folder
    try:
        names = sorted(directory.iterdir())
    except OSError:
        return []
    return [path for path in names if path.suffix == ".json" and UUID_RE.fullmatch(path.stem)]


def _iter_command_payloads(root: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """(path, record) for each command file, listed lazily in movement order.

    Each folder is listed only after the previous one was fully read, so a
    file the runner moves forward during the scan is met again in a later
    listing. A file that vanished between its listing and its read is retried
    once from that folder (that folder and the next ones are listed again).
    A uuid already read is not yielded twice.
    """
    seen: set[str] = set()
    retried: set[tuple[str, str]] = set()
    start = 0
    while start < len(COMMAND_FOLDERS):
        restart: int | None = None
        for index in range(start, len(COMMAND_FOLDERS)):
            folder = COMMAND_FOLDERS[index]
            for path in _list_folder(root, folder):
                if path.stem in seen:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except FileNotFoundError:
                    if (folder, path.stem) not in retried:
                        retried.add((folder, path.stem))
                        restart = index
                        break
                    continue
                except (OSError, UnicodeError):
                    continue
                seen.add(path.stem)
                try:
                    payload = json.loads(text)
                except (ValueError, RecursionError):
                    continue
                if isinstance(payload, dict):
                    yield path, payload
            if restart is not None:
                break
        if restart is None:
            return
        start = restart


def _matching_uuid(root: Path, key: str, now: float) -> str | None:
    """Return the first uuid whose key is still inside its validity window.

    The window ends at requested_at + 10 minutes, not at arrival + 10 minutes.
    A future requested_at stays reserved until that future stamp plus the window.
    """
    for path, payload in _iter_command_payloads(root):
        if payload.get("idempotency_key") != key:
            continue
        stamp = parse_requested_at(payload.get("requested_at"))
        if stamp is None:
            continue
        if now <= stamp + IDEMPOTENCY_WINDOW_S:
            return path.stem
    return None


def _lock_file(root: Path):
    ensure_shared_dir(root)
    fd = os.open(str(root / ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, SHARED_FILE_MODE)
    try:
        _share_fd(fd)
    except OSError:
        pass
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _unlock_file(fd: int) -> None:
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def submit_command(
    body: Any,
    commands_dir: str | Path | None = None,
    now: NowFn | None = None,
    board_loader: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Validate and, on success, atomically write pending/<uuid>.json.

    The same idempotency_key inside the 10 minute window returns the first
    uuid and writes nothing, even if the board has moved since (replay). A
    preview verb is then checked against the current board: a changed fact
    is 409 stale_preview. This function does not run the verb.
    """
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    clock = now or time_now
    checked = validate_request(body, now=clock())
    if not checked.get("ok"):
        _audit_refusal(root, body, str(checked.get("reason")), clock())
        return checked
    record = dict(checked["record"])
    key = record["idempotency_key"]
    with _WRITE_LOCK:
        fd = _lock_file(root)
        try:
            current = clock()
            existing = _matching_uuid(root, key, current)
            if existing is not None:
                return {
                    "ok": True,
                    "uuid": existing,
                    "state": "pending",
                    "idempotent": True,
                }
            if VERBS[record["verb"]].get("preview"):
                board = None
                if board_loader is not None:
                    try:
                        board = board_loader()
                    except Exception:
                        board = None
                stale = check_preview(record, board, current)
                if stale:
                    _audit_refusal(root, record, stale, current)
                    return _fail(stale, http=409)
            command_id = str(uuid.uuid4())
            record["requested_at"] = _iso(current)
            final = root / "pending" / f"{command_id}.json"
            _atomic_write(final, record)
            # Validated ids and enums only; reason/note/confirm text stay out.
            append_audit(
                audit_mirror_path(root),
                {
                    "at": record["requested_at"],
                    "source": "sidecar",
                    "uuid": command_id,
                    "user": record["user"],
                    "verb": record["verb"],
                    "args": record["args"],
                    "outcome": "queued",
                    "preview_hash": record.get("preview_hash"),
                },
            )
        finally:
            _unlock_file(fd)
    return {"ok": True, "uuid": command_id, "state": "pending", "idempotent": False}


def time_now() -> float:
    return datetime.now(timezone.utc).timestamp()


def _safe_uuid(command_id: str) -> str | None:
    if not isinstance(command_id, str):
        return None
    if "/" in command_id or "\\" in command_id or ".." in command_id:
        return None
    if command_id != command_id.strip():
        return None
    if UUID_RE.fullmatch(command_id) is None:
        return None
    return command_id


def _contained(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def command_status(command_id: str, commands_dir: str | Path | None = None) -> dict[str, Any]:
    """Read pending/ or done/. Illegal ids never join a path."""
    safe = _safe_uuid(command_id)
    if safe is None:
        return {"ok": False, "error": "bad_id", "reason": "bad_id", "http": 400}
    root = Path(commands_dir) if commands_dir is not None else commands_dir_from_env()
    try:
        root_real = root.resolve()
    except OSError:
        return {"ok": False, "state": "unknown", "reason": "unavailable", "http": 200}
    # The runner publishes done before removing processing, which may linger.
    for folder, state in (("done", None), ("pending", "pending"), ("processing", "pending")):
        path = root / folder / f"{safe}.json"
        if not _contained(root_real, path):
            return {"ok": False, "error": "bad_id", "reason": "bad_id", "http": 400}
        if not path.is_file():
            continue
        if state == "pending":
            return {"ok": True, "state": "pending", "uuid": safe}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {"ok": False, "state": "refused", "reason": "invalid_result", "uuid": safe}
        if not isinstance(payload, dict):
            return {"ok": False, "state": "refused", "reason": "invalid_result", "uuid": safe}
        finished = payload.get("finished_at")
        if payload.get("state") == "unknown":
            # The runner could not tell whether the side effect happened.
            out = {"ok": True, "state": "unknown", "uuid": safe, "reason": "outcome_unknown"}
            if isinstance(finished, str):
                out["finished_at"] = finished
            return out
        if payload.get("ok") is True:
            out: dict[str, Any] = {"ok": True, "state": "done", "uuid": safe}
            if "result" in payload:
                out["result"] = payload.get("result")
            if isinstance(finished, str):
                out["finished_at"] = finished
            return out
        out = {
            "ok": True,
            "state": "refused",
            "uuid": safe,
            "reason": payload.get("reason") if isinstance(payload.get("reason"), str) else "refused",
        }
        if isinstance(finished, str):
            out["finished_at"] = finished
        return out
    return {"ok": True, "state": "unknown", "uuid": safe}


def handle_post(
    body: Any,
    commands_dir: str | Path | None = None,
    now: NowFn | None = None,
    board_loader: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    return submit_command(body, commands_dir=commands_dir, now=now, board_loader=board_loader)


def handle_preview(query: Any, board: Any, now: float | None = None) -> dict[str, Any]:
    return build_preview(query, board, now=now)


def handle_get(command_id: str, commands_dir: str | Path | None = None) -> dict[str, Any]:
    return command_status(command_id, commands_dir=commands_dir)
