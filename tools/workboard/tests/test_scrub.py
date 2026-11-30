#!/usr/bin/env python3
"""
Unit tests for tools/workboard/scrub.py
Run from repo root: python3 -m unittest tools.workboard.tests.test_scrub
"""

import sys
import os
import unittest

# Add tools/workboard to path so we can import scrub
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import scrub


class TestScrubLine(unittest.TestCase):
    """Tests for scrub_line function."""

    def test_non_str_returns_none(self):
        """Non-str inputs (None, int, bytes) return None."""
        self.assertIsNone(scrub.scrub_line(None))
        self.assertIsNone(scrub.scrub_line(5))
        self.assertIsNone(scrub.scrub_line(b"x"))
        self.assertIsNone(scrub.scrub_line(3.14))
        self.assertIsNone(scrub.scrub_line([]))

    def test_drop_words_case_insensitive(self):
        """Each drop word in mixed case causes entire line to be dropped (None)."""
        drop_cases = [
            "Using TOKEN from env",
            "generic-api-key js/app.js:2",
            "My PASSWORD is hidden",
            "Check the SECRET value",
            "APIKEY found in config",
            "Authorization header present",
            "token in lowercase",
            "ApIKey mixed case",
        ]
        for case in drop_cases:
            with self.subTest(case=case):
                self.assertIsNone(scrub.scrub_line(case), f"Should drop: {case}")

    def test_mask_patterns_preserve_rest(self):
        """Each mask pattern with FAKE value is masked, rest of line kept."""
        test_cases = [
            # OpenAI key
            ("Calling sk-FAKEFAKEFAKEFAKE1234 now", "Calling [MASKED] now"),
            # xAI key
            ("Using xai-FAKEFAKEFAKE123 key", "Using [MASKED] key"),
            # GitHub token (ghp_)
            ("Push with ghp_FAKEFAKEFAKE123", "Push with [MASKED]"),
            # GitHub token (gho_)
            ("Push with gho_FAKEFAKEFAKE123", "Push with [MASKED]"),
            # Google API key
            ("Key AIzaFAKEFAKEFAKEFAKEFAKE123 used", "Key [MASKED] used"),
            # NVIDIA API key
            ("Call nvapi-FAKEFAKE1234 now", "Call [MASKED] now"),
            # Bearer token (uppercase)
            ("Auth: Bearer FAKEFAKEFAKE123", "Auth: [MASKED]"),
            # Bearer token (lowercase)
            ("auth: bearer FAKEFAKE123", "auth: [MASKED]"),
            # URL userinfo
            ("Fetch https://user:pass@example.test/path", "Fetch https://[MASKED]@example.test/path"),
            ("Fetch http://u:p@host.com/x", "Fetch http://[MASKED]@host.com/x"),
        ]
        for input_text, expected in test_cases:
            with self.subTest(input=input_text):
                result = scrub.scrub_line(input_text)
                self.assertEqual(result, expected, f"Input: {input_text}")

    def test_opaque_runs_masked(self):
        """Long opaque runs are masked per rules 8a, 8b, 8c."""
        # 8a: 33-char lowercase hex run (hex/base64 without separators)
        hex33 = "a" * 33
        self.assertEqual(
            scrub.scrub_line(f"Hash {hex33} end"),
            "Hash [MASKED] end"
        )
        
        # 8b: 40-char base64 with / and +
        b64_40 = "A" * 20 + "/" * 10 + "+" * 10  # 40 chars with / and +
        self.assertEqual(
            scrub.scrub_line(f"Data {b64_40} end"),
            "Data [MASKED] end"
        )
        
        # 8b with padding
        b64_padded = "A" * 38 + "=="  # 40 chars with padding
        self.assertEqual(
            scrub.scrub_line(f"Data {b64_padded} end"),
            "Data [MASKED] end"
        )
        
        # 8c: 34-char base64url with uppercase, digit, - and _ -> masked
        # Counted: 26 letters + 6 digits + '-' + '_' = 34
        b64url_mixed = "AbCdEfGhIjKlMnOpQrStUvWxYz012345-_"
        self.assertEqual(len(b64url_mixed), 34)
        self.assertEqual(
            scrub.scrub_line(f"Value {b64url_mixed} end"),
            "Value [MASKED] end"
        )

    def test_kept_unmasked_survive(self):
        """These patterns must survive unmasked."""
        keep_cases = [
            # Short git hash (7-12 lowercase hex)
            "Commit 2e28ceb6a done",
            "Commit abcdef123456 done",
            # Lowercase kebab job name (any length)
            "Job revc1-composer-w5-signed-checklist-amend-void started",
            # File path
            "Editing apps/nc_gcs/src/components/PreflightChecklist.vue",
            # Model ID
            "Model nvidia/nvidia/nemotron-3-ultra-550b-a55b loaded",
            # ISO time
            "Time 2026-11-29T13:45:00-08:00 recorded",
        ]
        for case in keep_cases:
            with self.subTest(case=case):
                result = scrub.scrub_line(case)
                self.assertEqual(result, case, f"Should survive unchanged: {case}")

    def test_base64url_lowercase_only_survives(self):
        """Lowercase-only base64url (kebab job names) must NOT be masked."""
        # Long lowercase with hyphens/underscores but NO uppercase, NO digit
        long_kebab = "revc1-composer-w5-signed-checklist-amend-void-extra-long-part"
        self.assertEqual(
            scrub.scrub_line(f"Job {long_kebab} running"),
            f"Job {long_kebab} running"
        )
        
        # Has uppercase but no digit -> survives
        upper_no_digit = "AbCdEfGhIjKlMnOpQrStUvWxYz_abcdefghijklmnop"
        self.assertEqual(
            scrub.scrub_line(f"Value {upper_no_digit}"),
            f"Value {upper_no_digit}"
        )
        
        # Has digit but no uppercase -> 8a masks the alphanumeric prefix (36 chars),
        # leaving the trailing -_ (Finding 2: - and _ no longer block 8a)
        digit_no_upper = "abcdefghijklmnopqrstuvwxyz0123456789-_"
        self.assertEqual(
            scrub.scrub_line(f"Value {digit_no_upper}"),
            "Value [MASKED]-_"
        )

    def test_newlines_tabs_collapse(self):
        """Newlines, tabs, carriage returns collapse to single space and strip."""
        cases = [
            ("line1\nline2", "line1 line2"),
            ("line1\tline2", "line1 line2"),
            ("line1\rline2", "line1 line2"),
            ("  \n  start \t middle \r end  \n  ", "start middle end"),
            ("a\n\n\nb", "a b"),
        ]
        for input_text, expected in cases:
            with self.subTest(input=repr(input_text)):
                self.assertEqual(scrub.scrub_line(input_text), expected)

    def test_newline_split_secrets_masked(self):
        """Secrets split by newlines are fully masked after collapse (Finding 7)."""
        # sk- key split across newline
        self.assertEqual(
            scrub.scrub_line("Calling sk-FAKEFAKE\nFAKEFAKE1234 now"),
            "Calling [MASKED] now"
        )
        # Shorter first part
        self.assertEqual(
            scrub.scrub_line("Calling sk-FAKE\nFAKEFAKE1234 now"),
            "Calling [MASKED] now"
        )
        # Bearer token with newline (already worked via \s+)
        self.assertEqual(
            scrub.scrub_line("Bearer\nFAKEFAKE123"),
            "[MASKED]"
        )
        # Opaque runs split by newline stay unmasked if each side < 32
        hash_split = "Hash " + "a" * 20 + "\n" + "b" * 20
        self.assertEqual(
            scrub.scrub_line(hash_split),
            "Hash " + "a" * 20 + " " + "b" * 20
        )

    def test_cap_truncation(self):
        """Cap truncation works correctly."""
        # 300-char plain line (with spaces, no 32+ runs) -> exactly 140 chars ending in …
        long_line = "x " * 150  # 300 chars with spaces
        result = scrub.scrub_line(long_line, cap=140)
        self.assertEqual(len(result), 140)
        self.assertTrue(result.endswith('…'))
        self.assertEqual(result, "x " * 69 + "x…")  # 139 chars + …
        
        # cap=20 honoured
        result20 = scrub.scrub_line("x " * 20, cap=20)  # 40 chars with spaces
        self.assertEqual(len(result20), 20)
        self.assertTrue(result20.endswith('…'))
        self.assertEqual(result20, "x " * 9 + "x…")  # 19 chars + …
        
        # Exactly 140 chars unchanged (plain text with punctuation, no 32+ runs, no trailing space)
        exact_140 = "abcd." * 28  # 140 chars exactly (5*28=140), dots break alphanumeric runs
        result_exact = scrub.scrub_line(exact_140, cap=140)
        self.assertEqual(result_exact, exact_140)
        self.assertEqual(len(result_exact), 140)
        self.assertFalse(result_exact.endswith('…'))

    def test_scrub_lines_drops_none_keeps_order(self):
        """scrub_lines drops None results and keeps order."""
        input_lines = [
            "keep this",
            None,  # non-str -> None
            "Using TOKEN here",  # drop word -> None
            "also keep this",
            42,  # non-str -> None
            "final line",
        ]
        result = scrub.scrub_lines(input_lines)
        self.assertEqual(result, ["keep this", "also keep this", "final line"])

    def test_overlapping_opaque_unions(self):
        """Overlapping opaque spans merge into one [MASKED] union."""
        merged = scrub.scrub_line(
            "revc1-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/abcdefghijabcdefghij"
        )
        self.assertEqual(merged, "[MASKED]")
        self.assertNotIn("/abcdef", merged)

        self.assertEqual(
            scrub.scrub_line("Data =" + "A" * 32 + "/" + "B" * 20 + " end"),
            "Data [MASKED] end",
        )
        self.assertEqual(
            scrub.scrub_line(
                "Data Ab1" + "C" * 27 + "-" + "D" * 20 + "/" + "E" * 20 + " end"
            ),
            "Data [MASKED] end",
        )
        self.assertEqual(
            scrub.scrub_line("pre-" + "a" * 32 + "-post"),
            "pre-[MASKED]-post",
        )

        keep_cases = [
            "apps/nc_gcs/src/components/PreflightChecklist.vue",
            "src/components/preflightchecklistpanel/overview",
            "revc1-composer-w5-signed-checklist-amend-void Run 2",
            "2e28ceb6a",
            "nvidia/nvidia/nemotron-3-ultra-550b-a55b",
        ]
        for case in keep_cases:
            with self.subTest(case=case):
                self.assertEqual(scrub.scrub_line(case), case)

    def test_folded_url_userinfo(self):
        """Folded userinfo and passwords containing '@' are fully masked."""
        expected = "https://[MASKED]@files.example/x"
        folded = [
            "https://user:wonderland\n@files.example/x",
            "https://user:wonder\nland@files.example/x",
            "https://user:wonderland@\nfiles.example/x",
        ]
        for raw in folded:
            with self.subTest(raw=raw):
                result = scrub.scrub_line(raw)
                self.assertEqual(result, expected)
                self.assertNotIn("wonder", result)
                self.assertNotIn("land", result)

        at_pw = scrub.scrub_line("https://user:p@ss@host/x")
        self.assertEqual(at_pw, "https://[MASKED]@host/x")
        self.assertNotIn("ss@host", at_pw)

        self.assertEqual(
            scrub.scrub_line("https://u:p@s3.amazonaws.com/bucket"),
            "https://[MASKED]@s3.amazonaws.com/bucket",
        )
        self.assertEqual(
            scrub.scrub_line("https://u:p@one.example/a https://u:q@two.example/b"),
            "https://[MASKED]@one.example/a https://[MASKED]@two.example/b",
        )
        self.assertEqual(
            scrub.scrub_line("https://alice@files.example/a"),
            "https://[MASKED]@files.example/a",
        )
        self.assertEqual(
            scrub.scrub_line("see https://example.test/x now"),
            "see https://example.test/x now",
        )

    def test_split_key_chunks(self):
        """A key split over several lines is masked; an ordinary word stays."""
        self.assertEqual(
            scrub.scrub_line("Calling sk-FAKEFAKE\nFAKEFAKE\nFAKE1234 now"),
            "Calling [MASKED] now",
        )
        self.assertEqual(
            scrub.scrub_line("Bearer FAKEFAKE\nFAKE1234"),
            "[MASKED]",
        )
        self.assertEqual(
            scrub.scrub_line("Calling sk-FAKEFAKE please now"),
            "Calling [MASKED] please now",
        )

    def test_module_constants_exist(self):
        """DROP_WORDS constant exists with correct values."""
        self.assertEqual(scrub.DROP_WORDS, (
            "generic-api-key", "secret", "password", "token", "apikey", "authorization"
        ))

    def test_fix_round3_short_prefix_and_tails(self):
        """Fix round 3: short-prefix folded keys and key-prefix tails.
        
        A key prefix (sk-, xai-, gh[po]_, AIza, nvapi-) at a word boundary
        starts a secret no matter how short the first chunk is. The prefix
        plus all directly joined key-class chars are masked. Then each
        following space-separated chunk (4+ key-class chars with digit/upper)
        is absorbed.
        """
        # 1. Short prefix folded across newline
        self.assertEqual(
            scrub.scrub_line("Calling sk-ABC\nDEFGHIJKLMNOP now"),
            "Calling [MASKED] now"
        )
        self.assertEqual(
            scrub.scrub_line("x sk-AB\nCDEFGHIJKLMNOPQRS y"),
            "x [MASKED] y"
        )
        
        # 2. Key prefix joined to more secret text by / or +
        self.assertEqual(
            scrub.scrub_line("sk-FAKE/" + "B" * 20),
            "[MASKED]"
        )
        self.assertEqual(
            scrub.scrub_line("sk-FAKE+QWERTYUIOPASDFGHJKLZ"),
            "[MASKED]"
        )
        
        # 3. Other prefixes with tails
        self.assertEqual(
            scrub.scrub_line("AIza" + "A" * 20 + "/" + "B" * 20),
            "[MASKED]"
        )
        self.assertEqual(
            scrub.scrub_line("ghp_FAKEFAKE/" + "C" * 16),
            "[MASKED]"
        )
        self.assertEqual(
            scrub.scrub_line("xai-FAKE\nFAKEFAKE1234"),
            "[MASKED]"
        )
        self.assertEqual(
            scrub.scrub_line("nvapi-AB\nCDEFGHIJKL12"),
            "[MASKED]"
        )

    def test_fix_round3_word_boundary(self):
        """Fix round 3: prefixes inside words (kebab-case) are not keys."""
        self.assertEqual(
            scrub.scrub_line("task-sk-board and risk-assessment"),
            "task-sk-board and risk-assessment"
        )
        self.assertEqual(
            scrub.scrub_line("Calling sk-FAKEFAKE please now"),
            "Calling [MASKED] please now"
        )


if __name__ == '__main__':
    unittest.main()