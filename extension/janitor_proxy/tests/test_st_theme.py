import json
import re
import unittest
from pathlib import Path

DIR = Path(__file__).resolve().parents[2] / "sillytavern_theme"
PRESET = DIR / "scene-memory-janitor.json"
CSS = DIR / "janitor-style.css"
VARS = ["--smt-bg", "--smt-panel", "--smt-bubble-bot", "--smt-bubble-user", "--smt-text", "--smt-accent"]
SELECTORS = ["#sheld", "#chat", ".mes", ".mes .avatar", ".mes_text", ".swipe_left", ".swipe_right"]


class StThemeTest(unittest.TestCase):
    def setUp(self):
        self.css = CSS.read_text(encoding="utf-8")
        self.preset = json.loads(PRESET.read_text(encoding="utf-8"))

    def test_preset_fields(self):
        self.assertTrue(self.preset["name"])
        self.assertEqual(self.preset["custom_css"], self.css)

    def test_no_external_url(self):
        for u in re.findall(r"url\(\s*['\"]?([^)'\"]*)", self.css):
            self.assertTrue(u.startswith(("data:", "/", "#")), u)
        self.assertNotRegex(self.css, r"https?://|@import")

    def test_no_brand_string(self):
        self.assertNotIn("janitor", self.css.lower())

    def test_palette_and_selectors(self):
        for v in VARS:
            self.assertRegex(self.css, re.escape(v) + r"\s*:")
        for s in SELECTORS:
            self.assertIn(s, self.css)

    def test_chat_background_not_forced(self):
        self.assertNotIn("!important", self.css)
        self.assertRegex(self.css, r"#chat\s*\{[^}]*background-color:\s*transparent")

    def test_short(self):
        self.assertLess(len(self.css.splitlines()), 150)


if __name__ == "__main__":
    unittest.main()
