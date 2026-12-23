import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import face
import proxy
from test_proxy import CFG, FWD, MSGS, SCENE, FakeComfy, RenderBase, sse

TAG_NEW = "[scene: new; face: joy]\n"


class FaceComfy(FakeComfy):
    face_exc = None

    async def __call__(self, method, path, body):
        if method == "POST" and path.endswith("/face"):
            self.calls.append((method, path, body))
            if self.face_exc:
                raise self.face_exc
            return {"prompt_id": "p1"}
        return await super().__call__(method, path, body)

    def faces(self):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith("/face")]


class FaceBase(RenderBase):
    async def get_application(self):
        out = tempfile.mkdtemp()
        cfg = {**CFG, "comfy_output_dir": out, "poll_s": 0.01, "wait_limit_s": 5, **self.extra_cfg(out)}
        self.comfy, self.seen = FaceComfy(out), []
        self.upstream_fn = self.default_upstream

        async def up(payload, stream):
            self.seen.append(payload)
            return await self.upstream_fn(payload, stream)
        return proxy.make_app(cfg, upstream=up, comfy=self.comfy)

    async def turn(self, text, n=1, stream=False):
        """Turn n of one chat: the first message stays the same, so the chat key is the same."""
        msgs = list(MSGS)
        for i in range(1, n):
            msgs += [{"role": "assistant", "content": f"a{i}"}, {"role": "user", "content": f"u{i}"}]
        self.reply = text
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs, "stream": stream})
        return r.status, (await r.read() if stream else await r.json())

    @staticmethod
    def content(data):
        return data["choices"][0]["message"]["content"]


