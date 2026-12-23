"""Roleplay-PC package: build is repeatable, has the listed files, holds no private value.

    python -m unittest discover -s extension/janitor_proxy/tests -p test_package.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ZIP = PROJECT / "dist" / "scene-memory-roleplay-pc.zip"
FOLDER = PROJECT / "dist" / "REALVN Scene"
EXPECT = {
    "README.md", "Install REALVN Scene.cmd", "install_sillytavern.ps1",
    "addon/manifest.json", "addon/index.js", "addon/adapter.js", "addon/setup.js", "addon/scene_core.js", "addon/style.css",
    "theme/scene-memory-janitor.json", "theme/janitor-style.css",
    "janitor_extension/manifest.json", "janitor_extension/worker.js", "janitor_extension/platform.js",
    "janitor_extension/viewer.js", "janitor_extension/library.js", "janitor_extension/frame.html",
    "janitor_extension/frame.js", "janitor_extension/transport.js", "janitor_extension/bridge.js",
    "janitor_extension/window.js", "janitor_extension/panels.js", "janitor_extension/hub.css",
    "janitor_extension/icons.svg", "janitor_extension/fonts/DejaVuSerif.ttf",
    "janitor_extension/fonts/DejaVuSansMono.ttf", "janitor_extension/fonts/LICENSE_DEJAVU",
}
SYNTHETIC_KEYS = {"PROXY_KEY": "test-only-proxy-key", "OPENROUTER_API_KEY": "test-only-openrouter-key"}


def build():
    subprocess.run([sys.executable, str(PROJECT / "scene_core" / "build_package.py")],
                   check=True, capture_output=True, env={**os.environ, **SYNTHETIC_KEYS})
    return ZIP.read_bytes()


class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = build()
        cls.second = build()
        with zipfile.ZipFile(ZIP) as z:
            cls.names = set(z.namelist())
            cls.files = {n: z.read(n).decode("utf-8") for n in cls.names if not n.endswith(".ttf")}

    def test_build_twice_same_zip(self):
        self.assertEqual(self.first, self.second)

    def test_listed_files(self):
        self.assertEqual(self.names, EXPECT)

    def test_no_private_values(self):
        text = "\n".join(self.files.values())
        for key in SYNTHETIC_KEYS.values():
            self.assertNotIn(key, text)
        self.assertNotRegex(text, r"sk-or-v1-[A-Fa-f0-9]{32,}")
        hosts = set(re.findall(r"[A-Za-z0-9-]+\.ts\.net\b", text))
        self.assertEqual(hosts - {"name.ts.net"}, set())  # name.ts.net is the placeholder in prompts and README

    def test_ps1_only_official_hosts(self):
        hosts = set(re.findall(r"https?://([^/\s\"')]+)", self.files["install_sillytavern.ps1"]))
        self.assertEqual(hosts, {"github.com", "nodejs.org"})

    def test_folder_holds_exactly_the_listed_files(self):
        got = {p.relative_to(FOLDER).as_posix(): p.read_bytes() for p in FOLDER.rglob("*") if p.is_file()}
        with zipfile.ZipFile(ZIP) as z:
            self.assertEqual(got, {n: z.read(n) for n in z.namelist()})
        self.assertEqual(set(got), EXPECT)  # so: no config.json, key file, chats, characters, captures or tests

    def test_build_removes_stale_files_from_the_folder(self):
        stale = FOLDER / "addon" / "config.json"
        stale.write_text("{}", encoding="utf-8")
        build()
        self.assertFalse(stale.exists())

    def test_new_name_and_version(self):
        ext = json.loads(self.files["janitor_extension/manifest.json"])
        addon = json.loads(self.files["addon/manifest.json"])
        self.assertEqual((ext["name"], ext["version"]), ("REALVN Scene extension", "0.13.1"))
        self.assertEqual((addon["display_name"], addon["version"]), ("REALVN Scene extension", "0.13.1"))

    def test_old_name_only_where_it_means_the_old_script_or_the_node(self):
        for name, text in self.files.items():
            left = re.sub(r"old Scene Memory|Scene Memory node", "", text)
            self.assertNotRegex(left, r"(?i)scene memory", name)


@unittest.skipUnless(os.name == "nt", "Windows installer")
class Installer(unittest.TestCase):
    """Runs the real script against temporary folders only."""

    @classmethod
    def setUpClass(cls):
        build()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "a folder with spaces"
        self.package = self.root / "REALVN Scene"
        shutil.copytree(FOLDER, self.package)
        self.profile = self.root / "profile"
        self.profile.mkdir()
        self.ext = self.profile / "Documents" / "REALVN Scene" / "janitor_extension"
        self.st = self.root / "Silly Tavern"
        (self.st / "node_modules").mkdir(parents=True)
        (self.st / "server.js").write_text("", encoding="utf-8")
        self.addon = self.st / "public" / "scripts" / "extensions" / "third-party" / "scene-memory"

    def run_installer(self, st=None, answers="n\nn\n"):
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.package / "install_sillytavern.ps1"),
             "-ExtensionDir", str(self.ext), "-StDir", str(st or self.st), "-NoBrowser"],
            input=answers, capture_output=True, text=True, timeout=90, env={**os.environ, "USERPROFILE": str(self.profile)})

    def same_as_package(self, part, target):
        for src in (self.package / part).rglob("*"):
            if src.is_file():
                self.assertEqual((target / src.relative_to(self.package / part)).read_bytes(), src.read_bytes(), src.name)

    def leftovers(self):
        return [p.name for p in self.root.rglob("*") if p.suffix in (".new", ".old")]

    def test_first_install(self):
        r = self.run_installer()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.same_as_package("janitor_extension", self.ext)
        self.same_as_package("addon", self.addon)
        self.assertIn("Load unpacked", r.stdout)
        self.assertIn(str(self.ext), r.stdout)
        self.assertTrue((self.st / "Start SillyTavern.cmd").exists())
        self.assertEqual(self.leftovers(), [])

    def test_second_install_updates_and_keeps_the_users_files(self):
        self.run_installer()
        (self.ext / "viewer.js").write_text("OLD", encoding="utf-8")
        mine = [self.ext / "my notes.txt", self.addon / "mine.json", self.st / "config.yaml", self.st / "Start SillyTavern.cmd",
                self.st / "data" / "chats" / "one.jsonl"]
        for path in mine:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("MINE", encoding="utf-8")
        r = self.run_installer()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.same_as_package("janitor_extension", self.ext)
        for path in mine:
            self.assertEqual(path.read_text(encoding="utf-8"), "MINE", path.name)
        self.assertIn("Reload", r.stdout)
        self.assertEqual(self.leftovers(), [])

    def test_no_sillytavern_is_said_and_the_extension_still_installs(self):
        missing = self.root / "nowhere"
        r = self.run_installer(st=missing)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.same_as_package("janitor_extension", self.ext)
        self.assertIn("SillyTavern was not found", r.stdout)
        self.assertIn("Not installed", r.stdout)
        self.assertFalse(missing.exists())

    def test_copy_that_fails_halfway_keeps_the_old_version(self):
        self.run_installer()
        files = [p for p in self.ext.rglob("*") if p.is_file()]
        for path in files:
            path.write_bytes(b"OLD " + path.name.encode())
        with open(self.ext / "viewer.js", "rb"):  # held open: Windows refuses to replace it
            r = self.run_installer()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for path in files:
            self.assertEqual(path.read_bytes(), b"OLD " + path.name.encode(), path.name)
        self.assertIn("old version", r.stdout)
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
