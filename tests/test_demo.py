"""Slice C demo checks: self-contained index.html, honest label, controls."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"


class TestDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX.read_text(encoding="utf-8") if INDEX.exists() else ""

    def test_file_exists(self):
        self.assertTrue(INDEX.is_file(), "index.html missing at repo root")

    def test_honest_label_present(self):
        self.assertIn("simulation — illustrative costs", self.html)

    def test_no_external_resources(self):
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        self.assertIsNone(re.search(r'<script[^>]+\bsrc\s*=', self.html, re.I))
        # Only an inline data: favicon link is allowed; no external sheets.
        for href in re.findall(r'<link[^>]+\bhref\s*=\s*"([^"]*)"', self.html, re.I):
            self.assertTrue(href.startswith("data:"), f"external link href: {href}")
        self.assertIsNone(re.search(r'<img\b', self.html, re.I))
        self.assertIsNone(re.search(r'url\(\s*["\']?https?:', self.html, re.I))

    def test_key_control_ids_present(self):
        for cid in ("deposit-btn", "advance-btn", "drill-btn", "chunk-select",
                    "pattern-toggle", "reset-btn", "glacier-canvas",
                    "glacier-cost", "hot-cost", "status-line", "drill-readout",
                    "loading"):
            self.assertIn(f'id="{cid}"', self.html, f"missing control id {cid}")

    def test_access_pattern_options(self):
        for value in ("never", "cold", "warm", "hot", "disaster"):
            self.assertIn(f'value="{value}"', self.html)

    def test_accessibility_hooks(self):
        self.assertIn("prefers-reduced-motion", self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn("keydown", self.html)  # keyboard support

    def test_glacier_story_elements(self):
        lowered = self.html.lower()
        for word in ("firn", "calv", "moraine", "core", "berg"):
            self.assertIn(word, lowered)


if __name__ == "__main__":
    unittest.main()
