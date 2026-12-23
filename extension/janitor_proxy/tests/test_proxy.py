import asyncio
import json
import logging
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp.test_utils import AioHTTPTestCase

import proxy

CFG = {
    "proxy_key": "PROXYKEY123",
    "openrouter_key": "ORKEY456",
    "model": "primary/model",
    "state_file": "",  # chat state stays in memory in tests
    "game": False,  # the story game has its own tests (test_proxy_game.py)
    "fallback_model": "fallback/model",
    "port": 8790,
    "comfy_url": "http://127.0.0.1:8188",
    "wait_limit_s": 60,
    "busy_wait_s": 0.3,
    "busy_poll_s": 0.01,
    "image_ttl_s": 3600,
}
AUTH = {"Authorization": "Bearer PROXYKEY123"}
BODY = {"messages": [{"role": "user", "content": "hi"}], "temperature": 0.7}


def reply(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class ProxyBase(AioHTTPTestCase):
    upstream_fn = None

    async def get_application(self):
        self.calls = []
        self.store_ttl = CFG["image_ttl_s"]

        async def up(payload, stream):
            self.calls.append((payload, stream))
            return await self.upstream_fn(payload, stream)

        async def default(payload, stream):
            return 200, reply("Hello")

        if self.upstream_fn is None:
            self.upstream_fn = default
        return proxy.make_app(dict(CFG), upstream=up)


class TestProxy(ProxyBase):
    async def test_missing_or_wrong_bearer_is_401_and_upstream_not_called(self):
        r = await self.client.post("/v1/chat/completions", json=BODY)
        self.assertEqual(r.status, 401)
        r = await self.client.post("/v1/chat/completions", json=BODY,
                                   headers={"Authorization": "Bearer nope"})
        self.assertEqual(r.status, 401)
        self.assertEqual(self.calls, [])

    async def test_nonstream_request_forwarded_and_returned(self):
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        self.assertEqual(r.status, 200)
        data = await r.json()
        self.assertEqual(data["choices"][0]["message"]["content"], "Hello")
        payload, stream = self.calls[0]
        self.assertEqual(payload["model"], "primary/model")
        self.assertEqual(payload["reasoning"], {"enabled": False})
        self.assertEqual(payload["temperature"], 0.7)
        self.assertFalse(stream)

    async def test_think_block_stripped_from_reply(self):
        async def fn(p, s):
            return 200, reply("<think>x</think>Hi")
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        data = await r.json()
        self.assertEqual(data["choices"][0]["message"]["content"], "Hi")

    async def test_stream_request_streams_chunks_unchanged(self):
        chunks = [b'data: {"a":1}\n\n', b'data: {"a":2}\n\n', b"data: [DONE]\n\n"]

        async def gen():
            for c in chunks:
                yield c

        async def fn(p, s):
            return gen()
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions",
                                   json={**BODY, "stream": True}, headers=AUTH)
        self.assertEqual(r.status, 200)
        self.assertTrue(r.headers["Content-Type"].startswith("text/event-stream"))
        self.assertEqual(await r.read(), b"".join(chunks))

    async def test_upstream_error_returned_with_status(self):
        async def fn(p, s):
            return 429, {"error": {"message": "slow down"}}
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        self.assertEqual(r.status, 429)
        self.assertEqual((await r.json())["error"]["message"], "slow down")

    async def test_config_key_never_in_logs(self):
        with self.assertLogs(level="DEBUG") as cm:
            logging.getLogger("proxy").info("probe")
            await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        text = "\n".join(rec.getMessage() for rec in cm.records)
        self.assertNotIn("ORKEY456", text)
        self.assertNotIn("PROXYKEY123", text)


class TestFallback(ProxyBase):
    async def test_fallback_model_used_when_primary_fails(self):
        async def fn(p, s):
            if p["model"] == "primary/model":
                return 429, {"error": {"message": "limit"}}
            return 200, reply("From fallback")
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        self.assertEqual(r.status, 200)
        self.assertEqual((await r.json())["choices"][0]["message"]["content"], "From fallback")
        self.assertEqual([c[0]["model"] for c in self.calls], ["primary/model", "fallback/model"])

    async def test_second_failure_returned_without_loop(self):
        async def fn(p, s):
            return 503, {"error": {"message": "down"}}
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=AUTH)
        self.assertEqual(r.status, 503)
        self.assertEqual(len(self.calls), 2)


