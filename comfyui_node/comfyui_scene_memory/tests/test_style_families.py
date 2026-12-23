"""Style picker beyond Anima: the family a reference belongs to, Krea/MOSS LoRAs found on disk, and the describer text
for realistic and in-between pictures. Fakes only, no GPU, no Ollama, nothing rendered.

    python_embeded\\python.exe -B ComfyUI\\custom_nodes\\comfyui_scene_memory\\tests\\test_style_families.py
"""
import functools
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_pkg  # noqa: F401  (registers the "smstyle" package)
from test_style_pick import entry, index_of, look, names

from smstyle import reference_look, style_describe, style_library, style_pick, style_wire

X = [1.0, 0.0, 0.0]
NEAR_ANIMA = [1.0, 0.5, 0.0]  # cosine with X 0.894
CLOSE_KREA = [1.0, 0.15, 0.0]  # 0.989
SLIGHT_KREA = [1.0, 0.4, 0.0]  # 0.928: closer than the anima one, but inside the margin
FAR = [0.0, 1.0, 0.0]


def lora(name, family, vec, **kw):
    return entry(name, family=family, vec=vec, **kw)


def vec(cosine):
    """A vector whose cosine with X is `cosine`."""
    return [cosine, (1 - cosine ** 2) ** 0.5, 0.0]


