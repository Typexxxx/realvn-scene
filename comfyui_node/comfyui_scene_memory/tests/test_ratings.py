"""Ratings: store, context, history, migration, routes. No ComfyUI, GPU or queue.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_ratings.py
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

from aiohttp import web
from smcards import ratings, routing

RECIPE = {"id": "a" * 32, "profile_id": "full-1", "checkpoint": "anima-base.safetensors", "positive": "1girl, red dress",
          "negative": "worst quality", "seed": 77, "stack": [{"file": "jima.safetensors", "model_strength": .3}]}
IMAGE = {"image_name": "boat_00001_.png", "subfolder": "SceneMemory", "recipe_id": RECIPE["id"], "rating": 8}


class Request:
    def __init__(self, body=None, query=None):
        self._body, self.query = body, query or {}

    async def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class Ratings(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(dir=base.TEMP))
        patch = mock.patch.object(routing.folder_paths, "get_user_directory", lambda: str(self.user))
        patch.start()
        self.addCleanup(patch.stop)
        self.path = self.user/"scene_memory"/"routing.sqlite3"
        self.recipes = self.user/"scene_memory"/"recipes"
        self.recipes.mkdir(parents=True)
        (self.recipes/(RECIPE["id"]+".json")).write_text(json.dumps(RECIPE))
        self.add_run("r1", "SceneMemory/boat_00001_.png", rating=None)

    def add_run(self, run, file, rating, batch=0, stack="[]"):
        with routing.database() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
                       (run, "profile-x", "ckpt.safetensors", "ctx", "orig prompt", "effective prompt", stack, "5", "{}"))
            db.execute("INSERT INTO saves VALUES(?,?,?,1)", (run, "9", "SceneMemory/boat"))
            db.execute("INSERT INTO outputs(run,node,batch,file,rating) VALUES(?,?,?,?,?)", (run, "9", batch, file, rating))

    def rate(self, **changes):
        return ratings.record_rating(self.path, {**IMAGE, **changes}, self.recipes)

    def rows(self, sql):
        with routing.database() as db:
            return [dict(row) for row in db.execute(sql)]

    def test_record_rating_saves_all_fields(self):
        stored = self.rate(model_b="second.safetensors", note="nice")
        self.assertEqual(stored, 8)
        (out,) = self.rows("SELECT rating FROM outputs")
        self.assertEqual(out["rating"], 8)
        (ctx,) = self.rows("SELECT * FROM rating_context")
        self.assertEqual((ctx["image_name"], ctx["subfolder"], ctx["recipe_id"], ctx["prompt"], ctx["negative"]),
                         ("boat_00001_.png", "SceneMemory", RECIPE["id"], "1girl, red dress", "worst quality"))
        self.assertEqual((ctx["profile"], ctx["checkpoint"], ctx["model_b"], ctx["seed"], ctx["note"]),
                         ("full-1", "anima-base.safetensors", "second.safetensors", "77", "nice"))
        self.assertEqual(json.loads(ctx["loras_json"]), RECIPE["stack"])
        self.assertTrue(ctx["created_at"])

    def test_rating_without_recipe_uses_the_run(self):
        self.rate(recipe_id=None)
        (ctx,) = self.rows("SELECT * FROM rating_context")
        self.assertEqual((ctx["prompt"], ctx["profile"], ctx["checkpoint"], ctx["seed"], ctx["negative"]),
                         ("effective prompt", "profile-x", "ckpt.safetensors", "5", None))

    def test_rerating_replaces_and_keeps_history(self):
        self.rate(rating=2)
        self.rate(rating=10)
        self.assertEqual(self.rows("SELECT rating FROM outputs")[0]["rating"], 10)
        self.assertEqual([r["rating"] for r in self.rows("SELECT rating FROM rating_history")], [2])
        self.assertEqual(len(self.rows("SELECT * FROM rating_context")), 1)

    def test_retry_same_value_adds_no_history(self):
        self.rate(rating=6)
        self.rate(rating=6)
        self.assertEqual(self.rows("SELECT * FROM rating_history"), [])
        self.assertEqual(len(self.rows("SELECT * FROM rating_context")), 1)

    def test_rerating_without_recipe_keeps_context(self):
        self.rate()
        self.rate(recipe_id=None, rating=4)
        self.assertEqual(self.rows("SELECT recipe_id FROM rating_context")[0]["recipe_id"], RECIPE["id"])

    def test_score_out_of_range_refused(self):
        for bad in (0, 11, True, 5.0, "7"):
            with self.assertRaises(ratings.RatingError, msg=repr(bad)):
                self.rate(rating=bad)
        self.assertIsNone(self.rows("SELECT rating FROM outputs")[0]["rating"])

    def test_path_in_image_name_refused(self):
        with self.assertRaises(ratings.RatingError):
            self.rate(image_name="../boat_00001_.png")

    def test_unknown_image_refused(self):
        with self.assertRaises(ratings.UnknownImage):
            self.rate(image_name="nothing.png")

    def test_existing_ratings_migrate_unchanged(self):
        self.add_run(RECIPE["id"], "SceneMemory/old_00001_.png", rating=7)
        self.add_run("r3", "SceneMemory/plain_00001_.png", rating=3, stack='[{"file":"x"}]')
        self.add_run("r4", "SceneMemory/unrated_00001_.png", rating=None)
        with routing.database() as db:
            self.assertEqual(ratings.migrate(db, self.recipes), 2)
            self.assertEqual(ratings.migrate(db, self.recipes), 0)
        self.assertEqual([r["rating"] for r in self.rows("SELECT rating FROM outputs WHERE rating IS NOT NULL ORDER BY rating")], [3, 7])
        by_name = {r["image_name"]: r for r in self.rows("SELECT * FROM rating_context")}
        self.assertEqual(set(by_name), {"old_00001_.png", "plain_00001_.png"})
        old, plain = by_name["old_00001_.png"], by_name["plain_00001_.png"]
        self.assertEqual((old["recipe_id"], old["prompt"], old["negative"]), (RECIPE["id"], "1girl, red dress", "worst quality"))
        self.assertEqual((plain["subfolder"], plain["prompt"], plain["checkpoint"], plain["recipe_id"], plain["negative"],
                          plain["model_b"]), ("SceneMemory", "effective prompt", "ckpt.safetensors", None, None, None))
        self.assertEqual(json.loads(plain["loras_json"]), [{"file": "x"}])

    def test_list_ratings_filters_by_score(self):
        self.add_run("r2", "SceneMemory/b_00001_.png", rating=None)
        self.rate(rating=2)
        self.rate(image_name="b_00001_.png", rating=9)
        with routing.database() as db:
            rows = ratings.list_ratings(db, 5, 10, 100)
            everything = ratings.list_ratings(db, 1, 10, 100)
            limited = ratings.list_ratings(db, 1, 10, 1)
        self.assertEqual([(r["image_name"], r["rating"]) for r in rows], [("b_00001_.png", 9)])
        self.assertEqual(len(everything), 2)
        self.assertEqual(len(limited), 1)
        self.assertEqual(rows[0]["loras"], RECIPE["stack"])

    # routes
    def call(self, handler, body=None, query=None):
        try:
            return asyncio.run(handler(Request(body, query)))
        except web.HTTPException as exc:
            return exc

    def test_old_review_rate_body_still_works(self):
        reply = self.call(routing.rate_handler, {"rating": 6, "run": "r1", "node": "9", "batch": 0})
        self.assertEqual((reply.status, json.loads(reply.text)), (200, {"rating": 6}))
        self.assertEqual(self.rows("SELECT rating FROM outputs")[0]["rating"], 6)
        self.assertEqual(self.rows("SELECT prompt FROM rating_context")[0]["prompt"], "effective prompt")
        self.assertEqual(self.call(routing.rate_handler, {"rating": None, "run": "r1", "node": "9", "batch": 0}).status, 200)
        self.assertIsNone(self.rows("SELECT rating FROM outputs")[0]["rating"])

    def test_old_body_unknown_output_is_404_and_bad_score_400(self):
        self.assertEqual(self.call(routing.rate_handler, {"rating": 6, "run": "zz", "node": "9", "batch": 0}).status, 404)
        self.assertEqual(self.call(routing.rate_handler, {"rating": 11, "run": "r1", "node": "9", "batch": 0}).status, 400)
        self.assertEqual(self.call(routing.rate_handler, {"rating": 0, "run": "r1", "node": "9", "batch": 0}).status, 400)
        self.assertEqual(self.call(routing.rate_handler, {"run": "r1"}).status, 400)

    def test_new_body_through_route_and_get_route(self):
        self.assertEqual(self.call(routing.rate_handler, IMAGE).status, 200)
        self.assertEqual(self.call(routing.rate_handler, {**IMAGE, "image_name": "nothing.png"}).status, 404)
        reply = self.call(routing.ratings_handler, query={"min": "5", "max": "10", "limit": "10"})
        (row,) = json.loads(reply.text)
        self.assertEqual((row["rating"], row["prompt"], row["recipe_id"]), (8, "1girl, red dress", RECIPE["id"]))
        self.assertEqual(json.loads(self.call(routing.ratings_handler, query={"min": "9"}).text), [])
        self.assertEqual(self.call(routing.ratings_handler, query={"min": "x"}).status, 400)


if __name__ == "__main__":
    unittest.main()
