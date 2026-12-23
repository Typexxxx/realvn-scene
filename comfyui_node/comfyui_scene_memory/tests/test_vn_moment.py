"""VN writer "moment" field: schema, rule and the preview reply. No GPU, no Ollama, nothing rendered.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_vn_moment.py
"""
import asyncio
import contextlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_anima_prompting import SETTINGS, node_module

import test_chat_render as chat

from smcards import chat_render, recipe_planner, writer_preview

ROOM = "Anima/room_00001_.png"
SPRITE = {"width": 832, "height": 1216}
WIDE = {"width": 1216, "height": 832}


def payload(**flags):
    """The Ollama request the writer builds for a brief whose settings header carries these flags."""
    header = "SceneMemorySettings " + json.dumps({**SETTINGS, **flags}) + "\n"
    return node_module().LocalWriter.payload(header + "write a scene", "m", 1, "GPU", 8192, 1024)


def brief(**settings):
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    with mock.patch.object(recipe_planner, "writer_hints", return_value=""):
        return node, node.WriterBrief().build("a kiss in a tavern", "Anima", 1, 0, 0, "selected profile",
            settings_override={**SETTINGS, **settings}, context_override={"examples": [], "guidance": []},
            prompt_only=True, faithful=True)[0]


def preview(raw, directory=None, **extra):
    """One call of the preview route against a fake Ollama that answers `raw`; returns (reply, request sent)."""
    node = node_module()
    node.library = mock.Mock()
    node.library.return_value.approved.return_value = []
    model = {"name": "m", "digest": "", "can_write": True, "supports_no_thinking": False}
    gpu = mock.Mock(active=False)
    gpu.run = mock.AsyncMock(return_value=(raw, {}))
    server = mock.Mock(routes=writer_preview.web.RouteTableDef())
    server.app.middlewares = []
    body = {"profile": "Anima", "idea": "a kiss in a tavern", "settings": SETTINGS, **extra}
    request = mock.Mock(query={}, json=mock.AsyncMock(return_value=body))
    request.transport.is_closing.return_value = False
    with (contextlib.nullcontext(directory) if directory else tempfile.TemporaryDirectory()) as directory, \
         mock.patch.object(node.folder_paths, "get_user_directory", return_value=directory), \
         mock.patch.object(writer_preview, "WriterGPU", return_value=gpu), \
         mock.patch.object(writer_preview, "installed_models", mock.AsyncMock(return_value=[model])), \
         mock.patch.object(base.package, "WriterBrief", node.WriterBrief, create=True), \
         mock.patch.object(base.package, "LocalWriter", node.LocalWriter, create=True), \
         mock.patch.object(base.package, "scene_direction", node.scene_direction, create=True):
        writer_preview.register_preview_routes(server)
        handler = next(route.handler for route in server.routes
                       if route.method == "POST" and route.path == "/scene-memory/writer/preview")
        reply = asyncio.run(handler(request))
    return json.loads(reply.text), gpu.run.await_args.args[1]


class MomentSchemaAndRule(unittest.TestCase):
    def test_schema_has_moment_first_when_asked(self):
        schema = payload(prompt_only=True, moment=True)["format"]
        self.assertEqual(list(schema["properties"]), ["moment", "prompt", "rating"])
        self.assertEqual(schema["properties"]["moment"], {"type": "string", "enum": ["talk", "event"]})
        self.assertEqual(set(schema["required"]), {"moment", "prompt", "rating"})

    def test_schema_unchanged_without_moment(self):
        schema = payload(prompt_only=True)["format"]
        self.assertEqual(list(schema["properties"]), ["prompt", "rating"])
        self.assertEqual(schema["required"], ["prompt", "rating"])

    def test_rule_only_when_asked(self):
        node, asked = brief(moment=True)
        self.assertIn(node.MOMENT_RULE, asked)
        self.assertNotIn(node.MOMENT_RULE, brief()[1])


class PreviewMoment(unittest.TestCase):
    def test_preview_returns_moment(self):
        draft, sent = preview(json.dumps({"moment": "event", "prompt": "safe, 1girl, 1boy, kiss"}), moment=True)
        self.assertEqual(draft["moment"], "event")
        self.assertEqual(list(sent["format"]["properties"]), ["moment", "prompt", "rating"])  # the model was asked
        self.assertIn("Moment rule", sent["messages"][0]["content"])

    def test_missing_or_invalid_moment_is_talk(self):
        for raw in ({"prompt": "safe, 1girl, boat"}, {"moment": "party", "prompt": "safe, 1girl, boat"},
                    {"moment": 3, "prompt": "safe, 1girl, boat"}):
            with self.subTest(raw=raw):
                self.assertEqual(preview(json.dumps(raw), moment=True)[0]["moment"], "talk")

    def test_no_moment_asked_means_no_moment_in_the_reply(self):
        for extra in ({}, {"moment": False}, {"moment": "yes"}):
            with self.subTest(extra=extra):
                draft, sent = preview(json.dumps({"moment": "event", "prompt": "safe, 1girl, boat"}), **extra)
                self.assertNotIn("moment", draft)
                self.assertEqual(list(sent["format"]["properties"]), ["prompt", "rating"])
                self.assertNotIn("Moment rule", sent["messages"][0]["content"])