class FamilyChoiceTests(unittest.TestCase):
    def test_the_family_of_the_closest_candidate_wins_and_the_reason_says_so(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", CLOSE_KREA),
                         lora("m.safetensors", "moss", FAR))
        result = style_pick.pick(look(X), None, index, [])
        self.assertEqual((result["family"], names(result)), ("krea", ["k.safetensors"]))
        self.assertTrue(result["reasons"][0].startswith("family krea"))
        for word in ("k.safetensors", "anima", "0.99", "0.89"):
            self.assertIn(word, result["reasons"][0])

    def test_a_near_tie_keeps_the_default_family(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", SLIGHT_KREA))
        result = style_pick.pick(look(X), None, index, [])
        self.assertEqual((result["family"], names(result)), ("anima", ["a.safetensors"]))
        self.assertTrue(result["reasons"][0].startswith("family anima"))
        self.assertIn(str(style_pick.FAMILY_MARGIN), result["reasons"][0])
        self.assertEqual(style_pick.pick(look(X), None, index, [], default="krea")["family"], "krea")

    def test_only_the_allowed_families_compete(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("m.safetensors", "moss", CLOSE_KREA))
        self.assertEqual(style_pick.pick(look(X), None, index, [])["family"], "moss")
        self.assertEqual(style_pick.pick(look(X), None, index, [], families={"anima", "krea"})["family"], "anima")

    def test_without_a_style_vector_or_with_no_evidence_for_the_default_the_default_stays(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", CLOSE_KREA))
        result = style_pick.pick(look(None, general=["long hair"]), None, index, [])
        self.assertEqual(result["family"], "anima")
        self.assertIn("style vector", result["reasons"][0])
        only_krea = index_of(lora("k.safetensors", "krea", CLOSE_KREA))
        result = style_pick.pick(look(X), None, only_krea, [])
        self.assertEqual((result["family"], result["loras"]), ("anima", []))

    def test_every_role_is_evidence_for_the_family_but_only_style_loras_are_picked(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA),
                         lora("kc.safetensors", "krea", X, role="concept"))
        result = style_pick.pick(look(X), None, index, [])
        self.assertEqual((result["family"], result["loras"]), ("krea", []))

    def test_checkpoints_and_good_render_samples_count(self):
        sample = {"sha256": "s", "style_vec": CLOSE_KREA, "tags": {}, "score": 0.9, "image": "s.png"}
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA),
                         lora("k.safetensors", "krea", None, samples=[sample]))
        self.assertEqual(style_pick.pick(look(X), None, index, [])["family"], "krea")
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), entry("m.ckpt", "checkpoint", "moss", vec=CLOSE_KREA))
        result = style_pick.pick(look(X), None, index, [])
        self.assertEqual((result["family"], result["model"]), ("moss", "m.ckpt"))

    def test_a_big_family_does_not_win_by_one_lucky_entry(self):
        anima = [lora(f"a{i}.safetensors", "anima", vec(0.9 if i == 0 else 0.3)) for i in range(20)]
        krea = [lora(f"k{i}.safetensors", "krea", vec(0.8)) for i in range(3)]
        result = style_pick.pick(look(X), None, index_of(*anima, *krea), [])
        self.assertEqual(result["family"], "krea")
        self.assertIn("0.80", result["reasons"][0])
        self.assertIn("anima 0.50", result["reasons"][0])  # the mean of its top three: (0.9 + 0.3 + 0.3) / 3

    def test_a_family_with_fewer_than_three_entries_is_scored_by_its_best_one(self):
        anima = [lora(f"a{i}.safetensors", "anima", vec(0.7)) for i in range(3)]
        krea = [lora("k0.safetensors", "krea", vec(0.8)), lora("k1.safetensors", "krea", vec(0.1))]
        self.assertEqual(style_pick.pick(look(X), None, index_of(*anima, *krea), [])["family"], "krea")

    def test_a_realistic_tag_nudges_krea_over_the_margin(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", SLIGHT_KREA))
        self.assertEqual(style_pick.pick(look(X, general=["smile"]), None, index, [])["family"], "anima")
        for tag in ("realistic", "photorealistic", "3d"):
            with self.subTest(tag):
                result = style_pick.pick(look(X, general=["smile", tag]), None, index, [])
                self.assertEqual(result["family"], "krea")
                self.assertIn(f"+{style_pick.REALISTIC_NUDGE} realistic", result["reasons"][0])

    def test_the_nudge_is_for_krea_only_and_cannot_rescue_a_far_family(self):
        realistic = look(X, general=["realistic"])
        moss = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("m.safetensors", "moss", SLIGHT_KREA))
        self.assertEqual(style_pick.pick(realistic, None, moss, [])["family"], "anima")
        far = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", vec(0.7)))
        self.assertEqual(style_pick.pick(realistic, None, far, [])["family"], "anima")

    def test_a_fixed_family_picks_inside_it_and_makes_no_family_reason(self):
        index = index_of(lora("a.safetensors", "anima", NEAR_ANIMA), lora("k.safetensors", "krea", CLOSE_KREA))
        result = style_pick.pick(look(X), "anima", index, [])
        self.assertEqual((result["family"], names(result)), ("anima", ["a.safetensors"]))
        self.assertFalse(any(reason.startswith("family") for reason in result["reasons"]))
        self.assertEqual(style_pick.pick(look(X), "Krea", index, [])["family"], "krea")


def write_lora(folder, stem, base=None, words=(), tags=(), preview=False):
    (folder / f"{stem}.safetensors").write_bytes(b"x")
    if base is not None:
        civitai = {"trainedWords": list(words), "model": {"type": "LORA", "tags": list(tags)}}
        (folder / f"{stem}.metadata.json").write_text(json.dumps({"base_model": base, "civitai": civitai}), encoding="utf-8")
    if preview:
        (folder / f"{stem}.jpeg").write_bytes(b"jpeg")