class TestFaces(FaceBase):
    async def test_tag_stripped_and_expression_in_idea(self):
        _, data = await self.turn(TAG_NEW + SCENE + "\n\nWhat do you do?")
        content = self.content(data)
        self.assertNotIn("[scene:", content)
        self.assertTrue(content.startswith(SCENE))
        self.assertIn("![scene](", content)
        idea = self.comfy.makes()[0][2]["idea"]
        self.assertIn("Expression: " + face.PHRASES["joy"], idea)
        self.assertLessEqual(len(idea), proxy.IDEA_MAX)

    async def test_a_refused_render_logs_the_status(self):
        self.comfy.make_exc = proxy.ComfyError(409)
        with self.assertLogs("proxy", level="WARNING") as cm:
            await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        self.assertTrue(any("409" in line for line in cm.output), cm.output)

    async def test_instruction_sent_but_not_hashed(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        self.assertEqual(self.comfy.makes()[0][2]["request_id"], proxy.messages_hash(MSGS))
        last = self.seen[0]["messages"][-1]
        self.assertEqual(last["role"], "user")
        self.assertTrue(last["content"].startswith("[Player message]\n" + MSGS[-1]["content"] + "\n\n[How to answer]\n"))
        self.assertIn("face=", last["content"])
        self.assertNotIn("[How to answer]", self.comfy.makes()[0][2]["idea"])

    async def test_same_scene_new_face_repaints_face_only(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        _, data = await self.turn("[scene: same; face: embarrassment]\nShe blushes.", n=2)
        self.assertEqual(len(self.comfy.makes()), 1)
        self.assertEqual(self.comfy.faces()[0][1], "/scene-memory/writer/recipes/r1/face")
        self.assertEqual(self.comfy.faces()[0][2], {"expression": "embarrassment"})
        self.assertTrue(any(c[0] == "GET" and c[1].endswith("/face?expression=embarrassment") for c in self.comfy.calls))
        content = self.content(data)
        self.assertEqual(content[:content.index("\n\n")], "She blushes.")
        self.assertIn("![scene](", content)

    async def test_two_chats_on_one_card_do_not_share_scenes(self):
        card = {"role": "system", "content": "card"}
        for first in ("hello", "other chat"):
            self.reply = TAG_NEW + SCENE + "\n\nGo on." if first == "hello" else "[scene: same; face: fear]\nShe gasps."
            msgs = [card, {"role": "user", "content": first}]
            r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
            await r.json()
        self.assertEqual(self.comfy.faces(), [])

    async def test_no_face_detailer_remembered(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        self.comfy.face_exc = proxy.ComfyError(409)
        await self.turn("[scene: same; face: fear]\n" + SCENE + "\n\nGo on.", n=2)
        await self.turn("[scene: same; face: sadness]\n" + SCENE + "\n\nGo on.", n=3)
        self.assertEqual(len(self.comfy.faces()), 1)
        self.assertEqual(len(self.comfy.makes()), 3)

    async def test_same_scene_same_face_no_image(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        n = len(self.comfy.calls)
        _, data = await self.turn("[scene: same; face: joy]\nShe laughs.", n=2)
        self.assertEqual(len(self.comfy.calls), n)
        self.assertEqual(self.content(data), "She laughs.")

    async def test_face_409_falls_back_to_full_render(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        self.comfy.face_exc = proxy.ComfyError(409)
        _, data = await self.turn("[scene: same; face: fear]\n" + SCENE + "\n\nGo on.", n=2)
        self.assertEqual(len(self.comfy.faces()), 1)
        self.assertEqual(len(self.comfy.makes()), 2)
        self.assertIn("Expression: " + face.PHRASES["fear"], self.comfy.makes()[1][2]["idea"])
        self.assertIn("![scene](", self.content(data))

    async def test_same_without_earlier_scene_renders_fully(self):
        _, data = await self.turn("[scene: same; face: fear]\n" + SCENE + "\n\nGo on.")
        self.assertEqual(self.comfy.faces(), [])
        self.assertEqual(len(self.comfy.makes()), 1)

    async def test_new_scene_after_scene_renders_fully(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        await self.turn("[scene: new; face: sadness]\n" + SCENE + "\n\nGo on.", n=2)
        self.assertEqual(len(self.comfy.makes()), 2)
        self.assertEqual(self.comfy.faces(), [])

    async def test_no_tag_is_todays_behavior(self):
        _, data = await self.turn(SCENE + "\n\nGo on.")
        idea = self.comfy.makes()[0][2]["idea"]
        self.assertNotIn("Expression:", idea)
        self.assertIn("![scene](", self.content(data))

    async def test_unknown_face_is_no_face(self):
        await self.turn("[scene: new; face: smug]\n" + SCENE + "\n\nGo on.")
        self.assertNotIn("Expression:", self.comfy.makes()[0][2]["idea"])

    async def test_ooc_reply_untouched(self):
        _, data = await self.turn("[OOC: hi] there")
        self.assertEqual(self.content(data), "[OOC: hi] there")

    async def test_stream_tag_stripped_and_split_tag(self):
        async def fn(p, s):
            async def gen():
                for piece in ["[sce", "ne: new; fa", "ce: joy]\n", SCENE + "\n\n", "Bye"]:
                    yield sse(piece)
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        _, raw = await self.turn("", stream=True)
        body = raw.decode()
        self.assertNotIn("scene:", body)
        self.assertNotIn("face:", body)
        self.assertIn("![scene](https://host.example/img/", body)
        self.assertIn("Expression: " + face.PHRASES["joy"], self.comfy.makes()[0][2]["idea"])

    async def test_stream_same_face_repaint_without_scene_paragraph(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")

        async def fn(p, s):
            async def gen():
                for piece in ["[scene: same; ", "face: fear]\nShe ", "gasps."]:
                    yield sse(piece)
                yield b"data: [DONE]\n\n"
            return gen()
        self.upstream_fn = fn
        _, raw = await self.turn("", n=2, stream=True)
        self.assertEqual(len(self.comfy.faces()), 1)
        self.assertEqual(len(self.comfy.makes()), 1)
        self.assertIn("![scene](", raw.decode())
        self.assertNotIn("face:", raw.decode())


class TestFacesOff(FaceBase):
    def extra_cfg(self, out):
        return {"faces": False, "scene_state": False}

    async def test_no_instruction_sent(self):
        await self.turn("Hello")
        self.assertEqual(self.seen[0]["messages"], MSGS)


class TestKeptState(FaceBase):
    async def test_same_scene_same_face_is_kept(self):
        await self.turn(TAG_NEW + SCENE + "\n\nGo on.")
        await self.turn("[scene: same; face: joy]\nShe laughs.", n=2)
        r = await self.client.get("/v1/scene/last", headers=FWD)
        self.assertEqual((await r.json())["state"], "kept")
