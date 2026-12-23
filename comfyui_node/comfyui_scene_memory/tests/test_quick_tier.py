"""M2q quick tier, M2g idea cap, and the writer's pick reason. No ComfyUI, GPU or queue.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_quick_tier.py
"""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
import test_chat_render as chat

from smcards import chat_render, limits, workflow_controls, writer_preview
from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent


class QuickTier(chat.FullWorkflow):
    def stages(self, writer):
        return writer.calls[1][1].get("stages")

    def test_tier_options_quick_switches_every_heavy_stage_off(self):
        stages = chat_render.tier_options("quick")["stages"]
        self.assertEqual(set(stages), set(workflow_controls.STAGE_CHOICES))
        workflow_controls.stage_values(stages)  # valid for the real controls
        self.assertEqual((stages["refine"], stages["background"], stages["detail"], stages["seedvr2"]),
                         (False, False, False, "off"))

    def test_tier_options_full_changes_nothing(self):
        self.assertEqual(chat_render.tier_options("full"), {})

    def test_unknown_tier_is_refused_before_anything_runs(self):
        for tier in ("fast", 3, ""):
            writer = chat.Writer()
            with self.assertRaises(chat_render.Refused) as caught:
                self.make(writer, tier=tier)
            self.assertEqual((caught.exception.status, writer.calls), (400, []))

    def test_quick_tier_turns_off_heavy_stages_on_the_chosen_model(self):
        writer = chat.Writer()
        result = self.full(writer, tier="quick")
        self.assertEqual(self.stages(writer), chat_render.tier_options("quick")["stages"])
        self.assertEqual(writer.calls[1][1]["locked"], chat.FULL["id"])
        self.assertEqual((result["tier"], result["model"]), ("quick", "model.safetensors"))

    def test_request_stage_choices_win_over_the_quick_defaults(self):
        writer = chat.Writer()
        self.full(writer, tier="quick", render_selection={"writer_auto": True, "stages": {"detail": True}})
        self.assertIs(self.stages(writer)["detail"], True)
        self.assertIs(self.stages(writer)["refine"], False)

    def test_quick_tier_no_model_b_by_default(self):
        writer = chat.Writer()
        self.full(writer, tier="quick")
        self.assertIs(writer.calls[1][1]["model_b"], False)
        writer = chat.Writer()
        self.full(writer, tier="quick", render_selection={"writer_auto": True, "second_model": chat.SECOND})
        self.assertNotIn("model_b", writer.calls[1][1])  # an explicit second_model is the opt-in
        writer = chat.Writer()
        self.full(writer, tier="full")
        self.assertNotIn("model_b", writer.calls[1][1])

    TURBO = {"id": "anima-full-anima-turbo-v1-2", "checkpoint": "anima-turbo-v1.2.safetensors", "enabled": True,
             "family": "Anima", "family_key": "anima", "workflow_profile": "anima-full"}
    KREA = {"id": "krea-full-x", "checkpoint": "krea.safetensors", "enabled": True, "family": "Krea 2", "family_key": "krea",
            "workflow_profile": "krea-full"}

    def tiered(self, writer, picked, turbo=True, **body):
        """The writer picks `picked` (a profile row); the turbo profile is also installed. The fake preview answers
        with the turbo checkpoint when it is asked to write for the turbo profile (render_selection locked)."""
        rows = {"model.safetensors": picked, **({self.TURBO["checkpoint"]: self.TURBO} if turbo else {})}
        original = writer.__call__

        async def call(path, payload):
            reply = await original(path, payload)
            if path == "preview" and payload["render_selection"].get("locked") == self.TURBO["id"]:
                reply = {**reply, "checkpoint": self.TURBO["checkpoint"], "render_profile": self.TURBO["id"]}
            return reply
        with mock.patch.object(chat_render, "full_profile_for", side_effect=lambda name: rows.get(name)):
            return asyncio.run(chat_render.make_image(call, self.folder, {"idea": "a woman on a boat", **body}))

    def test_quick_uses_turbo_profile(self):
        writer = chat.Writer()
        result = self.tiered(writer, {**chat.FULL, "family_key": "anima"}, tier="quick")
        self.assertEqual(writer.calls[0][1]["render_selection"], {"locked": self.TURBO["id"]})  # the writer writes for turbo
        self.assertEqual(writer.calls[1][1]["locked"], self.TURBO["id"])
        self.assertEqual((result["profile"], result["model"]), (self.TURBO["id"], self.TURBO["checkpoint"]))
        writer = chat.Writer()  # the full tier keeps the writer's own pick
        self.tiered(writer, {**chat.FULL, "family_key": "anima"}, tier="full")
        self.assertEqual(writer.calls[1][1]["locked"], chat.FULL["id"])

    def test_quick_preview_respects_a_caller_lock_and_a_missing_turbo(self):
        writer = chat.Writer()
        self.tiered(writer, {**chat.FULL, "family_key": "anima"}, tier="quick", render_selection={"locked": "anima-full-x"})
        self.assertEqual(writer.calls[0][1]["render_selection"]["locked"], "anima-full-x")
        writer = chat.Writer()
        with mock.patch.object(chat_render, "full_profile_for", side_effect=lambda name: chat.FULL if name == "model.safetensors" else None):
            self.make(writer, tier="quick")
        self.assertEqual(writer.calls[0][1]["render_selection"], {"writer_auto": True})

    def test_non_dict_render_settings_are_refused(self):
        for bad in ("x", 3, ["steps"]):
            writer = chat.Writer()
            with self.assertRaises(chat_render.Refused) as caught:
                self.full(writer, tier="quick", render_selection={"writer_auto": True, "render_settings": bad})
            self.assertEqual((caught.exception.status, writer.calls), (400, []))

    def test_quick_on_a_simple_graph_profile_reports_the_tier_used(self):
        writer = chat.Writer()
        result = self.full(writer, profile=None, tier="quick")
        self.assertEqual((result["tier"], result["tier_requested"]), ("simple", "quick"))
        self.assertIn("full-workflow", result["tier_note"])

    def test_quick_keeps_krea_and_a_missing_turbo_profile(self):
        writer = chat.Writer()
        self.tiered(writer, self.KREA, turbo=False, tier="quick")  # no turbo profile: the writer's own pick stays
        self.assertEqual(writer.calls[1][1]["locked"], self.KREA["id"])
        writer = chat.Writer()
        with mock.patch.object(chat_render, "full_profile_for", side_effect=lambda name: chat.FULL if name == "model.safetensors" else None):
            self.make(writer, tier="quick")
        self.assertEqual(writer.calls[1][1]["locked"], chat.FULL["id"])

    def test_quick_resolution_capped(self):
        writer = chat.Writer()
        self.tiered(writer, {**chat.FULL, "family_key": "anima"}, tier="quick")
        self.assertEqual(writer.calls[1][1]["render_settings"], {"width": 832, "height": 1216})
        writer = chat.Writer()
        self.tiered(writer, {**chat.FULL, "family_key": "anima"}, tier="quick",
                    render_selection={"writer_auto": True, "render_settings": {"width": 1024, "height": 1024, "steps": 9}})
        self.assertEqual(writer.calls[1][1]["render_settings"], {"width": 1024, "height": 1024, "steps": 9})  # the caller wins
        for body, picked in (({"tier": "full"}, chat.FULL), ({"tier": "quick", "turbo": False}, self.KREA)):
            writer = chat.Writer()
            self.tiered(writer, picked, **body)
            self.assertNotIn("render_settings", writer.calls[1][1])

    def test_full_tier_and_missing_tier_leave_the_plan_unchanged(self):
        for body in ({}, {"tier": "full"}):
            writer = chat.Writer()
            result = self.full(writer, **body)
            self.assertNotIn("stages", writer.calls[1][1])
            self.assertEqual(result["tier"], "full")

    def test_quick_without_a_full_profile_falls_back_to_the_simple_graph(self):
        writer = chat.Writer()
        result = self.full(writer, profile=None, tier="quick")
        self.assertNotIn("stages", writer.calls[1][1])
        self.assertEqual((result["tier"], writer.steps()), ("simple", ["preview", "plan-recipe", "render"]))

    def test_tier_survives_a_repeated_request_id(self):
        writer = chat.Writer()
        first = self.full(writer, tier="quick", request_id=chat.REQUEST)
        self.assertEqual(self.full(writer, tier="quick", request_id=chat.REQUEST), first)