class DiskLoraTests(unittest.TestCase):
    def setUp(self):
        self.loras = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.loras, ignore_errors=True)
        write_lora(self.loras, "k_style", "Krea 2", ["kstyle"], ["style", "anime"], preview=True)
        write_lora(self.loras, "m_concept", "MOSS Image", [], ["concept"])
        write_lora(self.loras, "a_other", "Anima")
        write_lora(self.loras, "in_sheet", "Krea 2", ["sheet"], ["style"])
        write_lora(self.loras, "no_sidecar")
        write_lora(self.loras, "flux_one", "Flux.1 D", [], ["style"])
        sheet = {"loras": {"in_sheet.safetensors": {"role": "pose", "triggers": ["own"], "strength": 0.8, "style_family": ""}}}
        self.entries = {e["name"]: e for e in style_library.entries_from_settings(sheet, self.loras, self.loras)}

    def test_krea_and_moss_loras_missing_from_the_sheet_are_indexed_from_their_sidecar(self):
        self.assertEqual(set(self.entries), {"in_sheet.safetensors", "k_style.safetensors", "m_concept.safetensors"})
        style = self.entries["k_style.safetensors"]
        self.assertEqual((style["kind"], style["family"], style["role"], style["triggers"]), ("lora", "krea", "style", ["kstyle"]))
        self.assertTrue(style["preview"].endswith("k_style.jpeg"))
        self.assertGreater(style["strength"], 0)
        self.assertEqual(self.entries["m_concept.safetensors"]["family"], "moss")

    def test_only_a_style_tag_makes_a_disk_lora_a_style_lora(self):
        self.assertEqual(self.entries["m_concept.safetensors"]["role"], "unknown")

    def test_the_sheet_wins_over_the_disk_for_a_lora_it_lists(self):
        row = self.entries["in_sheet.safetensors"]
        self.assertEqual((row["role"], row["triggers"], row["strength"]), ("pose", ["own"], 0.8))


class FakeDescriber:
    """Answers `text`; with a gate it waits for gate.set() first, like the slow vision model."""

    def __init__(self, text="a woman with short black hair, brown eyes, photographic", gate=None):
        self.text, self.gate, self.calls = text, gate, []

    def __call__(self, path):
        self.calls.append(Path(path).name)
        if self.gate is not None:
            self.gate.wait(10)
        return self.text


def tags(general, artist=()):
    return {"character": ["odile"], "copyright": [], "artist": list(artist), "rating": [], "general": list(general)}


ANIME = ["long hair", "green eyes", "smile", "pointy ears", "white hair", "dress", "standing", "looking at viewer",
         "bangs", "twintails", "ribbon", "outdoors", "sky", "cloud"]


class FakeAnalyze:
    """Looks by file stem; describer= fills the describer once, like reference_look.analyze with its cache."""

    def __init__(self, looks):
        self.looks, self.calls = looks, []

    def __call__(self, path, describer=None):
        stem = Path(path).stem
        self.calls.append((stem, describer is not None))
        item = self.looks[stem]
        if describer is not None and item["describer"] is None:
            item["describer"] = describer(path)
        return dict(item)  # a copy, like a look read back from the cache


def make_look(sha, vec, general=ANIME, describer=None):
    return {"sha256": sha, "style_vec": vec, "describer": describer, "tags": tags(general)}


