"""The roleplay package contains the complete unpacked Janitor viewer."""
import json
import re
import unittest
import zipfile
from html.parser import HTMLParser

from test_package import PROJECT, ZIP, build


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if (tag, key) in {("script", "src"), ("link", "href")}:
                self.paths.append(value)


class ExtensionDistribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    def test_archive_matches_unpacked_extension_and_resolves_references(self):
        folder = PROJECT / "janitor_extension"
        unpacked = {p.relative_to(folder).as_posix() for p in folder.rglob("*")
                    if p.is_file() and all(not part.startswith(".") for part in p.relative_to(folder).parts)}
        with zipfile.ZipFile(ZIP) as archive:
            self.assertFalse(any(name.startswith("userscripts/") for name in archive.namelist()))
            shipped = {name.removeprefix("janitor_extension/"): name for name in archive.namelist()
                       if name.startswith("janitor_extension/")}
            self.assertEqual(set(shipped), unpacked)
            for path, entry in shipped.items():
                self.assertEqual(archive.read(entry), (folder / path).read_bytes(), path)

            manifest = json.loads(archive.read(shipped["manifest.json"]))
            references = [manifest["background"]["service_worker"]]
            references.extend(js for script in manifest["content_scripts"] for js in script["js"])
            references.extend(path for entry in manifest["web_accessible_resources"] for path in entry["resources"])
            page = References()
            page.feed(archive.read(shipped["frame.html"]).decode("utf-8"))
            references.extend(page.paths)
            css = archive.read(shipped["hub.css"]).decode("utf-8")
            references.extend(re.findall(r"""url\(['"]?(fonts/[^)'"]+)""", css))
            references.extend(("icons.svg", "fonts/LICENSE_DEJAVU"))
            self.assertLessEqual(set(references), set(shipped))

    def test_setup_and_readme_point_to_the_unpacked_viewer(self):
        with zipfile.ZipFile(ZIP) as archive:
            setup = archive.read("addon/setup.js").decode("utf-8")
            readme = archive.read("README.md").decode("utf-8")
        self.assertIn("Janitor browser extension", setup)
        self.assertIn("Card-capture userscript", setup)
        self.assertIn("Load unpacked", readme)
        self.assertIn("`janitor_extension/`", readme)
