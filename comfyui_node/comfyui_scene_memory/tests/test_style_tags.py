import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from smcards import style_tags


def record(tags=(), **vision):
    return {"image_id": "picture", "tagger_runs": [
        {"model_id": "pixai", "revision": "r", "threshold_profile": "default",
         "tags": [{"category": category, "tag": name, "score": score} for category, name, score in tags]}],
        "vision_analysis": vision}


class StyleTags(unittest.TestCase):
    def test_style_from_tags_greyscale_is_monochrome(self):
        style = style_tags.style_from_tags([("vibrant", .6), ("greyscale", .8)])
        self.assertEqual(style["palette"], "monochrome")

    def test_style_from_tags_unmapped_is_unknown(self):
        style = style_tags.style_from_tags([("chair", .99)])
        self.assertEqual(set(style), {"palette", "line_weight", "style_family", "lighting",
                                      "shading", "composition", "detail"})
        self.assertEqual(set(style.values()), {"unknown"})

    def test_artist_tags_not_style(self):
        pic = record([("artist", "watercolor", 1), ("style", "pixel_art", .75)])
        self.assertEqual(style_tags.artist_tags([pic]), ["watercolor"])
        self.assertEqual(style_tags.style_from_record(pic)["style_family"], "pixel art")
        self.assertEqual(style_tags.vote_style_tags([pic]), ["pixel art"])

    def test_style_from_record_uses_vision_words_in_context(self):
        pic = record([("general", "flat_color", .7)], rendering_style=["Fine lines, highly detailed watercolor"],
                     lighting=["Golden hour with a warm palette"], composition="A full-body view from the side")
        self.assertEqual(style_tags.style_from_record(pic),
                         {"shading": "flat", "palette": "warm", "style_family": "watercolor",
                          "line_weight": "fine", "detail": "highly detailed",
                          "lighting": "golden hour", "composition": "full body"})

    def test_vote_unknown_never_wins(self):
        styles = [style_tags.style_from_tags(tags) for tags in
                  ([], [], [("greyscale", .7)], [("pastel colors", .8)])]
        self.assertEqual(style_tags.vote_style(styles)["palette"], "monochrome")

    def test_style_tags_half_rule(self):
        a = record([("general", "cowboy_shot", .7), ("general", "greyscale", .8)])
        a["tagger_runs"] *= 2
        b = record([("style", "cowboy shot", .9), ("artist", "greyscale", .9)])
        self.assertEqual(style_tags.vote_style_tags([a, b, record(), record()]), ["cowboy shot"])


if __name__ == "__main__":
    unittest.main()