class TestImageRoute(ProxyBase):
    def _png(self):
        d = Path(tempfile.mkdtemp())
        f = d / "a.png"
        f.write_bytes(b"\x89PNG fake")
        return f

    async def test_image_served_without_bearer_for_valid_token(self):
        token = self.app[proxy.IMAGES].add(self._png())
        r = await self.client.get(f"/img/{token}")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers["Content-Type"], "image/png")
        self.assertEqual(await r.read(), b"\x89PNG fake")

    async def test_image_served_with_png_suffix(self):
        token = self.app[proxy.IMAGES].add(self._png())
        r = await self.client.get(f"/img/{token}.png")
        self.assertEqual(r.status, 200)

    async def test_unknown_token_404(self):
        r = await self.client.get("/img/doesnotexist")
        self.assertEqual(r.status, 404)

    async def test_expired_token_404(self):
        store = proxy.ImageStore(ttl_s=1, clock=iter([0, 5]).__next__)
        self.assertIsNone(store.get(store.add(self._png())))
        token = self.app[proxy.IMAGES].add(self._png())
        self.app[proxy.IMAGES].ttl_s = 1
        self.app[proxy.IMAGES]._clock = lambda: time.time() + 10
        r = await self.client.get(f"/img/{token}")
        self.assertEqual(r.status, 404)

    async def test_token_with_path_chars_404(self):
        for bad in ("..%2f..%2fconfig.json", "a%5Cb", "..%5c..%5cconfig.json"):
            r = await self.client.get(f"/img/{bad}")
            self.assertEqual(r.status, 404, bad)

    async def test_other_routes_return_404(self):
        for path in ("/scene-memory/writer/make", "/prompt", "/view"):
            r = await self.client.get(path, headers=AUTH)
            self.assertEqual(r.status, 404, path)


