"""Docs-vs-source regression for docs/CAPABILITY_MATRIX.md.

The capability matrix is the review surface for host authority. These tests pin
the documented stock defaults to the fallbacks shipped in sidecar/app.py and
keep installation-specific examples clearly labelled. Docs-only change: nothing
here imports or mutates sidecar behaviour.
"""

from pathlib import Path
import re
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
MATRIX = REPO_ROOT / "docs" / "CAPABILITY_MATRIX.md"


def matrix_text() -> str:
    return MATRIX.read_text(encoding="utf-8")


def source_text() -> str:
    return (REPO_ROOT / "sidecar" / "app.py").read_text(encoding="utf-8")


def shipped_default(source: str, name: str) -> str:
    """Default literal of `<NAME> = _csv_env(...)` in sidecar/app.py.

    The first quoted string is the env-var name, the second is the default.
    Comments may sit anywhere inside the call, so they are stripped first.
    """
    call = re.search(rf"^{name} = _csv_env\(", source, re.M)
    if call is None:
        raise AssertionError(f"{name} = _csv_env(...) not found in sidecar/app.py")
    tail = source[call.end():]
    close = tail.index("\n)")
    literals = re.findall(r'"([^"]*)"', re.sub(r"#[^\n]*", "", tail[:close]))
    if len(literals) < 2:
        raise AssertionError(f"{name} default not found in sidecar/app.py")
    return literals[1]


class CapabilityMatrixDefaultsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = matrix_text()
        cls.src = source_text()

    def test_matrix_is_dated(self):
        self.assertRegex(self.doc, r"(?im)^Last verified: \d{4}-\d{2}-\d{2}\b")

    def test_matrix_links_policy_implementation(self):
        self.assertIn("sidecar/app.py", self.doc)

    def test_stock_container_allow_is_empty(self):
        self.assertEqual(shipped_default(self.src, "CONTAINER_ALLOW"), "")
        allow = self._section("Stock container allow / deny (default)")
        self.assertIn("empty", allow)
        self.assertIn("NC_TOWER_CONTAINER_ALLOW", allow)

    def test_documented_deny_matches_shipped_fallback(self):
        deny = shipped_default(self.src, "CONTAINER_DENY")
        self.assertEqual(
            deny,
            "nc_tower_sidecar,cloud_*,portainer,wg-easy,talk_*",
        )
        section = self._section("Stock container allow / deny (default)")
        self.assertIn(deny, section)
        # The shipped deny list must not gain lab-only entries.
        self.assertNotIn("openclaw", deny)

    def test_compose_and_systemd_defaults_are_empty(self):
        for name in ("COMPOSE_FILES", "SYSTEMD_ALLOW"):
            self.assertEqual(shipped_default(self.src, name), "")
        pins = self._section("Pinned Compose files")
        self.assertIn("empty", pins)
        self.assertIn("disables", pins)

    def test_installation_specific_examples_are_marked(self):
        examples = self._section("Lab example (installation-specific, not a default)")
        self.assertIn("gcs_*", examples)
        self.assertIn("mavlink_gateway", examples)
        self.assertIn("openclaw", examples)
        self.assertIn("lab", examples.lower())

    def _section(self, heading: str) -> str:
        """Body of the first `### <heading>` block, up to the next heading."""
        pattern = rf"(?ms)^### {re.escape(heading)}\s*$\n(.*?)(?=^### |\Z)"
        match = re.search(pattern, self.doc)
        self.assertIsNotNone(match, f"missing section: {heading}")
        return match.group(1)


if __name__ == "__main__":
    unittest.main()