class PreviewDecidedMoment(unittest.TestCase):
    def test_decided_moment_is_told_to_the_writer(self):
        for decided in ("talk", "event"):
            with self.subTest(decided):
                draft, sent = preview(json.dumps({"moment": "talk", "prompt": "safe, 1girl"}), moment=decided)
                self.assertIn(f"The moment for this turn is {decided}", sent["messages"][0]["content"])
                self.assertEqual(list(sent["format"]["properties"]), ["moment", "prompt", "sentences", "rating"])


class WordRule(unittest.TestCase):
    def test_event_words(self):
        for text in ("They KISS slowly", "she kisses him", "kissed", "kissing", "in bed", "sex", "Fuck me", "make love",
                     "thrusting", "penetrating", "blowjob", "fellatio", "cunnilingus", "cowgirl", "missionary", "doggy style",
                     "straddling him", "grinding", "cuddles", "cuddling", "a hug", "hugs her", "hugged", "hugging", "embraces",
                     "lying down together", "lie down together", "a fight", "fighting", "battle", "attacks", "punches", "punching"):
            with self.subTest(text):
                self.assertEqual(chat_render.moment_for(text), "event")

    def test_talk_otherwise(self):
        for text in ("*I knock and step into your studio* Hi Sana, I brought snacks.", "bedroom", "Thanks for the bedtime story",
                     "sextant", "skiss", "hugely", "", "A battery of questions"):
            with self.subTest(text):
                self.assertEqual(chat_render.moment_for(text), "talk")

    def test_room_line_is_ignored(self):
        self.assertEqual(chat_render.moment_for("Hi Sana.\nRoom: a bedroom with a bed and a fight poster"), "talk")


class MomentWriter(chat.Writer):
    """The Writer's routes; the preview also answers a moment when it was asked for one."""

    def __init__(self, moment=None):
        super().__init__()
        self.moment = moment

    async def __call__(self, path, payload):
        reply = await super().__call__(path, payload)
        if path == "preview" and payload.get("moment") is True and self.moment is not None:
            reply = {**reply, "moment": self.moment}
        return reply


