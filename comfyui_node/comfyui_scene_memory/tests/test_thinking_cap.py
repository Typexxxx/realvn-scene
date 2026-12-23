"""Soft cap on the Writer's thinking (Qwen thinking budget): stop reading the thinking at the cap, then
force the answer through /api/generate. A fake local Ollama stands in for the real one; no GPU, no ComfyUI.

    python_embeded/python.exe -B ComfyUI/custom_nodes/comfyui_scene_memory/tests/test_thinking_cap.py
"""
import asyncio
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_card_fixes as base
from test_anima_prompting import node_module

from smcards import feedback, writer_preview, writer_profiles, writer_runtime
from smcards.writer_runtime import THINK_STOP, forced_answer

ANSWER = '{"prompt": "A boat."}'
FORCED = '{"prompt": "forced"}'
CHAT = {"model": "m", "format": {"type": "object"}, "keep_alive": "1m", "stream": True,
        "options": {"num_predict": 100, "seed": 1},
        "messages": [{"role": "system", "content": " Be brief. "}, {"role": "user", "content": "a boat"}]}


def thinking(*pieces):
    return [{"message": {"role": "assistant", "content": "", "thinking": piece}, "done": False} for piece in pieces]


def answer(*pieces):
    return [*({"message": {"role": "assistant", "content": piece}, "done": False} for piece in pieces),
            {"message": {"role": "assistant", "content": ""}, "done": True}]


class FakeOllama:
    """Streams the given /api/chat events and answers /api/generate; records every request body."""

    def __init__(self, events):
        self.calls, self.events = [], events
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.calls.append((self.path, body))
                generate = self.path == "/api/generate"
                self.send_response(200)
                self.send_header("Content-Type", "application/json" if generate else "application/x-ndjson")
                self.end_headers()
                try:
                    if generate:
                        self.wfile.write(json.dumps({"response": FORCED, "done": True}).encode())
                    for event in () if generate else owner.events:
                        self.wfile.write((json.dumps(event) + "\n").encode())
                        self.wfile.flush()
                except OSError:
                    pass  # the client stopped reading, as intended

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def paths(self):
        return [path for path, _ in self.calls]


class ForcedAnswer(unittest.TestCase):
    def test_raw_chatml_prompt_with_the_thinking_closed(self):
        self.assertEqual(forced_answer(CHAT, "hmm"), {
            "model": "m", "raw": True, "think": False, "stream": False,
            "prompt": ("<|im_start|>system\nBe brief.<|im_end|>\n<|im_start|>user\na boat<|im_end|>\n"
                       "<|im_start|>assistant\n<think>\nhmm" + THINK_STOP),
            "options": {"num_predict": 100, "seed": 1}, "format": {"type": "object"}, "keep_alive": "1m"})

    def test_format_and_keep_alive_are_optional_but_zero_is_kept(self):
        bare = {"model": "m", "options": {}, "messages": [{"role": "user", "content": "x"}]}
        self.assertNotIn("format", forced_answer(bare, ""))
        self.assertNotIn("keep_alive", forced_answer(bare, ""))
        self.assertEqual(forced_answer({**bare, "keep_alive": 0}, "")["keep_alive"], 0)

    def test_other_roles_are_refused(self):
        with self.assertRaises(ValueError):
            forced_answer({**CHAT, "messages": [{"role": "assistant", "content": "x"}]}, "")


