"""The two hooks that feed the style score: a reported finished render, and a rating. Fakes only, no ComfyUI, no renders.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_hooks.py
"""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_render_submit_and_models import RenderSubmit
from test_ratings import Request

from smcards import recipe_routes, routing, style_wire


class RenderStatusHook(unittest.TestCase):
    def status(self, outputs):
        helper = RenderSubmit("test_status_finds_a_saved_image_after_history_is_lost")
        with mock.patch.object(style_wire, "on_render_complete") as hook:
            reply = helper.submit(base.FakeRender(), outputs=outputs, method="get")
        return json.loads(reply.text), hook

    def test_a_finished_render_is_reported_to_the_score_with_its_recipe_and_images(self):
        reply, hook = self.status([{"file": "Anima/done.png"}])
        self.assertEqual(reply, {"state": "complete", "images": ["Anima/done.png"]})
        hook.assert_called_once_with(str(base.TEMP / "user"), str(base.OUTPUT), RenderSubmit.IDENTITY, ["Anima/done.png"])

    def test_no_image_means_nothing_to_score(self):
        reply, hook = self.status([])
        self.assertEqual(reply, {"state": "not queued"})
        hook.assert_not_called()

    def test_the_reply_does_not_wait_for_the_score(self):
        helper = RenderSubmit("test_status_finds_a_saved_image_after_history_is_lost")
        with mock.patch.object(style_wire, "on_render_complete", side_effect=lambda *a, **k: None) as hook:
            reply = helper.submit(base.FakeRender(), outputs=[{"file": "done.png"}], method="get")
        self.assertEqual(reply.status, 200)
        self.assertEqual(hook.call_count, 1)


class RatingHook(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        for name in ("get_user_directory", "get_output_directory"):
            patch = mock.patch.object(routing.folder_paths, name, lambda n=name: str(self.user / n))
            patch.start()
            self.addCleanup(patch.stop)
        with routing.database() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)", ("r1", "p", "c", "ctx", "o", "e", "[]", "5", "{}"))
            db.execute("INSERT INTO saves VALUES(?,?,?,1)", ("r1", "9", "Anima/boat"))
            db.execute("INSERT INTO outputs(run,node,batch,file,rating) VALUES(?,?,?,?,?)", ("r1", "9", 0, "Anima/boat_00001_.png", None))
        patch = mock.patch.object(style_wire, "rate_render")
        self.rate_render = patch.start()
        self.addCleanup(patch.stop)

    def rate(self, body):
        reply = asyncio.run(routing.rate_handler(Request(body)))
        for thread in __import__("threading").enumerate():
            if thread.name == "style-stars":
                thread.join(10)
        return reply

    def test_a_new_style_rating_reaches_the_score_with_the_images_output_path(self):
        reply = self.rate({"image_name": "boat_00001_.png", "subfolder": "Anima", "rating": 8})
        self.assertEqual((reply.status, json.loads(reply.text)), (200, {"rating": 8}))
        self.rate_render.assert_called_once_with(str(self.user / "get_user_directory"), str(self.user / "get_output_directory"),
                                                 "Anima/boat_00001_.png", 8)

    def test_an_old_style_rating_finds_the_image_by_run_node_batch(self):
        self.rate({"rating": 6, "run": "r1", "node": "9", "batch": 0})
        self.assertEqual(self.rate_render.call_args.args[2:], ("Anima/boat_00001_.png", 6))

    def test_a_cleared_or_refused_rating_is_not_passed_on(self):
        self.rate({"image_name": "boat_00001_.png", "subfolder": "Anima", "rating": None})
        with self.assertRaises(routing.web.HTTPBadRequest):
            self.rate({"image_name": "boat_00001_.png", "subfolder": "Anima", "rating": 11})
        self.rate_render.assert_not_called()

    def test_a_score_failure_never_breaks_the_rating_reply(self):
        self.rate_render.side_effect = ValueError("boom")
        with self.assertLogs(level="WARNING"):  # routing.py logs on the root logger
            reply = self.rate({"image_name": "boat_00001_.png", "subfolder": "Anima", "rating": 8})
        self.assertEqual(reply.status, 200)


if __name__ == "__main__":
    unittest.main()
