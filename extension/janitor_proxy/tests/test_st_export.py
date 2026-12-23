"""Offline tests for the SillyTavern export bundle."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from card_files import read_card_bytes
from state import ChatStates
from st_export import (
    assets_for_chat,
    card_from_janitor,
    export_file,
    list_exports,
    load_bundle,
    png_with_card,
    safe_name,
    save_export,
    world_from_book,
)


FIXTURES = Path(__file__).parent / "fixtures"
BEACON_LORE = "Beacon: the staircase opens at sunrise."
COUNCIL_LORE = "Copper Council meets at dusk."


def fixture(name):
    return json.loads((FIXTURES / f"janitor_export_{name}.json").read_text(encoding="utf-8"))


def avatar(image_format):
    output = io.BytesIO()
    with Image.new("RGB", (24, 36), "teal") as image:
        image.save(output, format=image_format)
    return output.getvalue()


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.character = fixture("character")
        self.script = fixture("script")
        self.card = card_from_janitor(self.character, self.script)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "exports"

    def save(self, *, script=None, sprites=(), rooms=()):
        card = card_from_janitor(self.character, script)
        return save_export(
            self.root, self.character["id"], card, self.character,
            script, None, sprites, rooms,
        )

    def test_card_maps_janitor_fields(self):
        data = self.card["data"]
        for destination, source in (
            ("name", "name"), ("description", "description"), ("scenario", "scenario"),
            ("first_mes", "first_message"), ("mes_example", "example_dialogs"),
            ("personality", "personality"), ("creator", "creator_name"),
        ):
            with self.subTest(field=destination):
                self.assertEqual(data[destination], self.character[source])
        self.assertEqual(data["tags"], ["Adventure", "Lighthouse"])
        self.assertEqual(data["alternate_greetings"], self.character["first_messages"][1:])
        self.assertEqual(data["extensions"]["janitor"], {"id": self.character["id"]})
        self.assertEqual(data["extensions"]["avatar"], self.character["avatar"])
        self.assertEqual((self.card["spec"], self.card["spec_version"]), ("chara_card_v2", "2.0"))

    def test_png_round_trip(self):
        png = png_with_card(avatar("WEBP"), self.card)
        self.assertEqual(read_card_bytes(png)["raw"], self.card)
        with Image.open(io.BytesIO(png)) as image:
            self.assertEqual((image.format, image.size), ("PNG", (24, 36)))

    def test_png_from_jpeg_and_none(self):
        for image_bytes, size in ((avatar("JPEG"), (24, 36)), (None, (400, 600))):
            with self.subTest(size=size):
                png = png_with_card(image_bytes, self.card)
                self.assertEqual(read_card_bytes(png)["raw"], self.card)
                with Image.open(io.BytesIO(png)) as image:
                    self.assertEqual((image.format, image.size), ("PNG", size))
                    if image_bytes is None:
                        red, green, blue = image.convert("RGB").getpixel((0, 0))
                        self.assertEqual(red, green)
                        self.assertEqual(green, blue)
                        self.assertTrue(0 < red < 255)

    def test_hidden_definition_exports_only_public_fields(self):
        self.character.update(showdefinition=False, personality="", scenario="", example_dialogs="")
        data = card_from_janitor(self.character, None)["data"]
        self.assertEqual((data["description"], data["personality"], data["scenario"], data["mes_example"]),
                         (self.character["description"], "", "", ""))
        self.assertNotIn("filled_from_chat", self.save())
        self.assertNotIn("character_book", data)
        self.assertNotIn("world", data["extensions"])

    def test_world_from_book_entries(self):
        self.script["script"] = json.dumps(self.script["script"])
        card = card_from_janitor(self.character, self.script)
        entries = world_from_book(card["data"]["character_book"])["entries"]
        self.assertEqual(list(entries), ["0", "1", "2"])
        self.assertEqual([item["key"] for item in entries.values()],
                         [["harbor"], ["tide clock", "tide"], ["fog signal"]])
        self.assertEqual(entries["0"], {
            "uid": 0, "key": ["harbor"], "keysecondary": [], "comment": "Harbor",
            "content": "The harbor is sheltered by a stone breakwater.",
            "constant": False, "selective": True, "order": 0, "position": 0, "disable": False,
        })
        self.assertEqual(entries["1"]["comment"], "The tide clock")
        self.assertEqual(entries["2"]["content"], "Two short blasts mark the entrance in heavy fog.")
        self.assertTrue(entries["2"]["constant"])

    def test_malformed_script_is_reported(self):
        for script in ({"script": "{"}, {"entries": []}, {"script": [1]}):
            with self.subTest(script=script), self.assertRaises(ValueError):
                card_from_janitor(self.character, script)

    def test_book_links_world_name(self):
        data = self.card["data"]
        self.assertEqual(data["extensions"]["world"], self.character["name"])
        self.assertEqual(data["character_book"]["name"], self.character["name"])
        self.assertEqual([entry["insertion_order"] for entry in data["character_book"]["entries"]], [0, 1, 2])

    def test_same_name_exports_use_distinct_world_names(self):
        first_script = {"script": [{"content": BEACON_LORE}]}
        second_script = {"script": [{"content": COUNCIL_LORE}]}
        self.character["name"] = "Mara"
        first = self.save(script=first_script)
        self.character["id"] = "b1234567-0d06-4eba-a55e-e9ea515432ef"
        second = self.save(script=second_script)
        self.assertNotEqual(first["files"][1]["name"], second["files"][1]["name"])

        for bundle, content in ((first, BEACON_LORE), (second, COUNCIL_LORE)):
            with self.subTest(export_id=bundle["id"]):
                card_png = export_file(self.root, bundle["id"], 0).read_bytes()
                data = read_card_bytes(card_png)["raw"]["data"]
                world_name = Path(bundle["files"][1]["name"]).stem
                self.assertEqual(data["extensions"]["world"], world_name)
                world = json.loads(export_file(self.root, bundle["id"], 1).read_text(encoding="utf-8"))
                self.assertEqual(world["entries"]["0"]["content"], content)

    def test_safe_name_windows_illegal(self):
        self.assertEqual(safe_name("Maya: The Fox? 🦊"), "Maya The Fox")
        self.assertEqual(safe_name(" 🦊:? "), "character")
        self.assertEqual(safe_name("Ágata-2_keeps the light"), "Ágata-2_keeps the light")
        self.assertNotEqual(safe_name("CON").upper(), "CON")
        self.assertEqual(len(safe_name("M" * 50)), 40)

    def test_save_list_load_round_trip(self):
        asset = self.root.parent / "source.png"
        asset.write_bytes(avatar("PNG"))
        bundle = self.save(script=self.script, sprites=[("happy", asset)], rooms=[("harbor", asset)])
        export_id = bundle["id"]
        folder = self.root / export_id
        self.assertEqual(export_id, "Mara The Lighthouse Keeper-6445c43b")
        self.assertEqual(bundle["name"], self.character["name"])
        self.assertTrue(bundle["lorebook"])
        self.assertEqual(load_bundle(self.root, export_id), bundle)
        self.assertEqual(list_exports(self.root), [bundle])
        self.assertEqual((folder / "creator_page.html").read_text(encoding="utf-8"),
                         self.character["description"])
        files = bundle["files"]
        self.assertEqual([item["kind"] for item in files], ["card", "lorebook", "sprite", "background"])
        self.assertEqual(files[0], {"kind": "card", "name": "card.png", "label": None})
        saved_card = read_card_bytes(export_file(self.root, export_id, 0).read_bytes())["raw"]
        self.assertEqual(saved_card["data"]["extensions"].pop("world"), Path(files[1]["name"]).stem)
        self.card["data"]["extensions"].pop("world")
        self.assertEqual(saved_card, self.card)
        self.assertIn("entries", json.loads(export_file(self.root, export_id, 1).read_text(encoding="utf-8")))
        self.assertEqual(files[2]["label"], "happy")
        self.assertEqual(files[3]["name"], "Mara The Lighthouse Keeper - harbor.png")
        for i in (2, 3):
            self.assertEqual(export_file(self.root, export_id, i).read_bytes(), asset.read_bytes())

        self.character["id"] = "b1234567-0d06-4eba-a55e-e9ea515432ef"
        self.character["name"] = "Bundle"
        later = self.save(script=self.script)
        self.assertEqual(list_exports(self.root), [later, bundle])
        self.assertIn("entries", json.loads(export_file(self.root, later["id"], 1).read_text(encoding="utf-8")))

    def test_study_bundle_keeps_raw_payloads_and_separate_assets(self):
        asset = self.root.parent / "source.png"
        asset.write_bytes(avatar("PNG"))
        bundle = self.save(script=self.script, sprites=[("happy", asset)], rooms=[("harbor", asset)])
        folder = self.root / bundle["id"]
        self.assertTrue((folder / "raw.json").is_file())
        self.assertEqual(json.loads((folder / "raw.json").read_text(encoding="utf-8")), self.character)
        self.assertEqual(json.loads((folder / "script.json").read_text(encoding="utf-8")), self.script)
        self.assertEqual(export_file(self.root, bundle["id"], 1), folder / "lorebook.json")
        self.assertEqual(export_file(self.root, bundle["id"], 2).parent, folder / "sprites")
        self.assertEqual(export_file(self.root, bundle["id"], 3).parent, folder / "backgrounds")

    def test_deleted_assets_omit_only_missing_files(self):
        asset = self.root.parent / "source.png"
        asset.write_bytes(avatar("PNG"))
        missing = asset.with_name("deleted.png")
        try:
            bundle = self.save(sprites=[("sad", missing), ("happy", asset)], rooms=[("harbor", missing)])
        except FileNotFoundError as error:
            self.fail(f"A deleted asset aborted the export: {error}")
        self.assertEqual([file["kind"] for file in bundle["files"]], ["card", "sprite"])
        self.assertEqual(bundle["files"][1]["label"], "happy")
        self.assertEqual(export_file(self.root, bundle["id"], 1).read_bytes(), asset.read_bytes())
        self.assertEqual(len(bundle["notices"]), 2)
        self.assertIn("sad", bundle["notices"][0])
        self.assertIn("harbor", bundle["notices"][1])

    def test_reexport_rejects_a_stale_download_revision(self):
        first = self.save(script=self.script)
        asset = self.root.parent / "source.png"
        asset.write_bytes(avatar("PNG"))
        second = self.save(sprites=[("happy", asset)])
        self.assertNotEqual(first.get("revision"), second.get("revision"))
        self.assertIsNone(export_file(self.root, first["id"], 1, revision=first["revision"]))
        current = export_file(self.root, second["id"], 1, revision=second["revision"])
        self.assertEqual(current.read_bytes(), asset.read_bytes())

    def test_reexport_overwrites(self):
        first = self.save(script=self.script)
        first_world = export_file(self.root, first["id"], 1)
        self.character["description"] = "<p>Mara has relit the lamp.</p>"
        second = self.save()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(list_exports(self.root), [second])
        self.assertFalse(second["lorebook"])
        self.assertFalse(first_world.exists())
        self.assertEqual((first_world.parent / "creator_page.html").read_bytes(),
                         self.character["description"].encode("utf-8"))

    def test_same_name_and_short_id_keeps_both_exports_and_worlds(self):
        self.character.update(name="Mara", id="6445c43b-7b61-40d9-a7c2-17d061042fe8")
        script = {"script": [{"content": "The lighthouse opens at dawn."}]}
        first = self.save(script=script)
        self.character["id"] = "6445c43b-0d06-4eba-a55e-e9ea515432ef"
        script = {"script": [{"content": "The bookstore opens at noon."}]}
        second = self.save(script=script)
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotEqual(first["files"][1]["name"], second["files"][1]["name"])
        for bundle, lore in ((first, "The lighthouse opens at dawn."), (second, "The bookstore opens at noon.")):
            world = json.loads(export_file(self.root, bundle["id"], 1).read_text(encoding="utf-8"))
            self.assertEqual(world["entries"]["0"]["content"], lore)

    def test_export_file_out_of_range(self):
        bundle = self.save()
        self.assertIsNone(export_file(self.root, bundle["id"], -1))
        self.assertIsNone(export_file(self.root, bundle["id"], len(bundle["files"])))
        self.assertIsNone(export_file(self.root, "missing", 0))
        self.assertIsNone(load_bundle(self.root, "missing"))

    def test_corrupt_bundle_skipped(self):
        valid = self.save()
        broken = self.root / "broken"
        broken.mkdir()
        for content in ("{invalid", "[]", "{}"):
            (broken / "bundle.json").write_text(content, encoding="utf-8")
            self.assertEqual(list_exports(self.root), [valid])
            self.assertIsNone(load_bundle(self.root, "broken"))

    def test_assets_for_chat_matches_card_name(self):
        states = ChatStates("")
        states.set_sprite("chat", "Mara", "coat", "", "vn/mara.png")
        states.set_face("chat", "Mara", "coat", "happy", "vn/mara_happy.png")
        states.set_sprite("chat", "Iris", "coat", "", "vn/iris.png")
        states.set_face("chat", "Iris", "coat", "happy", "vn/iris_happy.png")
        states.set_face("chat", "Iris", "coat", "sad", "vn/iris_sad.png")
        states.set_room("chat", "Chart Room", "vn/chart.png", "")
        states.set_room("other", "Harbor", "vn/other.png", "")
        self.assertEqual(assets_for_chat(states, "chat", "MARA: The Lighthouse Keeper?"), (
            [("happy", Path("vn/mara_happy.png"))], [("chart room", Path("vn/chart.png"))],
        ))

    def test_assets_for_chat_fallback_most_faces(self):
        states = ChatStates("")
        states.set_sprite("chat", "Mara", None, "", "vn/mara.png")
        states.set_face("chat", "Mara", None, "happy", "vn/mara_happy.png")
        states.set_sprite("chat", "Iris", None, "", "vn/iris.png")
        states.set_face("chat", "Iris", None, "happy", "vn/iris_happy.png")
        states.set_face("chat", "Iris", None, "sad", "vn/iris_sad.png")
        self.assertEqual(assets_for_chat(states, "chat", "Jun"), (
            [("happy", Path("vn/iris_happy.png")), ("sad", Path("vn/iris_sad.png"))], [],
        ))
        self.assertEqual(assets_for_chat(states, "unknown", "Jun"), ([], []))