class Streaming:
    """The two behaviours shared by Ollama.chat and LocalWriter.request: cap reached, cap not reached."""

    BUDGET = 3

    def start(self, events):
        fake = FakeOllama(events)
        self.addCleanup(fake.close)
        return fake

    def test_over_the_cap_the_answer_is_forced(self):
        fake = self.start(thinking("t1", "t2", "t3", "t4", "t5") + answer(ANSWER))
        progress = mock.Mock()
        text = self.stream(fake, progress)
        self.assertEqual(text, FORCED)
        self.assertEqual(fake.paths, ["/api/chat", "/api/generate"])
        chat, generate = fake.calls[0][1], fake.calls[1][1]
        self.assertEqual(chat["options"]["num_predict"], 100 + self.BUDGET)
        self.assertEqual(CHAT["options"]["num_predict"], 100)  # the caller's payload is not touched
        self.assertTrue(generate["raw"])
        self.assertIs(generate["think"], False)
        self.assertIs(generate["stream"], False)
        self.assertEqual(generate["options"]["num_predict"], 100)
        self.assertTrue(generate["prompt"].endswith(THINK_STOP))
        self.assertIn("<think>\nt1t2t3" + THINK_STOP, generate["prompt"])
        self.assertEqual((generate["format"], generate["keep_alive"]), (CHAT["format"], "1m"))
        progress.assert_called_with(len(FORCED))

    def test_inside_the_cap_the_content_is_returned_without_a_second_call(self):
        fake = self.start(thinking("t1", "t2") + answer('{"prompt": ', '"A boat."}'))
        self.assertEqual(self.stream(fake, mock.Mock()), ANSWER)
        self.assertEqual(fake.paths, ["/api/chat"])
        self.assertEqual(fake.calls[0][1]["options"]["num_predict"], 100 + self.BUDGET)


class OllamaChat(Streaming, unittest.TestCase):
    def stream(self, fake, progress):
        ollama = writer_runtime.Ollama()
        ollama.url = fake.url
        return asyncio.run(ollama.chat(CHAT, progress, thinking_budget=self.BUDGET))

    def test_without_a_budget_nothing_changes(self):
        fake = self.start(thinking("t1", "t2", "t3", "t4") + answer(ANSWER))
        ollama = writer_runtime.Ollama()
        ollama.url = fake.url
        self.assertEqual(asyncio.run(ollama.chat(CHAT, None)), ANSWER)
        self.assertEqual(fake.paths, ["/api/chat"])
        self.assertEqual(fake.calls[0][1]["options"]["num_predict"], 100)


class LocalWriterRequest(Streaming, unittest.TestCase):
    def setUp(self):
        self.node = node_module()

    def stream(self, fake, progress):
        self.node.OLLAMA_URL = fake.url
        return self.node.LocalWriter.request("/api/chat", CHAT, progress, thinking_budget=self.BUDGET)["message"]["content"]

    def test_the_progress_callback_is_optional_when_streaming(self):
        fake = self.start(thinking("t1", "t2", "t3", "t4") + answer(ANSWER))
        self.node.OLLAMA_URL = fake.url
        reply = self.node.LocalWriter.request("/api/chat", CHAT, thinking_budget=self.BUDGET)
        self.assertEqual(reply["message"]["content"], FORCED)

    def test_write_streams_with_the_default_cap(self):
        fake = self.start(thinking("t1", "t2", "t3", "t4") + answer(ANSWER))
        self.node.OLLAMA_URL = fake.url
        with mock.patch.dict(feedback.DEFAULTS, thinking_tokens=2):
            text, = self.node.LocalWriter().write("brief", "m", 1, "CPU only", "5 minutes", 8192, 1500)
        self.assertEqual(text, FORCED)
        chat = fake.calls[0][1]
        self.assertIs(chat["stream"], True)
        self.assertEqual(chat["options"]["num_predict"], 1500 + 2)


class FakeLink:
    def __init__(self):
        self.chats, self.loaded = [], True

    async def chat(self, payload, progress, thinking_budget=None):
        self.chats.append((payload, thinking_budget))
        return "raw"

    async def request(self, path, payload=None):
        if path == "/api/generate":
            self.loaded = False
            return {}
        return {"models": [{"name": "m", "digest": "d", "size_vram": 5, "size": 5}] if self.loaded else []}


class WriterGPUBudget(unittest.TestCase):
    def run_writer(self, no_thinking, supports):
        link = FakeLink()
        with tempfile.TemporaryDirectory() as directory:
            gpu = writer_runtime.WriterGPU(Path(directory) / "marker.json", lambda: [], dict, link)
            model = {"name": "m", "digest": "d", "supports_no_thinking": supports}
            asyncio.run(gpu.run(model, {"model": "m", "think": True}, no_thinking, None, thinking_budget=7))
        return link.chats[0]

    def test_the_budget_goes_to_chat_only_when_thinking_is_on(self):
        payload, budget = self.run_writer(False, True)
        self.assertEqual((budget, "think" in payload), (7, False))
        self.assertEqual(self.run_writer(True, False)[1], 7)  # the model cannot switch thinking off
        payload, budget = self.run_writer(True, True)
        self.assertEqual((budget, payload["think"]), (None, False))