class DescriberPlanTests(unittest.TestCase):
    def setUp(self):
        style_wire._DESCRIBE_FAILED.clear()
        style_wire._DESCRIBERS.clear()
        self.addCleanup(style_wire._DESCRIBE_FAILED.clear)
        self.addCleanup(style_wire._DESCRIBERS.clear)
        self.addCleanup(self.finish)
        self.root = Path(tempfile.mkdtemp())
        (self.root / "scene_memory" / "assets").mkdir(parents=True)
        (self.root / "scene_memory" / "assets" / "ref.png").write_bytes(b"png")
        self.rows = [{"name": "Odile", "reference": {"sha256": "ref"}}]
        self.index_path = self.root / "scene_memory" / "style_index.json"
        entries = [{"name": name, "kind": "lora", "family": family, "style_family": "", "role": "style", "strength": 0.7,
                    "triggers": [name[0] + "trig"], "preview": name, "mtime": 1.0}
                   for name, family in (("a.safetensors", "anima"), ("k.safetensors", "krea"))]
        vectors = {"a.safetensors": NEAR_ANIMA, "k.safetensors": CLOSE_KREA}
        style_library.build(self.index_path, entries, lambda path: make_look(path, vectors[path]))

    def plan(self, looks, describer, family=None, **kw):
        analyze = FakeAnalyze(looks)
        result = style_wire.plan_style("Odile reads", family, self.root, rows=self.rows, analyze=analyze,
                                       describe=describer, **kw)
        return result, analyze

    def finish(self):
        """Wait for the describer threads this test started."""
        for thread in list(style_wire._DESCRIBERS.values()):
            thread.join(10)

    def test_the_reference_decides_the_family_and_the_describer_text_comes_the_turn_after(self):
        describer = FakeDescriber()
        looks = {"ref": make_look("ref", X)}
        first, _ = self.plan(looks, describer)
        self.assertEqual((first["family"], first["model"]), ("krea", None))
        self.assertEqual([a["file"] for a in first["adapters"]], ["k.safetensors"])
        self.assertNotIn("picture:", first["block"])  # this turn goes on with the tags
        self.finish()
        self.assertEqual(describer.calls, ["ref.png"])
        second, _ = self.plan(looks, describer)
        self.assertIn("picture: a woman with short black hair", second["block"])
        self.assertIn("triggers: ktrig", second["block"])
        self.finish()
        self.assertEqual(describer.calls, ["ref.png"])  # not asked again

    def test_the_reply_does_not_wait_for_the_describer(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        describer = FakeDescriber(gate=gate)
        result, _ = self.plan({"ref": make_look("ref", X)}, describer)
        self.assertTrue(style_wire._DESCRIBERS["ref"].is_alive())  # still thinking, and the plan is already here
        self.assertEqual(result["family"], "krea")
        self.assertNotIn("picture:", result["block"])

    def test_no_second_describer_starts_while_one_runs_for_the_same_picture(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        describer = FakeDescriber(gate=gate)
        looks = {"ref": make_look("ref", X)}
        for _ in range(3):
            self.plan(looks, describer)
        self.assertEqual(describer.calls, ["ref.png"])
        gate.set()
        self.finish()
        self.assertEqual(describer.calls, ["ref.png"])
        self.assertEqual(looks["ref"]["describer"], describer.text)

    def test_a_fixed_family_stays_and_an_anime_reference_gets_no_describer(self):
        describer = FakeDescriber()
        result, _ = self.plan({"ref": make_look("ref", X)}, describer, family="anima")
        self.assertEqual((result["family"], [a["file"] for a in result["adapters"]]), ("anima", ["a.safetensors"]))
        self.finish()
        self.assertEqual(describer.calls, [])
        self.assertNotIn("picture:", result["block"])

    def test_only_the_allowed_families_are_offered(self):
        result, _ = self.plan({"ref": make_look("ref", X)}, FakeDescriber(), families={"anima"})
        self.assertEqual(result["family"], "anima")

    def test_realistic_tags_ask_for_the_describer_even_in_the_anima_family(self):
        for general in (ANIME + ["realistic"], ANIME + ["photorealistic"], ANIME + ["3d"], ANIME + ["photo (medium)"]):
            with self.subTest(general[-1]):
                describer = FakeDescriber()
                looks = {"ref": make_look("ref", X, general)}
                self.plan(looks, describer, family="anima")
                self.finish()
                self.assertEqual(describer.calls, ["ref.png"])
                self.assertIn("picture:", self.plan(looks, describer, family="anima")[0]["block"])

    def test_a_picture_the_tagger_hardly_understands_asks_for_the_describer(self):
        describer = FakeDescriber()
        self.plan({"ref": make_look("ref", X, ["1girl", "solo"])}, describer, family="anima")
        self.finish()
        self.assertEqual(describer.calls, ["ref.png"])

    def test_a_text_already_in_the_look_is_used_and_not_asked_again(self):
        describer = FakeDescriber()
        result, analyze = self.plan({"ref": make_look("ref", X, describer="cached words")}, describer)
        self.assertEqual(describer.calls, [])
        self.assertIn("picture: cached words", result["block"])
        self.assertEqual([used for _, used in analyze.calls], [False])

    def test_a_failing_describer_is_one_log_line_and_is_not_asked_again_for_that_picture(self):
        def broken(path):
            raise RuntimeError("model not installed")
        looks = {"ref": make_look("ref", X)}
        with self.assertLogs(style_wire.log, "WARNING") as logged:
            result, _ = self.plan(looks, broken)
            self.finish()
            again, _ = self.plan(looks, broken)
            self.finish()
        self.assertEqual(len([line for line in logged.output if "describ" in line.lower()]), 1)
        self.assertEqual(result["family"], "krea")
        self.assertNotIn("picture:", result["block"])
        self.assertEqual(again["family"], "krea")
        self.assertNotIn("picture:", again["block"])

    def test_with_the_real_cache_the_describer_runs_once_across_turns(self):
        looks = {"ref": make_look("ref", X)}
        tagger = mock.Mock(return_value=[{"tag": "1girl", "category": "general", "score": 0.9}])
        analyze = functools.partial(reference_look.analyze, user_directory=self.root, tagger=tagger,
                                    embedder=lambda path: X)
        describer = FakeDescriber()
        blocks = []
        for _ in range(3):
            blocks.append(style_wire.plan_style("Odile reads", None, self.root, rows=self.rows, analyze=analyze,
                                                describe=describer)["block"])
            self.finish()
        self.assertEqual(describer.calls, ["ref.png"])
        self.assertEqual(tagger.call_count, 1)
        self.assertEqual(["picture:" in block for block in blocks], [False, True, True])


class DescribeModuleTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "ref.png"
        from PIL import Image
        Image.new("RGB", (64, 64), "white").save(self.path)

    def answer(self, text):
        return {"message": {"content": json.dumps({"description": text})}}

    def test_it_asks_the_qwen_vl_model_once_on_the_cpu_and_unloads_it(self):
        sent = []

        def fake(path, payload=None):
            sent.append(payload)
            return self.answer("  A woman,\n short black hair.  ")
        with mock.patch("smstyle.vision_analysis.request", side_effect=fake):
            text = style_describe.describe(self.path)
        self.assertEqual(text, "A woman, short black hair.")
        ask, unload = sent
        self.assertEqual(ask["model"], "qwen3-vl:8b-instruct")
        self.assertEqual(ask["keep_alive"], 0)
        self.assertEqual(ask["options"]["num_gpu"], 0)
        self.assertIn("60 words", ask["messages"][0]["content"])
        self.assertEqual((unload["model"], unload["keep_alive"], unload["messages"]), (ask["model"], 0, []))

    def test_the_text_is_cut_to_sixty_words(self):
        long = " ".join(f"w{i}" for i in range(90))
        with mock.patch("smstyle.vision_analysis.request", return_value=self.answer(long)):
            self.assertEqual(len(style_describe.describe(self.path).split()), style_describe.WORDS)

    def test_a_bad_answer_is_an_error_the_caller_can_log(self):
        for reply in ({"message": {"content": "not json"}}, {"message": {"content": json.dumps({"description": "  "})}},
                      {"message": {"content": json.dumps({"description": 5})}}, {}):
            with self.subTest(reply=reply), mock.patch("smstyle.vision_analysis.request", return_value=reply):
                with self.assertRaises(RuntimeError):
                    style_describe.describe(self.path)

    def test_a_server_that_is_down_is_an_error_the_caller_can_log(self):
        with mock.patch("smstyle.vision_analysis.request", side_effect=OSError("connection refused")):
            with self.assertRaises(RuntimeError):
                style_describe.describe(self.path)


if __name__ == "__main__":
    unittest.main()