class TestImageStorePersistence(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.png = self.dir / "a.png"
        self.png.write_bytes(b"png")
        self.file = self.dir / "tokens.json"

    def store(self, ttl=0, clock=None, root=None):
        kw = {"clock": clock} if clock else {}
        return proxy.ImageStore(ttl, path=self.file, root=root or self.dir, **kw)

    def test_token_survives_a_new_store_and_keeps_character(self):
        token = self.store().add(self.png, "Mira")
        self.assertEqual(self.store().get(token), self.png.resolve())
        self.assertEqual(json.loads(self.file.read_text())[token]["character"], "Mira")

    def test_ttl_zero_never_expires(self):
        times = iter([0, 10 ** 9])
        store = self.store(0, lambda: next(times))
        self.assertEqual(store.get(store.add(self.png)), self.png.resolve())

    def test_ttl_positive_expires_by_wall_clock(self):
        times = iter([100, 160])
        store = self.store(50, lambda: next(times))
        self.assertIsNone(store.get(store.add(self.png)))

    def test_broken_file_starts_empty_and_logs(self):
        self.file.write_text("{not json")
        with self.assertLogs(proxy.log, "WARNING"):
            store = self.store()
        self.assertEqual(store.get(store.add(self.png)), self.png.resolve())

    def test_entries_with_missing_or_outside_files_are_skipped(self):
        outside = Path(tempfile.mkdtemp()) / "b.png"
        outside.write_bytes(b"x")
        wide = Path(tempfile.gettempdir())
        writer = self.store(root=wide)
        token, gone, far = writer.add(self.png), writer.add(self.dir / "gone.png"), writer.add(outside)
        again = self.store()
        self.assertIsNotNone(again.get(token))
        self.assertIsNone(again.get(gone))
        self.assertIsNone(again.get(far))


class TestCors(ProxyBase):
    JAN = {"Origin": "https://janitorai.com"}

    async def test_preflight_from_janitor_allowed_without_key(self):
        r = await self.client.options("/v1/chat/completions", headers={
            **self.JAN, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type"})
        self.assertEqual(r.status, 204)
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "https://janitorai.com")
        self.assertIn("POST", r.headers["Access-Control-Allow-Methods"])
        self.assertIn("authorization", r.headers["Access-Control-Allow-Headers"].lower())
        self.assertEqual(self.calls, [])

    async def test_other_origin_gets_no_cors_headers(self):
        r = await self.client.options("/v1/chat/completions", headers={
            "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        self.assertNotIn("Access-Control-Allow-Origin", r.headers)

    async def test_post_and_401_carry_cors_header_for_janitor(self):
        async def fn(p, s):
            return 200, reply("Hi")
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", json=BODY, headers=self.JAN)
        self.assertEqual(r.status, 401)
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "https://janitorai.com")
        r = await self.client.post("/v1/chat/completions", json=BODY, headers={**AUTH, **self.JAN})
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "https://janitorai.com")

    async def test_request_line_logged_without_image_token(self):
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.client.get("/img/SECRETTOKEN")
        text = "\n".join(cm.output)
        self.assertIn("GET /img/<token> 404", text)
        self.assertNotIn("SECRETTOKEN", text)


class TestLoraTagInRequest(ProxyBase):
    MSGS = [{"role": "user", "content": "#lora old"},
            {"role": "assistant", "content": "#lora bot"},
            {"role": "user", "content": "go to the beach #lora sundress"}]

    async def test_tag_only_read_from_last_user_message(self):
        msgs, alias = proxy.strip_lora_tag(self.MSGS)
        self.assertEqual(alias, "sundress")
        self.assertEqual([m["content"] for m in msgs],
                         ["#lora old", "#lora bot", "go to the beach"])
        self.assertEqual(self.MSGS[2]["content"], "go to the beach #lora sundress")
        plain = self.MSGS[:2] + [{"role": "user", "content": "plain"}]
        msgs, alias = proxy.strip_lora_tag(plain)
        self.assertIsNone(alias)
        self.assertEqual(msgs, plain)

    async def test_tag_stripped_from_text_sent_upstream(self):
        r = await self.client.post("/v1/chat/completions", headers=AUTH,
                                   json={"messages": self.MSGS})
        self.assertEqual(r.status, 200)
        sent = self.calls[0][0]["messages"]
        self.assertEqual(sent[2]["content"].partition("\n\n")[0], "[Player message]\ngo to the beach")
        self.assertNotIn("#lora", sent[2]["content"])
        self.assertEqual(sent[0]["content"], "#lora old")


SCENE = ("*She leans against the doorframe and smiles at you slowly.* The rain taps on the "
         "window while she steps closer, her wet hair clinging to her shoulders.")
FWD = {**AUTH, "X-Forwarded-Host": "host.example", "X-Forwarded-Proto": "https"}
MSGS = [{"role": "user", "content": "Meet me at the door"}]


def sse(text):
    return f"data: {json.dumps({'choices': [{'delta': {'content': text}}]})}\n\n".encode()


class FakeComfy:
    def __init__(self, out_dir, states=("rendering", "complete"), make_exc=None):
        self.calls, self.states, self.make_exc, self.import_exc = [], list(states), make_exc, None
        Path(out_dir, "a.png").write_bytes(b"png")

    async def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if path.endswith("/characters/import"):
            if self.import_exc:
                raise self.import_exc
            return {"id": body["name"]}
        if method == "POST":
            if self.make_exc:
                raise self.make_exc
            return {"recipe_id": "r1"}
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return {"state": state, "images": ["a.png"]} if state == "complete" else {"state": state}

    def makes(self):
        return [c for c in self.calls if c[1] == "/scene-memory/writer/make"]


class RenderBase(AioHTTPTestCase):
    wait_limit = 5
    comfy_kwargs = {}

    def extra_cfg(self, out):
        return {}

    reply = SCENE + "\n\nWhat do you do?"

    async def get_application(self):
        out = tempfile.mkdtemp()
        cfg = {**CFG, "comfy_output_dir": out, "poll_s": 0.01, "busy_wait_s": 0.3, "busy_poll_s": 0.01, "wait_limit_s": self.wait_limit}
        cfg.update(self.extra_cfg(out))
        self.comfy = FakeComfy(out, **self.comfy_kwargs)
        self.upstream_fn = self.default_upstream

        async def up(payload, stream):
            return await self.upstream_fn(payload, stream)
        return proxy.make_app(cfg, upstream=up, comfy=self.comfy)

    async def default_upstream(self, payload, stream):
        return 200, reply(self.reply)

    async def ask(self, **extra):
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS, **extra})
        return r.status, await r.json()