class PickReason(chat.FullWorkflow):
    def make_with(self, reason):
        class Reasoning(chat.Writer):
            async def __call__(self, path, payload):
                reply = await super().__call__(path, payload)
                if path == "preview" and reason is not None:
                    reply = {**reply, "pick_reason": reason}
                return reply
        writer = Reasoning()
        return self.full(writer)

    def test_reason_is_returned_in_the_reply(self):
        self.assertEqual(self.make_with("fits a lace scene")["reason"], "fits a lace scene")

    def test_missing_or_empty_reason_does_not_fail(self):
        for reason in (None, "", "  ", 5):
            with self.subTest(reason=reason):
                self.assertEqual(self.make_with(reason)["reason"], "")

    def test_schema_asks_for_a_reason_but_only_the_id_is_required_to_parse(self):
        schema = writer_preview.pick_schema([3, 5])
        self.assertEqual(schema["properties"]["checkpoint_id"]["enum"], [3, 5])
        self.assertEqual(schema["properties"]["reason"]["type"], "string")
        self.assertIn("reason", schema["properties"])

    def test_pick_reason_parser_is_tolerant(self):
        self.assertEqual(writer_preview.pick_reason('{"checkpoint_id": 3, "reason": " good fit "}'), "good fit")
        for raw in ('{"checkpoint_id": 3}', "not json", "[]", '{"reason": 4}', ""):
            self.assertEqual(writer_preview.pick_reason(raw), "", raw)
        self.assertEqual(len(writer_preview.pick_reason(json.dumps({"reason": "x" * 900}))), 300)


