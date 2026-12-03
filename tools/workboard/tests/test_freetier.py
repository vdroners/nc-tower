#!/usr/bin/env python3
"""
Unit tests for tools/workboard/freetier.py
Run from repo root: python3 -m unittest tools/workboard/tests/test_freetier.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

# Add tools/workboard to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import freetier
from freetier import _fallback_line, build_freetier, grade_summary, lane_row

PT = ZoneInfo("America/Los_Angeles") if ZoneInfo else timezone.utc
NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=PT).timestamp()

TOP_KEYS = [
    "generated_at",
    "or_remaining",
    "or_limit",
    "or_floor",
    "paid_slots",
    "paid_max",
    "paused",
    "cooldowns",
    "lanes",
    "catalog",
    "escalations",
    "holds",
    "digest",
]
LANE_KEYS = {
    "id",
    "model",
    "provider",
    "family",
    "trial",
    "enabled",
    "status",
    "job",
    "kind",
    "day_used",
    "day_cap",
    "built",
    "failed",
    "gate_pass",
    "gate_fix",
}


def _lane(lane_id, **extra):
    row = {
        "lane": lane_id,
        "model": "nvidia/example",
        "provider": "nvidia",
        "family": "nemotron",
    }
    row.update(extra)
    return row


def _cfg(*lanes, floor=None):
    providers = {}
    if floor is not None:
        providers["openrouter"] = {"daily_floor": floor}
    return {"lanes": list(lanes), "providers": providers}


def _by_id(out):
    return {row["id"]: row for row in out["lanes"]}


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _strings(value)


class TestFreetier(unittest.TestCase):
    def test_idle_lane(self):
        out = build_freetier(
            _cfg(_lane("kimi")),
            {"jobs": []},
            {},
            {"remaining": 808, "limit": 1000},
            {"kimi": 0},
            [],
            {},
            None,
            now=NOW,
        )
        self.assertEqual(list(out), TOP_KEYS)
        self.assertEqual(
            out["generated_at"],
            datetime.fromtimestamp(NOW, PT).isoformat(timespec="seconds"),
        )
        self.assertRegex(out["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        self.assertEqual(out["or_remaining"], 808)
        self.assertEqual(out["or_limit"], 1000)
        self.assertEqual(out["or_floor"], 100)
        self.assertIsNone(out["paid_slots"])
        self.assertEqual(out["paid_max"], 3)
        self.assertIs(out["paused"], False)
        self.assertEqual(out["cooldowns"], [])
        self.assertIsNone(out["digest"])
        row = out["lanes"][0]
        self.assertEqual(set(row), LANE_KEYS)
        self.assertEqual(row["id"], "kimi")
        self.assertEqual(row["status"], "idle")
        self.assertIsNone(row["job"])
        self.assertIsNone(row["kind"])
        self.assertIs(row["enabled"], True)
        self.assertIs(row["trial"], False)
        self.assertEqual(row["day_used"], 0)
        self.assertIsNone(row["day_cap"])
        self.assertEqual(row["built"], 0)
        self.assertEqual(row["failed"], 0)
        self.assertEqual(row["gate_pass"], 0)
        self.assertEqual(row["gate_fix"], 0)
        direct = lane_row(_lane("kimi"), day_used=0)
        self.assertEqual(direct["status"], "idle")
        self.assertIsNone(direct["job"])

    def test_building_versus_reviewing(self):
        out = build_freetier(
            _cfg(
                _lane("kimi"),
                _lane("glm", provider="nvidia", family="glm"),
                _lane("step", provider="nvidia", family="step", trial=True),
                _lane("quiet"),
            ),
            {
                "jobs": [
                    {"id": "build-one", "state": "building", "run": {"lane": "kimi", "kind": "build"}},
                    {"id": "build-two", "state": "building", "run": {"lane": "kimi", "kind": "build"}},
                    {"id": "gate-one", "state": "gating", "run": {"lane": "glm", "kind": "gate"}},
                    {"id": "step-build", "state": "building", "run": {"lane": "step", "kind": "build"}},
                    {"id": "step-gate", "state": "gating", "run": {"lane": "step", "kind": "gate"}},
                    {"id": "paid-job", "state": "paid_running", "run": {"lane": None, "kind": "paid"}},
                ]
            },
            {},
            {},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        rows = _by_id(out)
        self.assertEqual(rows["kimi"]["status"], "building")
        self.assertEqual(rows["kimi"]["job"], "build-one")
        self.assertEqual(rows["kimi"]["kind"], "build")
        self.assertEqual(rows["glm"]["status"], "reviewing")
        self.assertEqual(rows["glm"]["job"], "gate-one")
        self.assertEqual(rows["glm"]["kind"], "gate")
        # A lane may build and review at once. Gate is the first status match.
        self.assertEqual(rows["step"]["status"], "reviewing")
        self.assertEqual(rows["step"]["job"], "step-gate")
        self.assertEqual(rows["step"]["kind"], "gate")
        self.assertIs(rows["step"]["trial"], True)
        self.assertEqual(rows["quiet"]["status"], "idle")
        self.assertIsNone(rows["quiet"]["job"])
        self.assertEqual(out["escalations"], [{"id": "paid-job", "state": "paid_running"}])

    def test_disabled_beats_later_status_rules(self):
        out = build_freetier(
            _cfg(_lane("kimi", enabled=False, max_jobs_per_day=1)),
            {"jobs": [{"id": "still-running", "state": "gating", "run": {"lane": "kimi", "kind": "gate"}}]},
            {"nvidia": NOW + 500},
            {},
            {"kimi": 5},
            [],
            {},
            None,
            now=NOW,
        )
        row = out["lanes"][0]
        self.assertEqual(row["status"], "disabled")
        self.assertIs(row["enabled"], False)
        self.assertEqual(row["job"], "still-running")
        self.assertEqual(row["kind"], "gate")
        self.assertEqual(out["cooldowns"], [{"id": "nvidia", "remaining_s": 500}])

    def test_provider_cooldown_skips_expired(self):
        out = build_freetier(
            _cfg(
                _lane("kimi", provider="nvidia"),
                _lane("groq-qwen", provider="groq", family="qwen", model="groq/qwen/qwen3.8-27b"),
                _lane("gemma", provider="gemini", family="gemini", model="gemini/gemini-4-hydrogen"),
            ),
            {"jobs": []},
            {
                "nvidia": NOW + 240.9,
                "groq": NOW + 10.2,
                "openrouter": NOW - 5,
                "gemini": "not-a-stamp",
            },
            {},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        rows = _by_id(out)
        self.assertEqual(rows["kimi"]["status"], "cooldown")
        self.assertEqual(rows["groq-qwen"]["status"], "cooldown")
        self.assertEqual(rows["gemma"]["status"], "idle")
        self.assertEqual(
            out["cooldowns"],
            [
                {"id": "groq", "remaining_s": 10},
                {"id": "nvidia", "remaining_s": 240},
            ],
        )

    def test_day_capped_uses_pacific_today(self):
        # 2026-12-01 07:30 UTC is still 2026-11-30 in Pacific time.
        now = datetime(2026, 12, 1, 7, 30, tzinfo=timezone.utc).timestamp()
        out = build_freetier(
            _cfg(
                _lane("gemhydro", provider="gemini", family="gemini", max_jobs_per_day=3),
                _lane("quiet", max_jobs_per_day=3),
                _lane("open-lane"),
            ),
            {"jobs": [{"id": "over-cap", "state": "building", "run": {"lane": "gemhydro", "kind": "build"}}]},
            {},
            {},
            {
                "2026-11-29": {"gemhydro": 9, "quiet": 9},
                "2026-11-30": {"gemhydro": 3},
                "2026-12-01": {"gemhydro": 1, "quiet": 1},
            },
            [],
            {},
            None,
            now=now,
        )
        rows = _by_id(out)
        self.assertEqual(rows["gemhydro"]["day_used"], 3)
        self.assertEqual(rows["gemhydro"]["day_cap"], 3)
        self.assertEqual(rows["gemhydro"]["status"], "day-capped")
        self.assertEqual(rows["gemhydro"]["job"], "over-cap")
        self.assertEqual(rows["gemhydro"]["kind"], "build")
        self.assertEqual(rows["quiet"]["day_used"], 0)
        self.assertEqual(rows["quiet"]["status"], "idle")
        self.assertEqual(rows["open-lane"]["day_used"], 0)
        self.assertIsNone(rows["open-lane"]["day_cap"])
        self.assertEqual(rows["open-lane"]["status"], "idle")

        flat = build_freetier(
            _cfg(_lane("gemhydro", provider="gemini", max_jobs_per_day=3)),
            {"jobs": [{"id": "under", "state": "building", "run": {"lane": "gemhydro", "kind": "build"}}]},
            {},
            {},
            {"gemhydro": 1},
            [],
            {},
            None,
            now=now,
        )
        self.assertEqual(flat["lanes"][0]["day_used"], 1)
        self.assertEqual(flat["lanes"][0]["status"], "building")

        yesterday_only = build_freetier(
            _cfg(_lane("gemhydro", max_jobs_per_day=3)),
            {"jobs": []},
            {},
            {},
            {"2026-11-29": {"gemhydro": 9}},
            [],
            {},
            None,
            now=now,
        )
        self.assertEqual(yesterday_only["lanes"][0]["day_used"], 0)
        self.assertEqual(yesterday_only["lanes"][0]["status"], "idle")

    def test_grade_totals(self):
        rows = [
            {"lane": "kimi", "step": "build", "outcome": "built"},
            {"lane": "kimi", "step": "build", "outcome": "built"},
            {"lane": "kimi", "step": "build", "outcome": "failed"},
            {"lane": "kimi", "step": "build", "outcome": "tests_failed"},
            {"lane": "kimi", "step": "build", "outcome": "no_commits"},
            {"lane": "kimi", "step": "build", "outcome": "provider_wait"},
            {"lane": "kimi", "step": "build", "outcome": "blocked_input"},
            {"lane": "kimi", "step": "gate", "outcome": "PASS"},
            {"lane": "kimi", "step": "gate", "outcome": "PASS WITH NOTES"},
            {"lane": "kimi", "step": "gate", "outcome": " FIX NEEDED "},
            {"lane": "kimi", "step": "gate", "outcome": "pass"},
            {"lane": "kimi", "step": "merge", "outcome": "built"},
            {"lane": "glm", "step": "build", "outcome": "built"},
            "not-a-row",
            {"lane": "kimi", "step": "build"},
        ]
        summary = grade_summary(rows, "kimi")
        self.assertEqual(summary, {"built": 2, "failed": 3, "gate_pass": 2, "gate_fix": 1})
        self.assertEqual(grade_summary(rows, "glm"), {"built": 1, "failed": 0, "gate_pass": 0, "gate_fix": 0})
        self.assertEqual(grade_summary(None, "kimi")["built"], 0)

        out = build_freetier(
            _cfg(_lane("kimi"), _lane("glm")),
            {"jobs": []},
            {},
            {},
            None,
            rows,
            {},
            None,
            now=NOW,
        )
        by_id = _by_id(out)
        self.assertEqual(by_id["kimi"]["built"], 2)
        self.assertEqual(by_id["kimi"]["failed"], 3)
        self.assertEqual(by_id["kimi"]["gate_pass"], 2)
        self.assertEqual(by_id["kimi"]["gate_fix"], 1)
        self.assertIsNone(by_id["kimi"]["day_used"])
        self.assertEqual(by_id["glm"]["built"], 1)

    def test_escalations_and_holds(self):
        out = build_freetier(
            _cfg(_lane("kimi")),
            {
                "jobs": [
                    {"id": "wait-1", "state": "paid_wait"},
                    {"id": "run-1", "state": "paid_running", "run": {"kind": "paid", "lane": None}},
                    {"id": "hold-1", "state": "hold_ready"},
                    {"id": "hold-2", "state": "hold_ready"},
                    {"id": "ordinary", "state": "pending"},
                    {"id": "done", "state": "merged"},
                    {"state": "paid_wait"},
                    "nope",
                ]
            },
            {},
            {},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        self.assertEqual(
            out["escalations"],
            [
                {"id": "wait-1", "state": "paid_wait"},
                {"id": "run-1", "state": "paid_running"},
            ],
        )
        self.assertEqual(
            out["holds"],
            [
                {"id": "hold-1", "state": "hold_ready"},
                {"id": "hold-2", "state": "hold_ready"},
            ],
        )
        self.assertEqual(_by_id(out)["kimi"]["status"], "idle")

    def test_rebase_and_alfred_are_holds_and_paid_wait_stays(self):
        out = build_freetier(
            _cfg(_lane("kimi")),
            {
                "jobs": [
                    {"id": "wait-1", "state": "paid_wait"},
                    {"id": "run-1", "state": "paid_running"},
                    {"id": "hold-1", "state": "hold_ready"},
                    {"id": "rebase-1", "state": "needs_rebase", "branch": "feat/rebase-1", "base": "main"},
                    {"id": "alfred-1", "state": "needs_alfred"},
                    {"id": "ordinary", "state": "pending"},
                    {"id": "done", "state": "merged"},
                ]
            },
            {},
            {},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        self.assertEqual(
            out["escalations"],
            [
                {"id": "wait-1", "state": "paid_wait"},
                {"id": "run-1", "state": "paid_running"},
            ],
        )
        self.assertEqual(
            out["holds"],
            [
                {"id": "hold-1", "state": "hold_ready"},
                {"id": "rebase-1", "state": "needs_rebase"},
                {"id": "alfred-1", "state": "needs_alfred"},
            ],
        )

    def test_on_default_branch_clears_hold_in_the_view_only(self):
        root = tempfile.mkdtemp(prefix="ft-hold-")
        try:
            self._git(root, "init", "-b", "main")
            self._git(root, "config", "user.email", "test@example.com")
            self._git(root, "config", "user.name", "Test")
            with open(os.path.join(root, "readme.txt"), "w", encoding="utf-8") as handle:
                handle.write("landed\n")
            self._git(root, "add", "readme.txt")
            self._git(root, "commit", "-m", "landed")
            self._git(root, "branch", "feat/already")
            self._git(root, "checkout", "-b", "feat/still-out")
            with open(os.path.join(root, "readme.txt"), "w", encoding="utf-8") as handle:
                handle.write("still out\n")
            self._git(root, "add", "readme.txt")
            self._git(root, "commit", "-m", "still out")
            out = build_freetier(
                _cfg(),
                {
                    "jobs": [
                        {
                            "id": "landed",
                            "state": "needs_rebase",
                            "repo": root,
                            "branch": "feat/already",
                            "base": "main",
                        },
                        {
                            "id": "still-out",
                            "state": "needs_alfred",
                            "repo": root,
                            "branch": "feat/still-out",
                            "base": "main",
                        },
                        {
                            "id": "wait-1",
                            "state": "paid_wait",
                            "repo": root,
                            "branch": "feat/already",
                            "base": "main",
                        },
                        {
                            "id": "no-repo",
                            "state": "needs_rebase",
                            "repo": os.path.join(root, "missing"),
                            "branch": "feat/already",
                            "base": "main",
                        },
                    ]
                },
                {},
                {},
                {},
                [],
                {},
                None,
                now=NOW,
            )
        finally:
            shutil.rmtree(root)
        self.assertEqual(out["escalations"], [{"id": "wait-1", "state": "paid_wait"}])
        self.assertEqual(
            out["holds"],
            [
                {"id": "still-out", "state": "needs_alfred"},
                {"id": "no-repo", "state": "needs_rebase"},
            ],
        )
        blob = json.dumps(out)
        self.assertNotIn("landed", blob)

    def test_branch_on_default_pins_safe_directory_to_the_worktree(self):
        root = tempfile.mkdtemp(prefix="ft-safe-")
        link = root + "-link"
        try:
            os.symlink(root, link)
            self._git(root, "init", "-b", "main")
            self._git(root, "config", "user.email", "test@example.com")
            self._git(root, "config", "user.name", "Test")
            with open(os.path.join(root, "readme.txt"), "w", encoding="utf-8") as handle:
                handle.write("landed\n")
            self._git(root, "add", "readme.txt")
            self._git(root, "commit", "-m", "landed")
            self._git(root, "branch", "feat/already")
            seen = []
            real_run = freetier.subprocess.run

            def spy(argv, **kwargs):
                seen.append(list(argv))
                return real_run(argv, **kwargs)

            freetier.subprocess.run = spy
            try:
                for source in (root, link):
                    self.assertTrue(freetier._branch_on_default({
                        "repo": source,
                        "branch": "feat/already",
                        "base": "main",
                    }))
            finally:
                freetier.subprocess.run = real_run
            self.assertEqual(len(seen), 2)
            for argv, source in zip(seen, (root, link)):
                resolved = os.path.realpath(source)
                self.assertEqual(argv[:3], ["git", "-c", "safe.directory=" + resolved])
                self.assertNotIn("safe.directory=*", argv)
                self.assertEqual(argv[argv.index("-C") + 1], resolved)
                env = {
                    "PATH": "/usr/local/bin:/usr/bin:/bin",
                    "GIT_TERMINAL_PROMPT": "0",
                    "HOME": os.environ.get("HOME", ""),
                    "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1",
                }
                done = subprocess.run(
                    argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    timeout=2,
                    check=False,
                    env=env,
                )
                self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        finally:
            if os.path.islink(link):
                os.unlink(link)
            shutil.rmtree(root)

    def _git(self, root, *args):
        subprocess.run(
            ["git", "-C", root, *args],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def test_digest_line_is_scrubbed_and_capped(self):
        long_line = "merged " * 40
        out = build_freetier(
            _cfg(),
            {"jobs": []},
            {},
            {},
            {},
            [],
            {},
            {"at": "2026-11-30T12:00:00-08:00", "line": long_line},
            now=NOW,
        )
        self.assertIsInstance(out["digest"], dict)
        self.assertEqual(out["digest"]["at"], "2026-11-30T12:00:00-08:00")
        self.assertLessEqual(len(out["digest"]["line"]), 140)
        self.assertGreater(len(long_line), 140)
        self.assertTrue(out["digest"]["line"].startswith("merged "))
        self.assertTrue(out["digest"]["line"].endswith("\u2026"))
        self.assertNotEqual(out["digest"]["line"], long_line.strip())

        dropped = build_freetier(
            _cfg(),
            {"jobs": []},
            {},
            {},
            {},
            [],
            {},
            {"at": "2026-11-30T12:00:00-08:00", "line": "see the password in this line"},
            now=NOW,
        )
        self.assertEqual(dropped["digest"], {"at": "2026-11-30T12:00:00-08:00", "line": None})

    def test_planted_secrets_do_not_appear_raw(self):
        out = build_freetier(
            _cfg(
                _lane("kimi"),
                _lane("glm"),
                _lane("step"),
            ),
            {
                "jobs": [
                    {"id": "sk-aaaa", "state": "building", "run": {"lane": "kimi", "kind": "build"}},
                    {"id": "job-sk-aaaa", "state": "gating", "run": {"lane": "glm", "kind": "gate"}},
                    {"id": "has-password-id", "state": "paid_wait"},
                    {"id": "x-password-y", "state": "building", "run": {"lane": "step", "kind": "build"}},
                    {"id": "clean-hold", "state": "hold_ready"},
                ]
            },
            {},
            {},
            {},
            [],
            {
                "at": "2026-11-30 11:00:00",
                "added": ["sk-aaaa", {"lane": "flint"}, {"model": "has-password-model"}],
                "dead": ["plain-dead"],
                "proposed": ["password"],
            },
            {"at": "2026-11-30T12:00:00-08:00", "line": "see sk-aaaa in the digest"},
            now=NOW,
        )
        blob = json.dumps(out)
        self.assertNotIn("sk-aaaa", blob)
        self.assertNotIn("password", blob.lower())
        rows = _by_id(out)
        self.assertEqual(rows["kimi"]["job"], "[MASKED]")
        self.assertEqual(rows["kimi"]["status"], "building")
        self.assertEqual(rows["glm"]["job"], "job-[MASKED]")
        self.assertEqual(rows["glm"]["status"], "reviewing")
        self.assertEqual(rows["step"]["status"], "building")
        self.assertIsNone(rows["step"]["job"])
        self.assertEqual(out["escalations"], [])
        self.assertEqual(out["holds"], [{"id": "clean-hold", "state": "hold_ready"}])
        self.assertEqual(out["digest"]["line"], "see [MASKED] in the digest")
        self.assertIn("flint", out["catalog"]["new"])
        self.assertNotIn("sk-aaaa", out["catalog"]["new"])
        self.assertEqual(out["catalog"]["proposed"], [])
        for text in _strings(out):
            self.assertNotIn("sk-aaaa", text)
            self.assertNotIn("password", text.lower())

    def test_catalog_lists_and_age(self):
        out = build_freetier(
            _cfg(),
            {},
            {},
            {},
            {},
            [],
            {
                "at": "2026-11-30 11:00:00",
                "new": [],
                "added": [
                    {"lane": "flint", "model": "openrouter/recursive/flint-v1.0:free"},
                    "gemma",
                ],
                "dead": [{"model": "old-model"}, {"lane": "gone", "model": "unused"}],
                "disabled": ["ernie"],
                "proposed": [{"lane": "", "model": "proposed-model"}, "plain"],
            },
            None,
            now=NOW,
        )
        catalog = out["catalog"]
        self.assertEqual(set(catalog), {"age_s", "new", "dead", "disabled", "proposed"})
        self.assertEqual(catalog["age_s"], 3600)
        self.assertEqual(catalog["new"], ["flint", "gemma"])
        self.assertEqual(catalog["dead"], ["old-model", "gone"])
        self.assertEqual(catalog["disabled"], ["ernie"])
        self.assertEqual(catalog["proposed"], ["proposed-model", "plain"])

        preferred = build_freetier(
            _cfg(),
            {},
            {},
            {},
            {},
            [],
            {"at": "yesterday", "new": ["from-new"], "added": ["from-added"]},
            None,
            now=NOW,
        )
        self.assertEqual(preferred["catalog"]["new"], ["from-new"])
        self.assertIsNone(preferred["catalog"]["age_s"])

        future = build_freetier(
            _cfg(),
            {},
            {},
            {},
            {},
            [],
            {"at": "2026-11-30T13:00:00-08:00"},
            None,
            now=NOW,
        )
        self.assertEqual(future["catalog"]["age_s"], 0)

    def test_or_quota_and_floor(self):
        custom = build_freetier(
            _cfg(floor=80),
            {},
            {},
            {"remaining": 12, "limit": "1000"},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        self.assertEqual(custom["or_remaining"], 12)
        self.assertEqual(custom["or_limit"], 1000)
        self.assertEqual(custom["or_floor"], 80)

        junk = build_freetier(
            {"providers": {"openrouter": {"daily_floor": None}}},
            {},
            {},
            {"remaining": True, "limit": "many"},
            {},
            [],
            {},
            None,
            now=NOW,
        )
        self.assertIsNone(junk["or_remaining"])
        self.assertIsNone(junk["or_limit"])
        self.assertEqual(junk["or_floor"], 100)

    def test_missing_and_garbage_inputs_do_not_raise(self):
        empty = build_freetier(None, None, None, None, None, None, None, None, now=NOW)
        self.assertEqual(list(empty), TOP_KEYS)
        self.assertEqual(empty["lanes"], [])
        self.assertEqual(empty["cooldowns"], [])
        self.assertEqual(empty["escalations"], [])
        self.assertEqual(empty["holds"], [])
        self.assertIsNone(empty["digest"])
        self.assertEqual(empty["catalog"]["new"], [])
        self.assertIsNone(empty["catalog"]["age_s"])
        self.assertEqual(empty["or_floor"], 100)
        self.assertIsNone(empty["paid_slots"])
        self.assertIsNone(empty["paused"])

        garbage = build_freetier(
            "lanes",
            5,
            ["nope"],
            "quota",
            "day",
            {"not": "rows"},
            ["catalog"],
            "digest",
            now=NOW,
        )
        self.assertEqual(garbage["lanes"], [])
        self.assertIsNone(garbage["digest"])
        self.assertEqual(garbage["or_floor"], 100)

        live = build_freetier(None, None, None, None, None, None, None, None)
        self.assertRegex(live["generated_at"], r"T")
        self.assertRegex(live["generated_at"], r"[+-]\d{2}:\d{2}$")

    def test_fallback_scrub_is_whole_word_and_capped(self):
        self.assertIsNone(_fallback_line("see the password now"))
        self.assertIsNone(_fallback_line("a token b"))
        self.assertEqual(_fallback_line("tokenizer stays"), "tokenizer stays")
        self.assertEqual(_fallback_line("secretive note"), "secretive note")
        long_line = _fallback_line("ab " * 100)
        self.assertEqual(len(long_line), 140)
        self.assertTrue(long_line.endswith("\u2026"))

    def test_sk_leak_left_boundary(self):
        """_SK_LEAK must not match mid-word; task-1234 etc. survive, sk-aaaa still masked."""
        # This test runs on the primary path where scrub.py is importable.
        # Build a minimal freetier object with lane/job/catalog/digest strings
        # that contain the problematic patterns.
        out = build_freetier(
            _cfg(
                _lane("kimi"),
                _lane("glm"),
                _lane("step"),
            ),
            {
                "jobs": [
                    {"id": "task-1234", "state": "building", "run": {"lane": "kimi", "kind": "build"}},
                    {"id": "wb-mask-1234", "state": "gating", "run": {"lane": "glm", "kind": "gate"}},
                    {"id": "desk-clerk-1", "state": "hold_ready"},
                    {"id": "sk-aaaa", "state": "building", "run": {"lane": "step", "kind": "build"}},
                    {"id": "job-sk-aaaa", "state": "paid_wait"},
                ]
            },
            {},
            {},
            {},
            [],
            {
                "at": "2026-11-30 11:00:00",
                "added": ["task-1234", "wb-mask-1234", "desk-clerk-1", "sk-aaaa", "job-sk-aaaa"],
            },
            {"at": "2026-11-30T12:00:00-08:00", "line": "see task-1234 and sk-aaaa in digest"},
            now=NOW,
        )
        blob = json.dumps(out)
        # Mid-word sk- must NOT be masked
        self.assertIn("task-1234", blob)
        self.assertIn("wb-mask-1234", blob)
        self.assertIn("desk-clerk-1", blob)
        # Short sk- keys must still be masked
        self.assertNotIn("sk-aaaa", blob)
        self.assertIn("[MASKED]", blob)
        rows = _by_id(out)
        self.assertEqual(rows["kimi"]["job"], "task-1234")
        self.assertEqual(rows["glm"]["job"], "wb-mask-1234")
        self.assertEqual(rows["step"]["job"], "[MASKED]")
        self.assertEqual(out["escalations"], [{"id": "job-[MASKED]", "state": "paid_wait"}])
        self.assertEqual(out["holds"], [{"id": "desk-clerk-1", "state": "hold_ready"}])
        self.assertEqual(out["digest"]["line"], "see task-1234 and [MASKED] in digest")
        self.assertIn("task-1234", out["catalog"]["new"])
        self.assertIn("wb-mask-1234", out["catalog"]["new"])
        self.assertIn("desk-clerk-1", out["catalog"]["new"])
        self.assertNotIn("sk-aaaa", out["catalog"]["new"])
        self.assertIn("[MASKED]", out["catalog"]["new"])


if __name__ == "__main__":
    unittest.main()