class TestRender(RenderBase):
    async def test_image_appended_when_ready(self):
        status, data = await self.ask()
        content = data["choices"][0]["message"]["content"]
        m = re.search(r"\n\n!\[scene\]\(https://host.example/img/([\w-]+)\)$", content)
        self.assertTrue(m, content)
        self.assertTrue(content.startswith(self.reply))
        self.assertIsNotNone(self.app[proxy.IMAGES].get(m.group(1)))

    async def test_make_call_uses_quick_tier_only(self):
        await self.ask()
        body = self.comfy.makes()[0][2]
        self.assertEqual(body["tier"], "quick")
        self.assertEqual(body["request_id"], proxy.messages_hash(MSGS))
        self.assertRegex(body["request_id"], r"^[0-9a-f]{32}$")
        self.assertIn(SCENE, body["idea"])
        self.assertIn("Meet me at the door", body["idea"])
        self.assertLessEqual(len(body["idea"]), proxy.IDEA_MAX)
        self.assertEqual(self.comfy.makes()[0][1], "/scene-memory/writer/make")

    async def test_same_messages_hash_renders_once(self):
        _, first = await self.ask()
        _, second = await self.ask()
        self.assertEqual(len(self.comfy.makes()), 1)
        self.assertEqual(first["choices"][0]["message"]["content"],
                         second["choices"][0]["message"]["content"])
        self.assertIn("![scene](", second["choices"][0]["message"]["content"])

    async def test_stream_gets_image_chunk_before_done(self):
        async def fn(p, s):
            async def gen():
                yield sse(SCENE + "\n\n")
                yield sse("Bye")
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS, "stream": True})
        body = (await r.read()).decode()
        self.assertTrue(body.endswith("data: [DONE]\n\n"))
        self.assertLess(body.index("![scene](https://host.example/img/"), body.index("[DONE]"))
        self.assertIn(sse("Bye").decode(), body)

    async def test_render_waits_for_the_end_of_the_reply(self):
        """The hidden block comes last and says what the picture shows: nothing is drawn before the reply ends."""
        gate = asyncio.Event()

        async def fn(p, s):
            async def gen():
                yield sse(SCENE + "\n\n")
                await gate.wait()
                yield sse("Bye")
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS, "stream": True})
        await r.content.readany()
        await asyncio.sleep(0.2)
        self.assertEqual(self.comfy.makes(), [])
        gate.set()
        await r.read()
        self.assertEqual(len(self.comfy.makes()), 1)


class TestCardSync(RenderBase):
    SYSTEM = {"role": "system", "content": "Name: Lyra\nAppearance: silver hair"}

    async def post(self):
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": [self.SYSTEM] + MSGS})
        return r.status, await r.json()

    async def test_card_synced_once_per_process(self):
        await self.post()
        await self.post()
        await asyncio.sleep(0.05)
        imports = [c for c in self.comfy.calls if c[1] == "/scene-memory/characters/import"]
        self.assertEqual(len(imports), 1)
        self.assertEqual(imports[0][2]["name"], "Lyra")

    async def test_sync_failure_does_not_break_reply(self):
        self.comfy.import_exc = proxy.ComfyError(500)
        status, data = await self.post()
        self.assertEqual(status, 200)
        self.assertTrue(data["choices"][0]["message"]["content"].startswith(self.reply))


class TestPinnedLoras(RenderBase):
    async def ask_with(self, text):
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": [{"role": "user", "content": text}]})
        return r.status, await r.json()

    async def test_lora_tag_sent_as_pinned_loras(self):
        await self.ask_with("Meet me at the door #lora sundress")
        body = self.comfy.makes()[0][2]
        self.assertEqual(body["pinned_loras"], ["sundress"])
        self.assertNotIn("#lora", body["idea"])

    async def test_no_tag_sends_no_pinned_loras(self):
        await self.ask_with("Meet me at the door")
        self.assertNotIn("pinned_loras", self.comfy.makes()[0][2])

    async def test_unknown_alias_still_renders_without_lock(self):
        # The node ignores an unknown alias and renders; the fake answers the same way.
        status, data = await self.ask_with("Meet me at the door #lora nosuchthing")
        self.assertEqual(status, 200)
        self.assertIn("![scene](", data["choices"][0]["message"]["content"])

    async def test_changed_lock_gets_a_new_request_id(self):
        await self.ask_with("Meet me #lora one")
        await self.ask_with("Meet me #lora one")
        await self.ask_with("Meet me #lora two")
        await self.ask_with("Meet me")
        ids = [c[2]["request_id"] for c in self.comfy.makes()]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3)