class IdeaCap(chat.MakeImage):
    def test_cap_is_4000_and_lives_in_one_place(self):
        self.assertEqual(limits.IDEA_MAX_CHARS, 4000)

    def test_make_accepts_the_cap_and_refuses_one_more(self):
        self.make(chat.Writer(), idea="a" * 4000)
        writer = chat.Writer()
        with self.assertRaises(chat_render.Refused) as caught:
            self.make(writer, idea="a" * 4001)
        self.assertEqual((caught.exception.status, writer.calls), (400, []))
        self.assertIn("4,000", caught.exception.text)

    def test_preview_route_uses_the_same_cap(self):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        server = mock.Mock(routes=Routes())
        server.app.middlewares = []
        writer_preview.register_preview_routes(server)
        handler = found[("post", "/scene-memory/writer/preview")]
        body = {"profile": "Anima", "idea": "a" * 4001}
        package = base.package
        with mock.patch.object(writer_preview.BATCH_ACTIVE, "is_set", return_value=False), \
                mock.patch.object(package, "LocalWriter", mock.Mock(), create=True), \
                mock.patch.object(package, "WriterBrief", mock.Mock(), create=True), \
                mock.patch.object(package, "scene_direction", lambda *a: "", create=True):
            with self.assertRaises(web.HTTPBadRequest) as caught:
                asyncio.run(handler(mock.Mock(query={}, json=mock.AsyncMock(return_value=body))))
        self.assertIn("4,000", caught.exception.text)

    def test_page_shows_and_enforces_the_cap(self):
        html = (ROOT/"writer_preview.html").read_text(encoding="utf-8")
        for field in ("chatInput", "idea"):
            self.assertRegex(html, rf'id="{field}"[^>]*maxlength="4000"')
        self.assertNotRegex(html, r'id="(chatInput|idea)"[^>]*maxlength="2000"')


if __name__ == "__main__":
    unittest.main()
