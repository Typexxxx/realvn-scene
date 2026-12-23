"""Style picker: checkpoint + up to three LoRAs for a reference look, from the style index. Fakes only, no GPU.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_pick.py
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)

from smstyle import style_pick


def look(vec=None, character=(), artist=(), general=()):
    return {"sha256": "x", "style_vec": vec, "describer": None,
            "tags": {"character": list(character), "copyright": [], "artist": list(artist), "general": list(general),
                     "rating": []}}


def entry(name, kind="lora", family="anima", role="style", vec=None, tags=None, triggers=(), strength=0.6,
          style_family="", samples=()):
    return {"name": name, "kind": kind, "family": family, "role": role, "style_vec": vec, "tags": tags or {},
            "triggers": list(triggers), "strength": strength, "style_family": style_family, "mtime": 1.0,
            "samples": list(samples)}


def index_of(*entries):
    return {"version": 1, "entries": {e["name"]: e for e in entries}}


def names(result):
    return [lora["name"] for lora in result["loras"]]


X, Y = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
REF = look(X)


class ModelTests(unittest.TestCase):
    def test_model_is_the_nearest_checkpoint_of_the_family(self):
        index = index_of(entry("a.ckpt", "checkpoint", vec=Y), entry("b.ckpt", "checkpoint", vec=[1, 0.2, 0]),
                         entry("k.ckpt", "checkpoint", family="krea", vec=X))
        self.assertEqual(style_pick.pick(REF, "anima", index, [])["model"], "b.ckpt")
        self.assertEqual(style_pick.pick(REF, "Krea", index, [])["model"], "k.ckpt")

    def test_no_checkpoint_signal_means_no_model_and_says_so(self):
        result = style_pick.pick(REF, "anima", index_of(entry("a.ckpt", "checkpoint")), [])
        self.assertIsNone(result["model"])
        self.assertTrue(any("checkpoint" in reason for reason in result["reasons"]))

    def test_unknown_family_or_empty_index_gives_nothing(self):
        for family, index in (("moss", index_of(entry("s", vec=X))), ("anima", index_of())):
            result = style_pick.pick(REF, family, index, [])
            self.assertEqual((result["model"], result["loras"]), (None, []))


class StyleLoraTests(unittest.TestCase):
    def setUp(self):
        self.index = index_of(
            entry("near.safetensors", vec=[1, 0.1, 0], strength=0.7, triggers=["@near"]),
            entry("mid.safetensors", vec=[1, 1, 0]),
            entry("far.safetensors", vec=[1, 5, 0]),
            entry("opposite.safetensors", vec=[-1, 0, 0]),
            entry("pose.safetensors", role="pose", vec=X),
            entry("krea.safetensors", family="krea", vec=X),
        )

    def test_ranked_by_cosine_within_family_and_role_style_only(self):
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, [])),
                         ["near.safetensors", "mid.safetensors", "far.safetensors"])

    def test_zero_or_negative_similarity_is_never_picked(self):
        self.assertNotIn("opposite.safetensors", names(style_pick.pick(REF, "anima", self.index, [], max_loras=9)))

    def test_max_loras_limits_the_count(self):
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, [], max_loras=1)), ["near.safetensors"])
        self.assertEqual(style_pick.pick(REF, "anima", self.index, [], max_loras=0)["loras"], [])

    def test_strength_and_triggers_come_from_the_index(self):
        near = style_pick.pick(REF, "anima", self.index, [])["loras"][0]
        self.assertEqual(near, {"name": "near.safetensors", "strength": 0.7, "triggers": ["@near"]})

    def test_a_good_sample_counts_as_a_picture_of_the_lora(self):
        self.index["entries"]["far.safetensors"]["samples"] = [{"style_vec": X, "tags": {}, "score": 0.9}]
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, []))[0], "far.safetensors")

    def test_ties_go_to_the_name_so_the_answer_is_stable(self):
        index = index_of(entry("b.safetensors", vec=X), entry("a.safetensors", vec=X))
        result = style_pick.pick(REF, "anima", index, [])
        self.assertEqual(names(result), ["a.safetensors", "b.safetensors"])
        self.assertEqual(result, style_pick.pick(REF, "anima", copy.deepcopy(index), []))

    def test_every_pick_has_a_reason(self):
        result = style_pick.pick(REF, "anima", self.index, [])
        self.assertTrue(all(isinstance(reason, str) for reason in result["reasons"]))
        self.assertTrue(all(any(name in reason for reason in result["reasons"]) for name in names(result)))


class CharacterTests(unittest.TestCase):
    def setUp(self):
        self.index = index_of(
            entry("Anima/Odile.safetensors", role="character", triggers=["odile"], strength=0.8),
            entry("kuroko-shirai.safetensors", role="character", triggers=["kuroko shirai"]),
            entry("other.safetensors", role="character", triggers=["ottilie (tidefall impact)"]),
            entry("odile-style.safetensors", role="style", vec=[1, 0.1, 0]),
            entry("s1.safetensors", vec=[1, 0.2, 0]), entry("s2.safetensors", vec=[1, 0.3, 0]),
        )

    def test_character_lora_is_added_when_the_name_matches_the_character_tag(self):
        result = style_pick.pick(look(X, ["odile (sousou no odile)"]), "anima", self.index, [])
        self.assertEqual(names(result)[0], "Anima/Odile.safetensors")
        self.assertEqual(result["loras"][0]["strength"], 0.8)

    def test_character_lora_is_added_when_a_trigger_matches(self):
        result = style_pick.pick(look(X, ["ottilie (tidefall impact)"]), "anima", self.index, [])
        self.assertEqual(names(result)[0], "other.safetensors")

    def test_word_order_and_dashes_do_not_matter(self):
        result = style_pick.pick(look(X, ["shirai_kuroko"]), "anima", self.index, [])
        self.assertEqual(names(result)[0], "kuroko-shirai.safetensors")

    def test_no_character_tag_or_no_match_adds_no_character_lora(self):
        for ref in (look(X), look(X, ["someone else"])):
            result = style_pick.pick(ref, "anima", self.index, [])
            self.assertFalse({"Anima/Odile.safetensors", "other.safetensors"} & set(names(result)))

    def test_a_style_lora_named_like_the_character_is_not_a_character_match(self):
        result = style_pick.pick(look(None, ["odile"]), "anima", self.index, [])
        self.assertEqual(names(result), ["Anima/Odile.safetensors"])

    def test_the_character_lora_takes_a_slot_but_leaves_room_for_style(self):
        result = style_pick.pick(look(X, ["odile"]), "anima", self.index, [], max_loras=2)
        self.assertEqual(len(result["loras"]), 2)
        self.assertEqual(names(result)[0], "Anima/Odile.safetensors")


    def test_character_loras_never_crowd_out_the_style_lora_entirely(self):
        result = style_pick.pick(look(X, ["odile", "kuroko shirai"]), "anima", self.index, [], max_loras=2)
        self.assertEqual(names(result), ["Anima/Odile.safetensors", "odile-style.safetensors"])
        two = style_pick.pick(look(X, ["odile", "kuroko shirai"]), "anima", self.index, [], max_loras=3)
        self.assertEqual(names(two)[:2], ["Anima/Odile.safetensors", "kuroko-shirai.safetensors"])
        self.assertEqual(len(two["loras"]), 3)


class TagFallbackTests(unittest.TestCase):
    def test_without_a_style_vector_ranking_uses_tag_overlap_and_artist_match(self):
        index = index_of(
            entry("by-artist.safetensors", triggers=["@aniod,"], style_family="artist-aniod"),
            entry("by-tags.safetensors", tags={"general": ["long hair", "1girl"]}),
            entry("nothing.safetensors", tags={"general": ["monochrome"]}),
        )
        ref = look(None, artist=["aniod"], general=["1girl", "long hair"])
        self.assertEqual(names(style_pick.pick(ref, "anima", index, [])), ["by-artist.safetensors", "by-tags.safetensors"])

    def test_an_entry_without_a_vector_falls_back_to_tags_even_when_the_look_has_one(self):
        index = index_of(entry("tagged.safetensors", tags={"general": ["long hair"]}))
        self.assertEqual(names(style_pick.pick(look(X, general=["long hair"]), "anima", index, [])), ["tagged.safetensors"])

    def test_a_look_with_nothing_picks_nothing(self):
        self.assertEqual(style_pick.pick(look(), "anima", index_of(entry("s", vec=X)), [])["loras"], [])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.index = index_of(entry("top.safetensors", vec=X), entry("close.safetensors", vec=[1, 0.3, 0]),
                              entry("distant.safetensors", vec=[1, 2, 0]))

    @staticmethod
    def row(lora, total, model="m.ckpt"):
        return {"model": model, "loras": [{"name": lora, "strength": 0.6}], "scores": {"total": total}}

    def test_a_small_bonus_can_flip_a_near_tie(self):
        history = [self.row("close.safetensors", 1.0), self.row("close.safetensors", 1.0)]
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, history))[:2],
                         ["close.safetensors", "top.safetensors"])

    def test_it_cannot_overturn_a_clear_difference(self):
        history = [self.row("distant.safetensors", 1.0)]
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, history))[0], "top.safetensors")

    def test_the_bonus_is_the_average_total_of_rows_using_the_entry(self):
        good, bad = [self.row("close.safetensors", 1.0)], [self.row("close.safetensors", 0.0)]
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, good))[0], "close.safetensors")
        self.assertEqual(names(style_pick.pick(REF, "anima", self.index, bad))[0], "top.safetensors")

    def test_model_gets_the_bonus_too_and_rows_without_a_total_are_ignored(self):
        index = index_of(entry("a.ckpt", "checkpoint", vec=X), entry("b.ckpt", "checkpoint", vec=[1, 0.3, 0]))
        history = [self.row("x", 1.0, model="b.ckpt"), {"model": "a.ckpt", "loras": [], "scores": None},
                   {"model": "a.ckpt", "loras": ["plain-name"], "scores": {"total": None}}]
        self.assertEqual(style_pick.pick(REF, "anima", index, history)["model"], "b.ckpt")

    def test_an_entry_with_no_similarity_is_not_rescued_by_history(self):
        index = index_of(entry("opposite.safetensors", vec=[-1, 0, 0]))
        history = [self.row("opposite.safetensors", 1.0)]
        self.assertEqual(style_pick.pick(REF, "anima", index, history)["loras"], [])


if __name__ == "__main__":
    unittest.main()
