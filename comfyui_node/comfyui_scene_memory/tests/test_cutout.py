"""The cut-out: a transparent PNG next to a finished render. rembg is faked, except in the real-model test (it skips
when the two model files are missing). Nothing is downloaded and ComfyUI is not needed.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_cutout.py
"""
import asyncio
import json
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_render_submit_and_models as open_fixes
from PIL import Image, ImageDraw

from smcards import comfy_batch, cutout, recipe_routes

IDENTITY = "ab" * 16
MODELS = Path.home()/".rembg"/"models"


class PickModel(unittest.TestCase):
    def test_pick_model_by_family(self):
        for family in ("Anima", "anima"):
            self.assertEqual(cutout.pick_model({"family": family}), "isnet-anime")
        for recipe in ({"family": "Krea 2"}, {"family": "moss"}, {"family": None}, {}):
            self.assertEqual(cutout.pick_model(recipe), "birefnet-general", recipe)


class CutOut(unittest.TestCase):
    NAME = "Anima/x_00001_.png"

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))
        (self.folder/"Anima").mkdir()
        Image.new("RGB", (64, 96), "white").save(self.folder/self.NAME)
        self.sessions, self.removed, self.fail = [], 0, None

        def new_session(model, *args, **kwargs):
            self.sessions.append(model)
            return object()

        def remove(picture, session=None, **kwargs):
            self.removed += 1
            if self.fail:
                raise self.fail
            return Image.new("RGBA", picture.size, (255, 0, 0, 128))

        rembg = types.ModuleType("rembg")
        rembg.new_session, rembg.remove = new_session, remove
        self.enterContext(mock.patch.dict(sys.modules, {"rembg": rembg}))

    def test_cut_out_writes_rgba_png_next_to_source(self):
        self.assertEqual(cutout.cut_out(self.folder, self.NAME, "isnet-anime"), "Anima/x_00001__cut.png")
        with Image.open(self.folder/"Anima"/"x_00001__cut.png") as picture:
            self.assertEqual((picture.format, picture.mode, picture.size), ("PNG", "RGBA", (64, 96)))
        self.assertEqual(self.sessions, ["isnet-anime"])
        self.assertEqual(sorted(path.name for path in (self.folder/"Anima").iterdir()), ["x_00001_.png", "x_00001__cut.png"])

    def test_cut_out_reuses_existing_file(self):
        first = cutout.cut_out(self.folder, self.NAME, "isnet-anime")
        self.assertEqual(cutout.cut_out(self.folder, self.NAME, "birefnet-general"), first)
        self.assertEqual((self.removed, self.sessions), (1, ["isnet-anime"]))

    def test_a_failed_cut_leaves_no_file_to_reuse(self):
        self.fail = RuntimeError("model broke")
        with self.assertRaisesRegex(RuntimeError, "model broke"):
            cutout.cut_out(self.folder, self.NAME, "isnet-anime")
        self.assertEqual([path.name for path in (self.folder/"Anima").iterdir()], ["x_00001_.png"])
        self.fail = None
        self.assertEqual(cutout.cut_out(self.folder, self.NAME, "isnet-anime"), "Anima/x_00001__cut.png")


class CutoutRoute(unittest.TestCase):
    def call(self, images=("Anima/x_00001_.png",), recipe=None, **patched):
        render = base.FakeRender()
        render.files[str(uuid.UUID(hex=IDENTITY))] = [{"file": name} for name in images]

        class Service(comfy_batch.ComfyBatch):
            def __init__(self, server):
                pass

            async def api(self, path, body=None):
                return await render.api(path)

            outputs = staticmethod(render.outputs)

        class Request:
            match_info = {"identity": IDENTITY}
            query = {}

        handler = open_fixes.handlers()[("post", "/scene-memory/writer/recipes/{identity}/cutout")]
        with mock.patch.object(comfy_batch, "ComfyBatch", Service), \
             mock.patch.object(recipe_routes, "read_recipe", return_value=recipe or {"id": IDENTITY, "family": "Anima"}), \
             mock.patch.object(sys.modules["server"], "PromptServer", mock.Mock()), \
             mock.patch.object(cutout, "cut_out", **patched) as cut:
            return asyncio.run(handler(Request())), cut

    def test_cutout_route_conflict_before_render(self):
        reply, cut = self.call(images=(), return_value="never")
        self.assertEqual((reply.status, json.loads(reply.text)), (409, {"error": "no_image"}))
        cut.assert_not_called()

    def test_cutout_route_returns_the_cut_file_and_the_model(self):
        reply, cut = self.call(return_value="Anima/x_00001__cut.png")
        self.assertEqual((reply.status, json.loads(reply.text)), (200, {"image": "Anima/x_00001__cut.png", "model": "isnet-anime"}))
        cut.assert_called_once_with(Path(base.OUTPUT), "Anima/x_00001_.png", "isnet-anime")

    def test_cutout_route_picks_the_model_by_the_recipes_family(self):
        reply, cut = self.call(recipe={"id": IDENTITY, "family": "Krea 2"}, return_value="Anima/x_00001__cut.png")
        self.assertEqual(json.loads(reply.text)["model"], "birefnet-general")

    def test_a_rembg_failure_is_a_logged_500_with_a_short_text(self):
        with self.assertLogs(cutout.log.name, "ERROR") as logged:
            reply, _ = self.call(side_effect=RuntimeError("onnx failed " + "x" * 500))
        self.assertEqual(reply.status, 500)
        self.assertLessEqual(len(reply.text), 200)
        self.assertIn("onnx failed", reply.text)
        self.assertIn("RuntimeError", "\n".join(logged.output))  # the exception is in the log


@unittest.skipUnless(all((MODELS/name/f"{name}.onnx").is_file() for name in ("isnet-anime", "birefnet-general")),
                     "needs both rembg model files under ~/.rembg/models")
class RealModels(unittest.TestCase):
    def test_real_models_cut_a_simple_picture(self):
        picture = Image.new("RGB", (512, 768), "white")
        ImageDraw.Draw(picture).ellipse((156, 234, 356, 534), fill=(30, 30, 30))
        for model in ("isnet-anime", "birefnet-general"):
            with self.subTest(model):
                folder = Path(tempfile.mkdtemp(dir=base.TEMP))  # one folder per model: an existing cut file is reused
                picture.save(folder/"ellipse.png")
                name = cutout.cut_out(folder, "ellipse.png", model)
                with Image.open(folder/name) as cut:
                    self.assertEqual(cut.mode, "RGBA")
                    alpha = cut.getchannel("A")
                    if model == "isnet-anime":  # an anime-only model: a synthetic ellipse is not its kind of picture
                        self.assertEqual(cut.size, picture.size)
                        low, high = alpha.getextrema()
                        self.assertGreater(high - low, 50)
                        continue
                    self.assertLess(max(alpha.getpixel(corner) for corner in ((0, 0), (511, 0), (0, 767), (511, 767))), 20)
                    self.assertGreater(alpha.getpixel((256, 384)), 200)


if __name__ == "__main__":
    unittest.main()
