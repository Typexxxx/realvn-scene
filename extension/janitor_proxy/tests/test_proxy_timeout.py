import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proxy


class ComfyTimeout(unittest.TestCase):
    def test_writer_make_uses_writer_timeout_s(self):
        self.assertEqual(proxy.comfy_timeout({}, "/scene-memory/writer/make"), 300)
        self.assertEqual(proxy.comfy_timeout({"writer_timeout_s": 450}, "/scene-memory/writer/make"), 450)

    def test_other_calls_keep_120(self):
        self.assertEqual(proxy.comfy_timeout({"writer_timeout_s": 450}, "/scene-memory/writer/recipes/1/render"), 120)


if __name__ == "__main__":
    unittest.main()
