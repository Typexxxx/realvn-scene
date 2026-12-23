"""One request in, a queued image out. Nothing is written by a model or rendered here.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_chat_render.py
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

from smcards import chat_render

REQUEST = "cd" * 16
DRAFT = "ab" * 16


class Writer:
    """Stands in for the Writer's own routes."""

    def __init__(self, fail=None, draft_id=DRAFT):
        self.calls, self.fail, self.draft_id = [], dict(fail or {}), draft_id

    async def __call__(self, path, payload):
        self.calls.append((path, payload))
        step = path.rsplit("/", 1)[-1]
        if step in self.fail:
            raise self.fail.pop(step)
        if path == "preview":
            await asyncio.sleep(0)
            draft = {"prompt": "score_8, safe, 1girl, boat", "render_profile": "writer-abc", "checkpoint": "model.safetensors"}
            if self.draft_id is not None:
                draft["draft_id"] = self.draft_id
            return draft
        if path == "plan-recipe":
            return {"id": f"{len(self.calls):032x}", "checkpoint": "model.safetensors"}
        return {"prompt_id": "queued"}

    def steps(self):
        return [path.rsplit("/", 1)[-1] for path, _ in self.calls]


class MakeImage(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=base.TEMP))

    def make(self, writer, **body):
        return asyncio.run(chat_render.make_image(writer, self.folder, {"idea": "a woman on a boat", **body}))

    def test_one_request_previews_plans_and_queues_in_order(self):
        writer = Writer()
        result = self.make(writer, seed=7)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render"])
        preview, plan, render = [payload for _, payload in writer.calls]
        self.assertEqual((preview["profile"], preview["idea"], preview["seed"], preview["render_selection"]),
                         ("Anima", "a woman on a boat", 7, {"writer_auto": True}))
        self.assertEqual((plan["scene"], plan["writer_profile"], plan["seed"], plan["modality"]),
                         ("score_8, safe, 1girl, boat", "writer-abc", 7, "image"))
        self.assertEqual(plan.get("draft_id"), DRAFT)
        self.assertEqual(writer.calls[2][0], f"recipes/{result['recipe_id']}/render")
        self.assertEqual((result["prompt"], result["checkpoint"]), ("score_8, safe, 1girl, boat", "model.safetensors"))

    def test_a_preview_without_draft_id_can_still_plan(self):
        writer = Writer(draft_id=None)
        self.make(writer)
        self.assertNotIn("draft_id", writer.calls[1][1])

    def test_a_repeated_request_id_writes_and_plans_once(self):
        writer = Writer()
        first = self.make(writer, request_id=REQUEST)
        writer.draft_id = "ef" * 16
        second = self.make(writer, request_id=REQUEST)
        self.assertEqual(first, second)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render", "render"])
        self.assertEqual(writer.calls[1][1].get("draft_id"), DRAFT)

    def test_a_failed_submit_is_resent_for_the_same_recipe(self):
        writer = Writer(fail={"render": chat_render.Refused(409, "Pause the active batch.")})
        with self.assertRaises(chat_render.Refused):
            self.make(writer, request_id=REQUEST)
        result = self.make(writer, request_id=REQUEST)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render", "render"])
        self.assertEqual(writer.calls[2][0], writer.calls[3][0])
        self.assertIn(result["recipe_id"], writer.calls[3][0])

    def test_a_busy_render_step_is_reported_as_retryable(self):
        # The chat drops its request ID on a 4xx, which would write and plan a second time.
        writer = Writer(fail={"render": chat_render.Refused(409, "Pause the active batch.")})
        with self.assertRaises(chat_render.Refused) as caught:
            self.make(writer, request_id=REQUEST)
        self.assertEqual((caught.exception.status, caught.exception.text), (503, "Pause the active batch."))

    def test_a_refusal_keeps_its_status_and_message(self):
        writer = Writer(fail={"preview": chat_render.Refused(409, "A preview is already running.")})
        with self.assertRaises(chat_render.Refused) as caught:
            self.make(writer)
        self.assertEqual((caught.exception.status, caught.exception.text), (409, "A preview is already running."))

    def test_bad_input_is_refused_before_anything_runs(self):
        for body in ({"idea": "  "}, {"idea": "a" * 4001}, {"idea": 3}, {"seed": -1}, {"request_id": "../x"}):
            with self.subTest(body=list(body)):
                writer = Writer()
                with self.assertRaises(chat_render.Refused) as caught:
                    self.make(writer, **body)
                self.assertEqual((caught.exception.status, writer.calls), (400, []))


FULL = {"id": "anima-full-model-a", "checkpoint": "model.safetensors", "enabled": True, "family": "Anima", "workflow_profile": "anima-full"}
SECOND = {"model": "b.safetensors", "loras": [["x.safetensors", 0.5]], "start_fraction": 0.5}


