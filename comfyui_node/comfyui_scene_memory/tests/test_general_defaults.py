"""Shipped defaults are for a general audience and keep the adults-only rules. Reads source; no ComfyUI."""
import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEXUAL = re.compile(r"\b(?:sexy|seductive|lingerie|panties|nude|naked|cleavage|thighs?|uncensored|abliterated)\b", re.I)


def source(file, name):
    text = (ROOT/file).read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name:
            return ast.literal_eval(node.value)
    raise KeyError(name)


class GeneralDefaults(unittest.TestCase):
    def test_pilot_prompts_are_safe_adults(self):
        prompts = source("card_pipeline.py", "PROMPTS")
        self.assertEqual(len(prompts), 3)
        for prompt in prompts:
            self.assertIsNone(SEXUAL.search(prompt), prompt)
            for tag in ("score_9", "safe", "1girl", "solo", "adult woman", "mature female"):
                self.assertIn(tag, prompt)

    def test_writer_examples_are_safe_adults(self):
        text = source("__init__.py", "ANIMA_EXAMPLES")
        self.assertIsNone(SEXUAL.search(text))
        prompts = [line for line in text.splitlines() if line.startswith("prompt: ")]
        self.assertEqual(len(prompts), 4)
        for line in prompts:
            self.assertTrue(line.startswith("prompt: safe, "), line)
            self.assertIn("adult woman, mature female", line)

    def test_the_adult_scene_rule_is_short_and_adults_only(self):
        rule = source("__init__.py", "SEX_NUDITY")
        self.assertIn("clearly an adult", rule)
        self.assertIn("Do not add anything the request does not state", rule)
        self.assertNotRegex(rule, r"nude|nipples|pussy|naked")

    def test_shipped_text_has_no_sexual_defaults_or_uncensored_models(self):
        for file in [*ROOT.glob("*.workflow.json"), *ROOT.glob("example_workflows/*.json")]:
            self.assertIsNone(SEXUAL.search(file.read_text(encoding="utf-8")), file.name)
        for file in [*ROOT.glob("*.py"), *ROOT.glob("*.html")]:
            self.assertNotRegex(file.read_text(encoding="utf-8"), "(?i)uncensored|abliterated", file.name)

    def test_changed_profiles_are_marked_not_validated(self):
        for name in ("anima-full", "krea-full", "moss-full"):
            value = json.loads((ROOT/f"{name}.profile.json").read_text(encoding="utf-8"))
            self.assertEqual(value["smoke_prompt_id"], "")
            self.assertIn("Not validated", value["strengths_evidence"])


if __name__ == "__main__":
    unittest.main()