class MakeVn(unittest.TestCase):
    """make with "vn": a word rule on the idea decides talk or event, and the picture's size and start follow."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))

    def make(self, writer, full=None, idea="a woman in a tavern", **body):
        with mock.patch.object(chat_render, "full_profile_for", return_value=full):
            return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": idea, **body}))

    def both_paths(self):
        """The simple graph (no full profile) and the full workflow."""
        return (("simple", None), ("full", chat.FULL))

    def plan_of(self, writer):
        return writer.calls[1][1]

    def size_of(self, plan):
        return {key: plan["render_settings"][key] for key in ("width", "height")}

    def test_vn_talk_renders_sprite_size(self):
        for label, full in self.both_paths():
            with self.subTest(label):
                writer = MomentWriter("event")  # the writer's answer is ignored
                result = self.make(writer, full, vn={"room": ROOM})
                self.assertEqual(writer.calls[0][1]["moment"], "talk")
                self.assertEqual(self.size_of(self.plan_of(writer)), SPRITE)
                self.assertNotIn("init_image", self.plan_of(writer))
                self.assertEqual(result["moment"], "talk")

    def test_vn_event_renders_wide_without_the_room_picture(self):
        for label, full in self.both_paths():
            with self.subTest(label):
                writer = MomentWriter("talk")  # the writer's answer is ignored
                result = self.make(writer, full, idea="they kiss in a tavern", vn={"room": ROOM})
                self.assertEqual(writer.calls[0][1]["moment"], "event")
                self.assertEqual(self.size_of(self.plan_of(writer)), WIDE)
                self.assertNotIn("init_image", self.plan_of(writer))  # the room goes in as words, not as the start picture
                self.assertEqual(result["moment"], "event")

    def test_vn_size_beats_the_quick_tier_default(self):
        writer = MomentWriter("talk")
        self.make(writer, chat.FULL, idea="they kiss", vn={"room": ROOM}, tier="quick")
        self.assertEqual(self.size_of(self.plan_of(writer)), WIDE)

    def test_vn_writer_event_answer_is_ignored(self):
        for answer in (None, "party", "", "EVENT", "event"):
            with self.subTest(answer=answer):
                writer = MomentWriter(answer)
                result = self.make(writer, vn={"room": ROOM})
                self.assertEqual(result["moment"], "talk")
                self.assertEqual(self.size_of(self.plan_of(writer)), SPRITE)
                self.assertNotIn("init_image", self.plan_of(writer))

    def test_vn_needs_room_name(self):
        for bad in ({}, {"room": ""}, {"room": "  "}, {"room": 5}, "x", ["x"], 3):
            with self.subTest(vn=bad):
                writer = MomentWriter("event")
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, vn=bad)
                self.assertEqual((caught.exception.status, writer.calls), (400, []))

    def test_no_vn_unchanged(self):
        for label, full in self.both_paths():
            with self.subTest(label):
                writer = MomentWriter("event")
                result = self.make(writer, full)
                self.assertNotIn("moment", writer.calls[0][1])
                self.assertNotIn("moment", result)
                self.assertNotIn("init_image", self.plan_of(writer))
                self.assertNotIn("render_settings", self.plan_of(writer))


class SkipTalk(MakeVn):
    def test_skip_talk_returns_talk_without_writer_call(self):
        writer = MomentWriter("event")
        result = self.make(writer, vn={"room": ROOM, "skip_talk": True})
        self.assertEqual(writer.calls, [])
        self.assertEqual(result, {"moment": "talk", "recipe_id": None, "takes_moment": True})

    def test_skip_talk_event_still_renders(self):
        writer = MomentWriter("talk")
        result = self.make(writer, idea="they kiss in a tavern", vn={"room": ROOM, "skip_talk": True})
        self.assertEqual(result["moment"], "event")
        self.assertTrue(result["recipe_id"])
        self.assertNotIn("init_image", self.plan_of(writer))

    def test_skip_talk_false_is_todays_behaviour(self):
        writer = MomentWriter("talk")
        result = self.make(writer, vn={"room": ROOM, "skip_talk": False})
        self.assertTrue(result["recipe_id"])
        self.assertEqual(result["moment"], "talk")

    def test_skip_talk_must_be_bool(self):
        for bad in ("yes", 1, None, [], {}):
            with self.subTest(skip_talk=bad):
                writer = MomentWriter("talk")
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, vn={"room": ROOM, "skip_talk": bad})
                self.assertEqual((caught.exception.status, writer.calls), (400, []))


class GivenMoment(MakeVn):
    """vn.moment ("talk" or "event") is the caller's decision and wins over the word rule."""

    def test_event_wins_over_a_talk_text(self):
        for label, full in self.both_paths():
            with self.subTest(label):
                writer = MomentWriter("talk")
                result = self.make(writer, full, vn={"room": ROOM, "moment": "event"})
                self.assertEqual(writer.calls[0][1]["moment"], "event")
                self.assertEqual(self.size_of(self.plan_of(writer)), WIDE)
                self.assertNotIn("init_image", self.plan_of(writer))  # the room goes in as words, not as the start picture
                self.assertEqual(result["moment"], "event")

    def test_talk_wins_over_an_event_text(self):
        writer = MomentWriter("event")
        result = self.make(writer, idea="they kiss in a tavern", vn={"room": ROOM, "moment": "talk"})
        self.assertEqual(writer.calls[0][1]["moment"], "talk")
        self.assertEqual(self.size_of(self.plan_of(writer)), SPRITE)
        self.assertNotIn("init_image", self.plan_of(writer))
        self.assertEqual(result["moment"], "talk")

    def test_skip_talk_follows_the_given_moment(self):
        writer = MomentWriter("talk")
        result = self.make(writer, vn={"room": ROOM, "skip_talk": True, "moment": "event"})
        self.assertEqual((result["moment"], bool(result["recipe_id"])), ("event", True))
        writer = MomentWriter("talk")
        result = self.make(writer, idea="they kiss", vn={"room": ROOM, "skip_talk": True, "moment": "talk"})
        self.assertEqual((writer.calls, result), ([], {"moment": "talk", "recipe_id": None, "takes_moment": True}))

    def test_moment_is_talk_or_event(self):
        for bad in ("party", "", "EVENT", None, 5, True, ["event"]):
            with self.subTest(moment=bad):
                writer = MomentWriter("talk")
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, vn={"room": ROOM, "moment": bad})
                self.assertEqual((caught.exception.status, writer.calls), (400, []))


if __name__ == "__main__":
    unittest.main()
