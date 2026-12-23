"""The shipped config example holds no secrets and loads once a key is filled in."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proxy

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.json"


class ConfigExample(unittest.TestCase):
    def test_no_secrets_and_loads_when_filled(self):
        cfg = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.assertEqual((cfg["openrouter_key"], cfg["proxy_key"], cfg["comfy_output_dir"]), ("", "", ""))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "config.json")
            path.write_text(json.dumps({**cfg, "openrouter_key": "example"}), encoding="utf-8")
            self.assertTrue(proxy.load_config(path)["proxy_key"])


if __name__ == "__main__":
    unittest.main()
