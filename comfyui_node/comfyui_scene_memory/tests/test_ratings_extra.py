"""Ratings coverage for the controls, request handlers, and saved context.

Run with the bundled Python. The button test uses Node.js if it is on PATH.
"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_ratings as existing

from smcards import ratings, routing

NODE = shutil.which("node")
BUTTONS = Path(__file__).resolve().parents[1] / "rating_buttons.js"
BUTTON_REQUESTS = """
const {mount} = require(process.argv[1]);
const image = JSON.parse(process.argv[2]);
const element = () => ({
  append() {},
  setAttribute(name, value) {
    if (name === 'aria-label') this.label = value;
  }
});
const doc = {createElement: element};
const view = () => mount(element(), image, doc);

(async () => {
  const requests = [];
  for (const index of view().buttons.keys()) {
    // A fresh view lets different buttons send the same score independently.
    const button = view().buttons[index];
    globalThis.fetch = async (url, options) => {
      requests.push({
        button: button.label,
        url,
        method: options.method,
        contentType: options.headers['Content-Type'],
        body: JSON.parse(options.body)
      });
      return {ok: true, json: async () => ({})};
    };
    await button.onclick();
  }
  console.log(JSON.stringify(requests));
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
"""


class RatingsExtra(unittest.TestCase):
    # Share the temporary database fixture without collecting its test methods.
    add_run = existing.Ratings.add_run
    rate = existing.Ratings.rate
    rows = existing.Ratings.rows
    call = existing.Ratings.call

    def setUp(self):
        existing.Ratings.setUp(self)
        self.addCleanup(shutil.rmtree, self.user)

    @unittest.skipUnless(NODE, "Node.js is needed to exercise the rating buttons")
    def test_keep_skip_and_all_stars_post_and_save_the_expected_scores(self):
        image = {**existing.IMAGE, "rating": None, "model_b": "sample-refiner.safetensors"}
        result = subprocess.run(
            [NODE, "-e", BUTTON_REQUESTS, str(BUTTONS), json.dumps(image)],
            capture_output=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        requests = json.loads(result.stdout)
        expected = {"Keep": 8, "Skip": 2, "1 star": 2, "2 stars": 4,
                    "3 stars": 6, "4 stars": 8, "5 stars": 10}
        self.assertEqual([request["button"] for request in requests], list(expected))
        for request in requests:
            label = request["button"]
            with self.subTest(button=label):
                score = expected[label]
                self.assertEqual(request, {
                    "button": label, "url": "/scene-memory/review/rate", "method": "POST",
                    "contentType": "application/json", "body": {**image, "rating": score},
                })
                reply = self.call(routing.rate_handler, request["body"])
                self.assertEqual((reply.status, json.loads(reply.text)), (200, {"rating": score}))
                self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": score}])

    def test_zero_and_six_star_scores_leave_saved_rating_intact(self):
        self.rate(rating=8, note="Original note")
        for score in (0, 12):
            with self.subTest(score=score):
                body = {**existing.IMAGE, "rating": score, "note": "Rejected"}
                self.assertEqual(self.call(routing.rate_handler, body).status, 400)
        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": 8}])
        self.assertEqual(self.rows("SELECT note FROM rating_context"), [{"note": "Original note"}])
        self.assertEqual(self.rows("SELECT rating FROM rating_history"), [])

    def test_saved_rating_exposes_the_selected_recipe_context(self):
        recipe = {
            "id": "b" * 32, "profile_id": "sample-profile", "checkpoint": "sample-base.safetensors",
            "positive": "A sailboat at dusk", "negative": "fog", "seed": 0,
            "second_model": {"model": "sample-refiner.safetensors"},
            "stack": [{"file": "sample-style.safetensors", "model_strength": .4},
                      {"file": "sample-light.safetensors", "model_strength": .2}],
        }
        (self.recipes / (recipe["id"] + ".json")).write_text(json.dumps(recipe), encoding="utf-8")
        body = {**existing.IMAGE, "recipe_id": recipe["id"], "rating": 10}
        self.assertEqual(self.call(routing.rate_handler, body).status, 200)

        reply = self.call(routing.ratings_handler, query={"min": "10", "max": "10"})
        self.assertEqual(reply.status, 200)
        (saved,) = json.loads(reply.text)
        expected = {
            **body, "prompt": recipe["positive"], "negative": recipe["negative"],
            "profile": recipe["profile_id"], "checkpoint": recipe["checkpoint"],
            "model_b": recipe["second_model"]["model"], "loras": recipe["stack"], "seed": "0",
        }
        self.assertEqual({field: saved[field] for field in expected}, expected)

    def test_request_model_b_overrides_recipe_model_b(self):
        recipe = {**existing.RECIPE, "second_model": {"model": "recipe-refiner.safetensors"}}
        (self.recipes / (recipe["id"] + ".json")).write_text(json.dumps(recipe), encoding="utf-8")
        self.rate(model_b="chosen-refiner.safetensors")
        self.assertEqual(self.rows("SELECT model_b FROM rating_context"),
                         [{"model_b": "chosen-refiner.safetensors"}])

    def test_missing_rating_or_image_identity_does_not_create_context(self):
        missing_rating = {key: value for key, value in existing.IMAGE.items() if key != "rating"}
        for body in (missing_rating, {"rating": 4}, {"rating": 4, "run": "r1", "node": "9"}):
            with self.subTest(body=body):
                self.assertEqual(self.call(routing.rate_handler, body).status, 400)
        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": None}])
        self.assertEqual(self.rows("SELECT image_name FROM rating_context"), [])

    def test_malformed_bodies_and_invalid_legacy_ids_leave_image_unrated(self):
        bodies = (
            ValueError("Malformed JSON"),
            [existing.IMAGE],
            {"rating": 4, "run": 1, "node": "9", "batch": 0},
            {"rating": 4, "run": "r1", "node": "9", "batch": True},
        )
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(self.call(routing.rate_handler, body).status, 400)
        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": None}])
        self.assertEqual(self.rows("SELECT image_name FROM rating_context"), [])

    def test_note_and_model_b_accept_max_length_and_reject_invalid_values(self):
        note, model = "n" * 1500, "m" * 500
        self.assertEqual(self.rate(rating=8, note=note, model_b=model), 8)
        for field, value in (("note", 4), ("note", note + "n"),
                             ("model_b", 4), ("model_b", model + "m")):
            with self.subTest(field=field, length=len(value) if isinstance(value, str) else None):
                body = {**existing.IMAGE, "rating": 6, field: value}
                self.assertEqual(self.call(routing.rate_handler, body).status, 400)
        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": 8}])
        self.assertEqual(self.rows("SELECT note, model_b FROM rating_context"),
                         [{"note": note, "model_b": model}])
        self.assertEqual(self.rows("SELECT rating FROM rating_history"), [])

    def test_root_image_can_be_rated_with_only_its_filename_and_score(self):
        self.add_run("r2", "root.png", rating=None)
        body = {"image_name": "root.png", "rating": 1}
        reply = self.call(routing.rate_handler, body)
        self.assertEqual((reply.status, json.loads(reply.text)), (200, {"rating": 1}))
        with routing.database() as db:
            (saved,) = ratings.list_ratings(db, 1, 1, 10)
        expected = {**body, "subfolder": "", "prompt": "effective prompt",
                    "recipe_id": None, "model_b": None, "loras": []}
        self.assertEqual({field: saved[field] for field in expected}, expected)

    def test_same_filename_in_two_folders_has_independent_ratings(self):
        name = existing.IMAGE["image_name"]
        self.add_run("r2", f"SceneMemory/nested/{name}", rating=None)
        self.rate(rating=8)
        self.rate(subfolder="SceneMemory\\nested\\", rating=4)
        self.rate(subfolder="SceneMemory/nested", rating=6)

        with routing.database() as db:
            saved = ratings.list_ratings(db, 1, 10, 10)
        self.assertEqual({row["subfolder"]: row["rating"] for row in saved},
                         {"SceneMemory": 8, "SceneMemory/nested": 6})
        self.assertEqual(self.rows("SELECT image_name, subfolder, rating FROM rating_history"),
                         [{"image_name": name, "subfolder": "SceneMemory/nested", "rating": 4}])

    def test_rerating_tracks_distinct_scores_and_keeps_the_note_if_omitted(self):
        self.rate(rating=8, note="Original note")
        (before,) = self.rows("SELECT created_at FROM rating_context")
        self.rate(rating=6)
        self.assertEqual(self.rows("SELECT note FROM rating_context"), [{"note": "Original note"}])
        self.rate(rating=6, note="Revised note")
        self.rate(rating=4)

        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": 4}])
        self.assertEqual(self.rows("SELECT rating FROM rating_history ORDER BY id"),
                         [{"rating": 8}, {"rating": 6}])
        self.assertEqual(self.rows("SELECT note, created_at FROM rating_context"),
                         [{"note": "Revised note", "created_at": before["created_at"]}])

    def test_clearing_hides_rating_but_keeps_context_and_history(self):
        self.rate(rating=8, note="Keep the note")
        self.assertIsNone(self.rate(rating=None))
        self.assertEqual(self.rows("SELECT rating FROM outputs"), [{"rating": None}])
        self.assertEqual(self.rows("SELECT note, prompt FROM rating_context"),
                         [{"note": "Keep the note", "prompt": existing.RECIPE["positive"]}])
        with routing.database() as db:
            self.assertEqual(ratings.list_ratings(db, 1, 10, 10), [])

        self.rate(rating=10)
        with routing.database() as db:
            (saved,) = ratings.list_ratings(db, 1, 10, 10)
        self.assertEqual((saved["rating"], saved["note"], saved["prompt"]),
                         (10, "Keep the note", existing.RECIPE["positive"]))
        self.assertEqual(self.rows("SELECT rating FROM rating_history"), [{"rating": 8}])

    def test_malformed_saved_loras_are_listed_as_empty(self):
        self.add_run("r2", "SceneMemory/plain.png", rating=None, stack="not-json")
        self.rate(image_name="plain.png", recipe_id=None, rating=4)
        with routing.database() as db:
            (saved,) = ratings.list_ratings(db, 1, 10, 10)
        self.assertEqual((saved["image_name"], saved["loras"]), ("plain.png", []))


if __name__ == "__main__":
    unittest.main()