class TestStaticImage(RenderBase):
    def extra_cfg(self, out):
        self.png = Path(out, "static.png")
        self.png.write_bytes(b"png")
        return {"test_image": str(self.png)}

    async def test_static_image_appended_and_no_make_call(self):
        _, data = await self.ask()
        content = data["choices"][0]["message"]["content"]
        m = re.search(r"\n\n!\[scene\]\(https://host.example/img/([\w-]+)\)$", content)
        self.assertTrue(m, content)
        self.assertEqual(self.app[proxy.IMAGES].get(m.group(1)), self.png.resolve())
        self.assertEqual(self.comfy.calls, [])

    async def test_static_image_on_every_reply_even_without_scene(self):
        async def fn(p, s):
            return 200, reply("Hello")
        self.upstream_fn = fn
        _, data = await self.ask()
        self.assertIn("![scene](", data["choices"][0]["message"]["content"])

    async def test_static_image_in_stream_before_done(self):
        async def fn(p, s):
            async def gen():
                yield sse("Hi")
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS, "stream": True})
        body = (await r.read()).decode()
        self.assertLess(body.index("![scene](https://host.example/img/"), body.index("[DONE]"))
        self.assertEqual(self.comfy.calls, [])


class TestRecording(RenderBase):
    def extra_cfg(self, out):
        self.rec = Path(out, "rec")
        return {"record_dir": str(self.rec)}

    async def test_bodies_recorded_up_to_three_without_headers(self):
        for i in range(5):
            await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": [{"role": "user", "content": f"m{i}"}]})
        files = sorted(p.name for p in self.rec.iterdir())
        self.assertEqual(files, ["janitor_1.json", "janitor_2.json", "janitor_3.json"])
        saved = json.loads((self.rec / "janitor_1.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["messages"][0]["content"], "m0")
        for p in self.rec.iterdir():
            self.assertNotIn("PROXYKEY123", p.read_text(encoding="utf-8"))

    async def test_nothing_recorded_when_unauthorized(self):
        await self.client.post("/v1/chat/completions", json=BODY)
        self.assertFalse(self.rec.exists())


class TestStreamLineHandling(RenderBase):
    def extra_cfg(self, out):
        Path(out, "s.png").write_bytes(b"png")
        return {"test_image": str(Path(out, "s.png"))}

    async def stream(self, chunks):
        async def fn(p, s):
            async def gen():
                for c in chunks:
                    yield c
            return gen()
        self.upstream_fn = fn
        r = await self.client.post("/v1/chat/completions", headers=FWD,
                                   json={"messages": MSGS, "stream": True})
        return (await r.read()).decode()

    @staticmethod
    def deltas(body):
        out = []
        for line in body.split("\n"):
            if line.startswith("data: {"):
                out.append(json.loads(line[6:])["choices"][0]["delta"].get("content", ""))
        return out

    async def test_think_block_split_over_chunks_never_reaches_client(self):
        body = await self.stream([sse("A"), sse("<thi"), sse("nk>secret reas"), sse("oning</th"),
                                  sse("ink>Hello"), b"data: [DONE]\n\n"])
        self.assertNotIn("secret", body)
        self.assertNotIn("think", body)
        self.assertEqual("".join(self.deltas(body)).split("\n")[0], "AHello")

    async def test_chunk_split_inside_a_line_is_rejoined(self):
        line = sse("Hi there")
        body = await self.stream([line[:10], line[10:], b"data: [DONE]\n\n"])
        self.assertIn(line.decode(), body)

    async def test_done_split_across_chunks_still_gets_image_before_it(self):
        body = await self.stream([sse("Hi"), b"data: [DO", b"NE]\n\n"])
        self.assertTrue(body.endswith("data: [DONE]\n\n"))
        self.assertLess(body.index("![scene]("), body.index("[DONE]"))

    async def test_partial_tag_prefix_at_end_is_not_lost(self):
        body = await self.stream([sse("a <"), b"data: [DONE]\n\n"])
        self.assertEqual("".join(self.deltas(body)).split("\n")[0], "a <")


class TestRenderTtl(RenderBase):
    def extra_cfg(self, out):
        return {"image_ttl_s": 1}

    async def test_expired_render_is_not_reused(self):
        await self.ask()
        self.assertEqual(len(self.comfy.makes()), 1)
        await asyncio.sleep(1.1)
        _, data = await self.ask()
        self.assertEqual(len(self.comfy.makes()), 2)
        self.assertIn("![scene](", data["choices"][0]["message"]["content"])


class TestRenderTtlZero(RenderBase):
    def extra_cfg(self, out):
        return {"image_ttl_s": 0}

    async def test_finished_render_is_reused_when_links_never_expire(self):
        await self.ask()
        await asyncio.sleep(0.05)
        await self.ask()
        self.assertEqual(len(self.comfy.makes()), 1)


class TestCharacterInIdea(RenderBase):
    CARD = ("<Lyra's Persona>Backstory:\n<Lyra>\nLyra name: Lyra\n\nAppearance:\n\nHair: Silver, long\n\n"
            "Eyes: Green\n\nOutfit: Black cloak\n\nPersonality:\n\nTags: bold\n</Lyra></Lyra's Persona>\n"
            "<UserPersona>Tom is tall.</UserPersona>")

    async def idea_for(self, last_user, system=None):
        msgs = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": last_user}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)
        return self.comfy.makes()[0][2]["idea"]

    async def test_idea_starts_with_character_line(self):
        idea = await self.idea_for("Meet me at the door", self.CARD)
        self.assertTrue(idea.startswith("Lyra: Hair: Silver, long; Eyes: Green; outfit: Black cloak\n\n"), idea[:90])
        self.assertIn(SCENE, idea)
        self.assertIn("Meet me at the door", idea)
        self.assertNotIn("Tom", idea)

    async def test_scene_is_trimmed_not_the_character(self):
        idea = await self.idea_for("x" * 5000, self.CARD)
        self.assertEqual(len(idea), proxy.IDEA_MAX)
        self.assertIn("outfit: Black cloak", idea)
        self.assertIn(SCENE[:40], idea)

    async def test_character_line_is_capped(self):
        card = self.CARD.replace("Eyes: Green", "Eyes: " + "g" * 3000)
        idea = await self.idea_for("hi", card)
        line = idea.split("\n\n")[0]
        self.assertLessEqual(len(line), 600)
        self.assertTrue(line.endswith("outfit: Black cloak"))

    async def test_no_card_idea_unchanged(self):
        idea = await self.idea_for("Meet me at the door")
        self.assertTrue(idea.startswith(SCENE))


class TestRenderWaitLimit(RenderBase):
    wait_limit = 0.2
    comfy_kwargs = {"states": ("rendering",)}

    async def test_reply_sent_without_image_after_wait_limit(self):
        status, data = await self.ask()
        self.assertEqual(status, 200)
        self.assertEqual(data["choices"][0]["message"]["content"], self.reply)


class TestRenderFailures(RenderBase):
    comfy_kwargs = {"states": ("failed",)}

    async def test_render_failure_leaves_reply_intact(self):
        _, data = await self.ask()
        self.assertEqual(data["choices"][0]["message"]["content"], self.reply)

    async def test_make_error_leaves_reply_intact(self):
        self.comfy.make_exc = RuntimeError("refused")
        _, data = await self.ask()
        self.assertEqual(data["choices"][0]["message"]["content"], self.reply)


class TestComfyBusy(RenderBase):
    async def test_comfy_busy_503_leaves_reply_intact(self):
        self.comfy.make_exc = proxy.ComfyError(503)
        status, data = await self.ask()
        self.assertEqual(status, 200)
        self.assertEqual(data["choices"][0]["message"]["content"], self.reply)


class TestRenderFailureReason(RenderBase):
    async def test_render_failure_logs_the_node_reason(self):
        # Seen live: renders failed for an hour with only "ComfyError 400" in the log.
        self.comfy.make_exc = proxy.ComfyError(400, "Input exceeds the conservative context budget.\nmore")
        with self.assertLogs(proxy.log, "WARNING") as logs:
            await self.ask()
        self.assertIn("400 Input exceeds the conservative context budget. more", "\n".join(logs.output))


class TestSceneLast(RenderBase):
    async def last(self, headers=FWD):
        r = await self.client.get("/v1/scene/last", headers=headers)
        return r.status, await r.json()

    async def test_needs_bearer(self):
        r = await self.client.get("/v1/scene/last")
        self.assertEqual(r.status, 401)

    async def test_none_before_any_render(self):
        status, data = await self.last()
        self.assertEqual((status, data["state"]), (200, "none"))

    async def test_ok_after_a_render(self):
        await self.ask()
        self.assertEqual((await self.last())[1]["state"], "ok")

    async def test_failed_reports_node_reason(self):
        self.comfy.make_exc = proxy.ComfyError(400, "Input exceeds the budget.")
        await self.ask()
        _, data = await self.last()
        self.assertEqual((data["state"], data["reason"]), ("failed", "Input exceeds the budget."))
        self.assertAlmostEqual(data["at"], time.time(), delta=30)

    async def test_failed_without_reason_names_the_exception_type(self):
        self.comfy.make_exc = RuntimeError("secret upstream body")
        await self.ask()
        _, data = await self.last()
        self.assertEqual((data["state"], data["reason"]), ("failed", "RuntimeError"))


class TestTokenCharacter(RenderBase):
    def extra_cfg(self, out):
        self.tokens = Path(out) / "tokens.json"
        return {"image_tokens_file": str(self.tokens)}

    async def test_render_token_stores_character_name(self):
        msgs = [{"role": "system", "content": TestCharacterInIdea.CARD}, *MSGS]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        await r.json()
        self.assertEqual([v["character"] for v in json.loads(self.tokens.read_text()).values()], ["Lyra"])


class TestRenderHelpers(unittest.TestCase):
    def test_only_loopback_comfy_url_allowed(self):
        for url in ("http://example.com:8188", "http://192.168.1.5:8188", "http://127.0.0.1.evil.com"):
            with self.assertRaises(ValueError):
                proxy.make_app({**CFG, "comfy_url": url}, upstream=lambda *a: None)
        proxy.make_app({**CFG, "comfy_url": "http://localhost:8188"}, upstream=lambda *a: None)

    def test_missing_test_image_refuses_to_start(self):
        with self.assertRaises(ValueError):
            proxy.make_app({**CFG, "test_image": "C:/nope/missing.png"},
                           upstream=lambda *a: None, comfy=lambda *a: None)

    def test_append_image(self):
        self.assertEqual(proxy.append_image("Hi", "https://h/img/t"), "Hi\n\n![scene](https://h/img/t)")

    def test_append_image_formats(self):
        self.assertEqual(proxy.append_image("Hi", "https://h/img/t", "html"),
                         'Hi\n\n<img src="https://h/img/t.png" alt="scene">')
        both = proxy.append_image("Hi", "https://h/img/t", "all")
        for n, fmt in enumerate(proxy.IMAGE_FORMATS, 1):
            self.assertIn(f"{n}. " + proxy.IMAGE_FORMATS[fmt].format(url="https://h/img/t"), both)
        with self.assertRaises(KeyError):
            proxy.append_image("Hi", "https://h/img/t", "nope")

    def test_messages_hash_is_stable_and_role_content_only(self):
        a = proxy.messages_hash([{"role": "user", "content": "x", "name": "n"}])
        b = proxy.messages_hash([{"content": "x", "role": "user"}])
        self.assertEqual(a, b)
        self.assertEqual(len(a), 32)
        self.assertNotEqual(a, proxy.messages_hash([{"role": "user", "content": "y"}]))


class TestConfig(unittest.TestCase):
    def _write(self, **over):
        d = tempfile.mkdtemp()
        p = Path(d) / "config.json"
        p.write_text(json.dumps({**CFG, **over}), encoding="utf-8")
        return p

    def test_empty_model_refuses_to_start(self):
        with self.assertRaises(SystemExit):
            proxy.load_config(self._write(model=""))

    def test_empty_openrouter_key_refuses_to_start(self):
        with self.assertRaises(SystemExit):
            proxy.load_config(self._write(openrouter_key=""))

    def test_empty_proxy_key_is_generated_and_saved(self):
        p = self._write(proxy_key="")
        cfg = proxy.load_config(p)
        self.assertGreaterEqual(len(cfg["proxy_key"]), 32)
        self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["proxy_key"], cfg["proxy_key"])


if __name__ == "__main__":
    unittest.main()
