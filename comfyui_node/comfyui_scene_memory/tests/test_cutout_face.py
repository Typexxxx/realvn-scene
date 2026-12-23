"""The cut-out route with ?expression=: cuts the finished face image of that expression. rembg is faked; no ComfyUI.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_cutout_face.py
"""
import asyncio
import json
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_render_submit_and_models as open_fixes

from smcards import comfy_batch, cutout, recipe_routes

IDENTITY = "ab" * 16
FACE_ID = str(uuid.UUID(hex="cd" * 16))
SCENE = "Anima/x_00001_.png"
FACE = "Anima/face_00001_.png"


class CutoutFace(unittest.TestCase):
    def call(self, query, face_images=(FACE,)):
        render = base.FakeRender()
        render.files[str(uuid.UUID(hex=IDENTITY))] = [{"file": SCENE}]
        render.files[FACE_ID] = [{"file": name} for name in face_images]

        class Service(comfy_batch.ComfyBatch):
            def __init__(self, server):
                pass

            async def api(self, path, body=None):
                return await render.api(path)

            outputs = staticmethod(render.outputs)

        class Request:
            match_info = {"identity": IDENTITY}

        Request.query = query
        handler = open_fixes.handlers()[("post", "/scene-memory/writer/recipes/{identity}/cutout")]
        with mock.patch.object(comfy_batch, "ComfyBatch", Service), \
             mock.patch.object(recipe_routes, "read_recipe", return_value={"id": IDENTITY, "family": "Anima"}), \
             mock.patch.object(recipe_routes, "_face_id", mock.AsyncMock(return_value=FACE_ID)) as face_id, \
             mock.patch.object(sys.modules["server"], "PromptServer", mock.Mock()), \
             mock.patch.object(cutout, "cut_out", return_value="Anima/face_00001__cut.png") as cut:
            return asyncio.run(handler(Request())), cut, face_id

    def test_cutout_with_expression_cuts_face_image(self):
        reply, cut, face_id = self.call({"expression": "joy"})
        self.assertEqual((reply.status, json.loads(reply.text)["image"]), (200, "Anima/face_00001__cut.png"))
        cut.assert_called_once_with(Path(base.OUTPUT), FACE, "isnet-anime")
        self.assertEqual(face_id.await_args.args[2], "joy")

    def test_cutout_expression_without_image_409(self):
        reply, cut, _ = self.call({"expression": "joy"}, face_images=())
        self.assertEqual((reply.status, json.loads(reply.text)), (409, {"error": "no_image"}))
        cut.assert_not_called()

    def test_cutout_unknown_expression_400(self):
        with self.assertRaises(Exception) as caught:
            self.call({"expression": "not-an-emotica-name"})
        self.assertEqual(getattr(caught.exception, "status", None), 400)


if __name__ == "__main__":
    unittest.main()