class PreviewCap(unittest.TestCase):
    """The checkpoint pick gets 256 thinking tokens and the draft the saved cap (1024 by default)."""

    def preview(self, settings=None):
        found = {}

        class Routes:
            def __getattr__(self, method):
                return lambda path: lambda handler: found.setdefault((method, path), handler)

        server = mock.Mock(routes=Routes())
        server.app.middlewares = []
        saved = {"detail": "detailed", "context_tokens": 8192, "output_tokens": 1024, "model": "m",
                 "no_thinking": False, "score_prefix": "", "model_digest": "",
                 "thinking_tokens": feedback.DEFAULTS["thinking_tokens"]}
        store = mock.Mock()
        store.settings.return_value = saved
        store.retrieve_context.return_value = {"examples": []}
        store.save_draft.return_value = "draft"
        gpu = mock.Mock(active=False)
        gpu.run = mock.AsyncMock(return_value=("raw", {}))
        builder = mock.Mock()
        builder.return_value.build.return_value = ("brief", "", "")
        registry = mock.Mock()
        registry.list.return_value = []
        registry.catalog.return_value = [{"id": 7, "name": "c.safetensors", "family": "General still",
                                          "installed": True, "category": "checkpoints"}]
        registry.default_profile.return_value = {"checkpoint_id": 7}
        registry.choose_id.return_value = (None, None, {"checkpoint_id": 7})
        registry.save.return_value = {"checkpoint": "c.safetensors", "id": "writer-x"}
        sheet = mock.Mock(**{"card_fields.return_value": {}, "model.return_value": {}})
        body = {"profile": "General still", "idea": "boat", "render_selection": {"writer_auto": True}}
        if settings is not None:
            body["settings"] = {**saved, **settings}
        request = mock.Mock(query={}, json=mock.AsyncMock(return_value=body))
        request.transport.is_closing.return_value = False
        model = [{"name": "m", "digest": "d", "can_write": True, "supports_no_thinking": False}]
        package = base.package
        with mock.patch.object(writer_preview, "WriterGPU", return_value=gpu), \
             mock.patch.object(writer_preview, "feedback_store", return_value=store), \
             mock.patch.object(writer_preview, "installed_models", mock.AsyncMock(return_value=model)), \
             mock.patch.object(writer_preview, "parse_response", return_value=({"prompt": "A boat."}, "")), \
             mock.patch.object(writer_preview, "examples_enabled", return_value=False), \
             mock.patch.object(writer_preview.model_settings, "load", return_value=sheet), \
             mock.patch.object(writer_profiles, "WriterProfiles", return_value=registry), \
             mock.patch.object(base.recipe_planner, "writer_hints", return_value=""), \
             mock.patch.object(package, "WriterBrief", builder, create=True), \
             mock.patch.object(package, "LocalWriter", mock.Mock(), create=True), \
             mock.patch.object(package, "scene_direction", lambda idea, *a: idea, create=True):
            writer_preview.register_preview_routes(server)
            asyncio.run(found[("post", "/scene-memory/writer/preview")](request))
        return gpu.run.await_args_list

    def test_pick_is_capped_at_256_and_the_draft_at_the_saved_default(self):
        pick, draft = self.preview()
        self.assertEqual(pick.args[1]["options"]["num_predict"], 192)
        self.assertEqual(pick.kwargs["thinking_budget"], writer_preview.PICK_THINKING_TOKENS)
        self.assertEqual(writer_preview.PICK_THINKING_TOKENS, 256)
        self.assertEqual(draft.kwargs["thinking_budget"], 1024)

    def test_a_trial_cap_in_the_settings_reaches_the_draft(self):
        self.assertEqual(self.preview({"thinking_tokens": 2000})[1].kwargs["thinking_budget"], 2000)

    def test_a_bad_cap_is_refused(self):
        for bad in (0, 8193, -5, "1024", 1.5, True, None):
            with self.subTest(cap=bad), self.assertRaises(writer_preview.web.HTTPBadRequest) as caught:
                self.preview({"thinking_tokens": bad})
            self.assertIn("between 1 and 8,192", caught.exception.text)


if __name__ == "__main__":
    unittest.main()