class FullWorkflow(MakeImage):
    """The writer's pick matches an enabled anima-full profile: plan on it, render through the full graph."""

    def full(self, writer, profile=FULL, **body):
        with mock.patch.object(chat_render, "full_profile_for", return_value=profile) as found:
            result = self.make(writer, **body)
        self.found = found
        return result

    def test_a_matching_full_profile_is_locked_and_the_writer_profile_dropped(self):
        writer = Writer()
        result = self.full(writer, seed=7)
        self.found.assert_called_once_with("model.safetensors")
        plan = writer.calls[1][1]
        self.assertEqual((plan["locked"], plan["scene"], plan["seed"], plan["max_loras"]), (FULL["id"], "score_8, safe, 1girl, boat", 7, 5))
        self.assertEqual(plan.get("draft_id"), DRAFT)
        self.assertNotIn("writer_profile", plan)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render"])
        self.assertEqual((result["profile"], result["model"], result["second_model"]), (FULL["id"], "model.safetensors", None))
        self.assertIn(FULL["id"], result["checkpoint"])
        self.assertIn("model.safetensors", result["checkpoint"])

    def test_no_enabled_full_profile_keeps_the_simple_graph_plan(self):
        writer = Writer()
        result = self.full(writer, profile=None, seed=7, render_selection={"writer_auto": True, "second_model": SECOND})
        plan = writer.calls[1][1]
        self.assertEqual((plan["writer_profile"], plan["mode"]), ("writer-abc", "AI"))
        for key in ("locked", "second_model", "render_settings", "stages"):
            self.assertNotIn(key, plan)
        self.assertEqual((result["checkpoint"], set(result)), ("model.safetensors", {"recipe_id", "prompt", "checkpoint", "tier", "reason", "idea", "created", "look"}))

    def test_second_model_reaches_the_plan_and_the_reply_names_b(self):
        writer = Writer()
        result = self.full(writer, render_selection={"writer_auto": True, "second_model": SECOND})
        self.assertEqual(writer.calls[1][1]["second_model"], SECOND)
        self.assertEqual(result["second_model"], "b.safetensors")
        self.assertIn("b.safetensors", result["checkpoint"])

    def test_render_settings_and_stages_reach_the_plan(self):
        writer = Writer()
        self.full(writer, render_selection={"writer_auto": True, "render_settings": {"steps": 9}, "stages": {"seedvr2": "off"}})
        plan = writer.calls[1][1]
        self.assertEqual((plan["render_settings"], plan["stages"]), ({"steps": 9}, {"seedvr2": "off"}))
        self.assertNotIn("second_model", plan)

    def test_a_bad_second_model_is_refused_before_anything_runs(self):
        writer = Writer()
        with self.assertRaises(chat_render.Refused) as caught:
            self.full(writer, render_selection={"writer_auto": True, "second_model": {"model": 3}})
        self.assertEqual((caught.exception.status, writer.calls), (400, []))

    def test_a_repeated_request_id_plans_once_and_keeps_the_names(self):
        writer = Writer()
        first = self.full(writer, request_id=REQUEST)
        second = self.full(writer, request_id=REQUEST)
        self.assertEqual(first, second)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render", "render"])

    def test_busy_render_is_retryable_and_reuses_the_recipe(self):
        writer = Writer(fail={"render": chat_render.Refused(409, "Pause the active batch.")})
        with self.assertRaises(chat_render.Refused) as caught:
            self.full(writer, request_id=REQUEST)
        self.assertEqual(caught.exception.status, 503)
        self.full(writer, request_id=REQUEST)
        self.assertEqual(writer.steps(), ["preview", "plan-recipe", "render", "render"])


class FindFullProfile(unittest.TestCase):
    ROWS = [
        {"id": "anima-full", "checkpoint": "Miao.safetensors", "enabled": True},
        {"id": "anima-full-a", "checkpoint": "a.safetensors", "enabled": True, "workflow_profile": "anima-full"},
        {"id": "anima-full-b", "checkpoint": "b.safetensors", "enabled": False, "workflow_profile": "anima-full"},
        {"id": "anima-baseline", "checkpoint": "c.safetensors", "enabled": True},
        {"id": "anima-local-1", "checkpoint": "d.safetensors", "enabled": True, "workflow_profile": "anima-baseline"},
    ]

    def find(self, name):
        with mock.patch.object(chat_render.render_profiles, "profiles", return_value=self.ROWS):
            return chat_render.full_profile_for(name)

    def test_enabled_full_profiles_match_by_model_file(self):
        self.assertEqual(self.find("Miao.safetensors")["id"], "anima-full")
        self.assertEqual(self.find("a.safetensors")["id"], "anima-full-a")

    def test_disabled_other_or_unknown_models_do_not_match(self):
        for name in ("b.safetensors", "c.safetensors", "d.safetensors", "zzz.safetensors", ""):
            self.assertIsNone(self.find(name), name)


class MakeRoute(unittest.TestCase):
    def route(self, writer):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        user = tempfile.mkdtemp(dir=base.TEMP)
        with mock.patch.object(chat_render.folder_paths, "get_user_directory", lambda: user):
            chat_render.register_chat_routes(mock.Mock(routes=Routes()), writer)
        return found[("post", "/scene-memory/writer/make")]

    @staticmethod
    def request(body):
        return mock.Mock(json=mock.AsyncMock(return_value=body))

    def test_the_route_returns_the_result(self):
        reply = asyncio.run(self.route(Writer())(self.request({"idea": "a boat"})))
        self.assertEqual((reply.status, json.loads(reply.text)["prompt"]), (200, "score_8, safe, 1girl, boat"))

    def test_a_refusal_becomes_the_same_reply(self):
        writer = Writer(fail={"preview": chat_render.Refused(409, "Writer busy.")})
        reply = asyncio.run(self.route(writer)(self.request({"idea": "a boat"})))
        self.assertEqual((reply.status, reply.text), (409, "Writer busy."))

    def test_two_copies_of_one_request_write_once(self):
        writer = Writer()
        handler = self.route(writer)

        async def both():
            body = {"idea": "a boat", "request_id": REQUEST}
            return await asyncio.gather(handler(self.request(body)), handler(self.request(body)))

        first, second = asyncio.run(both())
        self.assertEqual(first.text, second.text)
        self.assertEqual(writer.steps().count("preview"), 1)


if __name__ == "__main__":
    unittest.main()
