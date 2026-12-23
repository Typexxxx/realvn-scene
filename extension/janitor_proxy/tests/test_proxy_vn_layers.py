"""Place memory, room + sprite flow, /v1/scene/last layers. Fake scene memory node only."""
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp.test_utils import AioHTTPTestCase

import face
import proxy
import state
from test_proxy import sse
from test_proxy_regen import CFG, FWD, SCENE_MSG

WIDE = {"width": 1216, "height": 832}
HOST = "https://host.example"
FIRST = [{"role": "user", "content": "Meet me at the door"}]
TAG = "[[state: place=Tavern; time=evening]]\n"
BODY = SCENE_MSG + "\n\nWhat do you do?"
NEW_JOY = "[scene: new; face: joy]\n" + TAG + SCENE_MSG + "\n\nGo on."


class LayerComfy:
    """Fake scene memory node: every make writes a picture file; cutout writes <stem>_cut.png next to it."""

    def __init__(self, out):
        self.out, self.calls, self.files = Path(out), [], {}
        self.moment, self.cut_exc, self.fail_makes, self.face_exc = "talk", None, [], None

    async def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "POST" and path.endswith("/writer/make"):
            if self.fail_makes and (exc := self.fail_makes.pop(0)):  # None entries let that make through
                raise exc
            n = len(self.makes())
            moment = body.get("vn", {}).get("moment") or self.moment  # the node: vn.moment wins over its word rule
            if body.get("vn", {}).get("skip_talk") and moment == "talk":
                return {"recipe_id": None, "moment": "talk", "takes_moment": True}  # a talk needs no render of its own
            rid, name = f"r{n}", f"{'vn' if 'vn' in body else 'wide'}_{n}.png"
            (self.out / name).write_bytes(name.encode())
            self.files[rid] = name
            reply = {"recipe_id": rid, "prompt": f"prompt of make {n}"}
            return {**reply, "moment": moment} if "vn" in body else reply
        if method == "POST" and path.split("?")[0].endswith("/cutout"):
            if self.cut_exc:
                raise self.cut_exc
            base, _, query = path.partition("?")
            suffix = "_cut" + (f"_{query.split('=')[1]}" if query else "")
            cut = self.files[base.split("/")[-2]].replace(".png", suffix + ".png")
            (self.out / cut).write_bytes(cut.encode())
            return {"image": cut, "model": "isnet-anime"}
        if method == "POST" and path.endswith("/face"):
            if self.face_exc:
                raise self.face_exc
            return {"prompt_id": "p1"}
        return {"state": "complete", "images": [self.files[path.split("/")[-2]]]}  # render or face status

    def makes(self):
        return [c for c in self.calls if c[1] == "/scene-memory/writer/make"]

    def cutouts(self):
        return [c for c in self.calls if c[0] == "POST" and c[1].split("?")[0].endswith("/cutout")]

    def faces(self):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith("/face")]


class LayerBase(AioHTTPTestCase):
    comfy_class = LayerComfy

    async def asyncSetUp(self):
        patcher = unittest.mock.patch.object(proxy, "FILL_FACES", ())  # no background face fill unless a test asks
        patcher.start()
        self.addCleanup(patcher.stop)
        await super().asyncSetUp()

    async def get_application(self):
        self.out = tempfile.mkdtemp()
        self.state_file = str(Path(self.out, "chat_state.json"))
        cfg = {**CFG, "comfy_output_dir": self.out, 
               "state_file": self.state_file}
        self.comfy, self.reply, self.stream_pieces, self.payloads = self.comfy_class(self.out), TAG + BODY, None, []

        async def upstream(payload, stream):
            self.payloads.append(payload)
            if self.stream_pieces:
                async def gen():
                    for piece in self.stream_pieces:
                        yield piece if isinstance(piece, bytes) else sse(piece)
                    yield b"data: [DONE]\n\n"
                return gen()
            return 200, {"choices": [{"message": {"role": "assistant", "content": self.reply}}]}
        return proxy.make_app(cfg, upstream=upstream, comfy=self.comfy)

    async def vn(self, mode="vn"):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": mode})
        self.assertEqual(r.status, 200)

    async def turn(self, reply=None, n=1, stream=False):
        """Turn n of one chat (the first message stays the same, so the chat key does); the model answers reply."""
        self.reply = reply or self.reply
        msgs = list(FIRST)
        for i in range(1, n):
            msgs += [{"role": "assistant", "content": f"a{i}"}, {"role": "user", "content": f"u{i}"}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs, "stream": stream})
        self.assertEqual(r.status, 200)
        return r.status, (await r.read() if stream else await r.json())

    async def last(self):
        return await (await self.client.get("/v1/scene/last", headers=FWD)).json()

    async def regen(self):
        r = await self.client.post("/v1/scene/regen", headers=FWD)
        return r.status, await r.json()

    async def fetch(self, url):
        """The bytes served at one of the proxy's public links."""
        r = await self.client.get(url.removeprefix(HOST))
        self.assertEqual(r.status, 200, url)
        return await r.read()

    def saved_rooms(self):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return data[proxy._chat_key(FIRST)].get("rooms")

    def saved_sprites(self):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return data[proxy._chat_key(FIRST)].get("sprites")

    @staticmethod
    def content(data):
        return data["choices"][0]["message"]["content"]


class TestPlaceMemory(unittest.TestCase):
    def test_place_key_casefolds_and_squeezes_spaces(self):
        self.assertEqual(state.place_key("  The   Old\tTavern "), "the old tavern")

    def test_rooms_persist_in_state_file(self):
        path = Path(tempfile.mkdtemp(), "chat_state.json")
        states = state.ChatStates(path)
        states.update("k", {"place": "Tavern"})
        states.set_room("k", "Tavern", "Anima/room_00001_.png", "wooden bar")
        again = state.ChatStates(path)
        self.assertEqual(again.room("k", " TAVERN "), {"file": "Anima/room_00001_.png", "text": "wooden bar"})
        self.assertIsNone(again.room("k", "Garden"))
        self.assertIsNone(again.room("other", "Tavern"))
        again.update("k", {"place": "Garden", "time": "night"})
        self.assertEqual(again.room("k", "tavern")["file"], "Anima/room_00001_.png")  # a state change keeps the rooms
        self.assertEqual(again.get("k")["place"], "Garden")


class TestRoomAndSprite(LayerBase):
    async def test_first_visit_renders_room_then_sprite(self):
        await self.vn()
        await self.turn()
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 3)  # room, talk check, base sprite
        room_body, sprite_body = makes[0][2], makes[1][2]
        self.assertTrue(room_body["idea"].startswith("An empty Tavern at evening, seen from where a visitor stands"))
        self.assertEqual(room_body["render_selection"], {"writer_auto": True, "render_settings": WIDE})
        self.assertNotIn("vn", room_body)
        self.assertRegex(room_body["request_id"], r"^[0-9a-f]{32}$")
        self.assertNotIn("pinned_loras", room_body)
        self.assertEqual(sprite_body["vn"], {"room": "wide_1.png", "skip_talk": True})
        self.assertNotIn("render_selection", sprite_body)
        self.assertIn("Room: prompt of make 1", sprite_body["idea"])
        self.assertEqual([c[1] for c in self.comfy.cutouts()], ["/scene-memory/writer/recipes/r3/cutout"])
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "sprite"))
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut.png")
        self.assertEqual(await self.fetch(j["room"]), b"wide_1.png")
        self.assertEqual(self.saved_rooms(), {"tavern": {"file": "wide_1.png", "text": "prompt of make 1"}})

    async def test_room_idea_without_time_has_no_at(self):
        await self.vn()
        await self.turn("[[state: place=Garden]]\n" + BODY)
        self.assertTrue(self.comfy.makes()[0][2]["idea"].startswith("An empty Garden, seen from where a visitor stands"))

    async def test_second_visit_reuses_room(self):
        await self.vn()
        await self.turn()
        first = await self.last()
        await self.turn(n=2)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 4)  # room, check, sprite, check: no second room
        self.assertEqual(makes[3][2]["vn"], {"room": "wide_1.png", "skip_talk": True})
        second = await self.last()
        self.assertEqual(second["layer"], "sprite")
        self.assertNotEqual(second["url"], first["url"])
        self.assertNotEqual(second["room"], first["room"])  # a fresh link on every reuse
        self.assertEqual(await self.fetch(second["room"]), b"wide_1.png")

    async def test_event_turn_is_full_layer(self):
        self.comfy.moment = "event"
        await self.vn()
        await self.turn()
        self.assertEqual(self.comfy.cutouts(), [])
        j = await self.last()
        self.assertEqual(j["layer"], "full")
        self.assertNotIn("room", j)
        self.assertEqual(await self.fetch(j["url"]), b"vn_2.png")

    async def test_room_key_ignores_case_and_spaces(self):
        await self.vn()
        await self.turn()
        await self.turn("[[state: place=  TAVERN ]]\n" + BODY, n=2)
        self.assertEqual(len(self.comfy.makes()), 4)

    async def test_missing_room_file_renders_a_new_room(self):
        await self.vn()
        await self.turn()
        Path(self.out, "wide_1.png").unlink()
        await self.turn(n=2)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 5)  # room, check, sprite, new room, check (sprite cached)
        self.assertTrue(makes[3][2]["idea"].startswith("An empty Tavern"))  # a new room, not a failing img2img
        self.assertEqual(makes[4][2]["vn"], {"room": "wide_4.png", "skip_talk": True})
        self.assertEqual(self.saved_rooms()["tavern"]["file"], "wide_4.png")
        self.assertEqual(await self.fetch((await self.last())["room"]), b"wide_4.png")

    async def test_cutout_failure_falls_back_to_full_portrait(self):
        self.comfy.cut_exc = proxy.ComfyError(500, "rembg exploded")
        await self.vn()
        with self.assertLogs("proxy", level="WARNING") as cm:
            await self.turn()
        self.assertTrue(any("cutout failed" in line and "rembg exploded" in line for line in cm.output), cm.output)
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "full"))
        self.assertNotIn("room", j)
        self.assertEqual(await self.fetch(j["url"]), b"vn_4.png")  # the uncut portrait
        self.assertIn("tavern", self.saved_rooms())  # the room is kept for the next turn

    async def test_room_render_failure_falls_back_to_one_wide_picture(self):
        self.comfy.fail_makes = [proxy.ComfyError(503, "node busy")]
        await self.vn()
        with self.assertLogs("proxy", level="WARNING") as cm:
            await self.turn()
        self.assertTrue(any("room render failed" in line and "node busy" in line for line in cm.output), cm.output)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 2)
        self.assertTrue(makes[0][2]["idea"].startswith("An empty Tavern"))  # the room, refused
        self.assertIn(SCENE_MSG, makes[1][2]["idea"])  # then the scene as one wide picture
        self.assertNotIn("vn", makes[1][2])
        self.assertEqual(makes[1][2]["render_selection"]["render_settings"], WIDE)
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "full"))
        self.assertEqual(await self.fetch(j["url"]), b"wide_2.png")
        self.assertIsNone(self.saved_rooms())

    async def test_event_render_failure_retries_once_as_wide_picture(self):
        self.comfy.fail_makes = [None, proxy.ComfyError(400, "no empty latent")]  # the room works, img2img is refused
        await self.vn()
        with self.assertLogs("proxy", level="WARNING") as cm:
            await self.turn()
        self.assertTrue(any("no empty latent" in line for line in cm.output), cm.output)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 3)  # room, refused vn make, wide
        self.assertNotIn("vn", makes[2][2])
        self.assertEqual(makes[2][2]["render_selection"]["render_settings"], WIDE)
        self.assertEqual(self.comfy.cutouts(), [])
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "full"))
        self.assertEqual(await self.fetch(j["url"]), b"wide_3.png")

    async def test_failed_room_is_skipped_for_600_seconds(self):
        clock = [1000.0]
        with unittest.mock.patch.object(proxy, "_now", lambda: clock[0]):
            self.comfy.fail_makes = [proxy.ComfyError(503, "node busy")]
            await self.vn()
            await self.turn()  # room fails, one wide picture
            self.assertEqual(len(self.comfy.makes()), 2)
            clock[0] += 599
            with self.assertLogs("proxy", level="WARNING") as cm:
                await self.turn(n=2)
            self.assertTrue(any("room skipped" in line for line in cm.output), cm.output)
            makes = self.comfy.makes()
            self.assertEqual(len(makes), 3)  # no room render: straight to the wide picture
            self.assertNotIn("vn", makes[2][2])
            self.assertFalse(makes[2][2]["idea"].startswith("An empty"))
            self.assertEqual((await self.last())["layer"], "full")
            clock[0] += 2
            await self.turn(n=3)
            makes = self.comfy.makes()
            self.assertTrue(makes[3][2]["idea"].startswith("An empty Tavern"))  # tried again after 600 s
            self.assertEqual((await self.last())["layer"], "sprite")

    async def test_room_skip_is_memory_only(self):
        self.comfy.fail_makes = [proxy.ComfyError(503, "node busy")]
        await self.vn()
        await self.turn()
        self.assertNotIn("node busy", Path(self.state_file).read_text(encoding="utf-8"))
        self.assertIsNone(self.saved_rooms())

    async def test_long_scene_still_carries_expression_and_room_line(self):
        await self.vn()
        long_scene = "*She leans on the bar and smiles, wiping a glass as the lamps flicker.* " * 40
        await self.turn("[scene: new; face: joy]\n" + TAG + long_scene + "\n\nGo on.")
        idea = self.comfy.makes()[1][2]["idea"]
        self.assertLessEqual(len(idea), proxy.IDEA_MAX)
        self.assertIn("Expression: " + face.PHRASES["joy"], idea)
        self.assertTrue(idea.endswith("Room: prompt of make 1"), idea[-80:])


class TestSpriteCache(LayerBase):
    """A talk turn shows a cached cut-out sprite; faces are repainted and cached."""
    CUT = "/scene-memory/writer/recipes/r3/cutout"

    async def test_talk_first_time_draws_base_sprite_and_caches(self):
        await self.vn()
        await self.turn()
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 3)  # room, talk check (no render), base sprite
        self.assertEqual(makes[1][2]["vn"], {"room": "wide_1.png", "skip_talk": True})
        base = makes[2][2]
        self.assertNotIn("vn", base)
        self.assertNotIn("render_selection", base)
        self.assertIn("full body", base["idea"])
        self.assertNotIn("Room:", base["idea"])
        self.assertEqual([c[1] for c in self.comfy.cutouts()], [self.CUT])
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "sprite"))
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut.png")
        self.assertEqual(await self.fetch(j["room"]), b"wide_1.png")
        self.assertEqual(self.saved_sprites(), {"|": {"recipe": "r3", "file": "wide_3_cut.png", "faces": {}}})

    async def test_talk_cached_sprite_no_render(self):
        await self.vn()
        await self.turn()
        await self.turn(n=2)
        self.assertEqual(len(self.comfy.makes()), 4)  # only the talk check
        self.assertEqual(len(self.comfy.cutouts()), 1)
        j = await self.last()
        self.assertEqual(j["layer"], "sprite")
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut.png")

    async def test_talk_new_face_repaints_and_caches_face(self):
        await self.vn()
        await self.turn(NEW_JOY)
        self.assertEqual([c[2] for c in self.comfy.faces()], [{"expression": "joy"}])
        self.assertEqual([c[1] for c in self.comfy.cutouts()], [self.CUT, self.CUT + "?expression=joy"])
        j = await self.last()
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut_joy.png")
        self.assertEqual(self.saved_sprites()["|"]["faces"], {"joy": "wide_3_cut_joy.png"})

    async def test_talk_cached_face_no_gpu_work(self):
        await self.vn()
        await self.turn(NEW_JOY)
        await self.turn(NEW_JOY, n=2)
        self.assertEqual(len(self.comfy.faces()), 1)
        self.assertEqual(len(self.comfy.cutouts()), 2)
        self.assertEqual(len(self.comfy.makes()), 4)
        self.assertEqual(await self.fetch((await self.last())["url"]), b"wide_3_cut_joy.png")

    async def test_face_409_shows_base_sprite(self):
        self.comfy.face_exc = proxy.ComfyError(409, "no_face_detailer")
        await self.vn()
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn(NEW_JOY)
            await self.turn(NEW_JOY, n=2)
        self.assertEqual(len(self.comfy.faces()), 1)  # the recipe is not asked again
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "sprite"))
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut.png")

    async def test_base_cut_fails_falls_back_to_room_render(self):
        self.comfy.cut_exc = proxy.ComfyError(500, "rembg exploded")
        await self.vn()
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn()
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 4)
        self.assertEqual(makes[3][2]["vn"], {"room": "wide_1.png"})  # today's path, no skip_talk
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "full"))
        self.assertEqual(await self.fetch(j["url"]), b"vn_4.png")
        self.assertIsNone(self.saved_sprites())

    async def test_sprite_file_missing_redraws(self):
        await self.vn()
        await self.turn()
        Path(self.out, "wide_3_cut.png").unlink()
        await self.turn(n=2)
        self.assertEqual(len(self.comfy.makes()), 5)  # talk check, new base sprite
        self.assertEqual(self.saved_sprites()["|"]["file"], "wide_5_cut.png")
        self.assertEqual(await self.fetch((await self.last())["url"]), b"wide_5_cut.png")

    async def test_event_unchanged(self):
        self.comfy.moment = "event"
        await self.vn()
        await self.turn()
        self.assertEqual(self.comfy.makes()[1][2]["vn"], {"room": "wide_1.png", "skip_talk": True})
        self.assertEqual(len(self.comfy.makes()), 2)
        self.assertEqual(self.comfy.cutouts(), [])
        j = await self.last()
        self.assertEqual(j["layer"], "full")
        self.assertEqual(await self.fetch(j["url"]), b"vn_2.png")
        self.assertIsNone(self.saved_sprites())


    async def test_regen_on_cached_face_draws_new_base_and_current_face(self):
        await self.vn()
        await self.turn(NEW_JOY)
        status, reg = await self.regen()
        self.assertEqual(status, 200)
        self.assertEqual(len(self.comfy.makes()), 5)  # room, check, base, then regen: check + new base
        self.assertIn("full body", self.comfy.makes()[4][2]["idea"])
        self.assertEqual(await self.fetch(reg["url"]), b"wide_5_cut_joy.png")
        sprite = self.saved_sprites()["|"]
        self.assertEqual((sprite["recipe"], sprite["faces"]), ("r5", {"joy": "wide_5_cut_joy.png"}))

    async def test_failed_base_sprite_is_skipped_for_600_seconds(self):
        clock = [1000.0]
        base = lambda: sum("full body" in m[2]["idea"] for m in self.comfy.makes())  # noqa: E731
        with unittest.mock.patch.object(proxy, "_now", lambda: clock[0]):
            self.comfy.cut_exc = proxy.ComfyError(500, "rembg exploded")
            await self.vn()
            with self.assertLogs("proxy", level="WARNING"):
                await self.turn()
                self.assertEqual(base(), 1)
                clock[0] += 599
                await self.turn(n=2)
                self.assertEqual(base(), 1)  # straight to the room render
                self.assertEqual((await self.last())["layer"], "full")
                clock[0] += 2
                await self.turn(n=3)
            self.assertEqual(base(), 2)

    async def test_outfit_in_state_keys_the_sprite(self):
        await self.vn()
        r = await self.client.post("/v1/scene/card", headers=FWD, json={"name": "Sana", "description": "d", "personality": "p"})
        self.assertEqual(r.status, 200)

        def reply(outfit):
            return f"[[state: outfit Sana={outfit}; place=Tavern; time=evening]]\n" + BODY

        def sprites():
            data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
            return next(v["sprites"] for k, v in data.items() if k != "_view")
        await self.turn(reply("red dress"))
        await self.turn(reply("blue coat"), n=2)
        self.assertEqual(sorted(sprites()), ["sana|blue coat", "sana|red dress"])
        count = len(self.comfy.makes())
        await self.turn(reply("red dress"), n=3)
        self.assertEqual(len(self.comfy.makes()), count + 1)  # only the talk check: the first sprite stayed cached


class TestOldBehaviour(LayerBase):
    async def test_vn_without_place_renders_one_wide_picture(self):
        await self.vn()
        await self.turn(BODY)  # no state tag, so no place
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 1)
        self.assertEqual(makes[0][2]["render_selection"], {"writer_auto": True, "render_settings": WIDE})
        self.assertNotIn("vn", makes[0][2])
        self.assertEqual(self.comfy.cutouts(), [])
        j = await self.last()
        self.assertEqual(j["layer"], "full")
        self.assertNotIn("room", j)

    async def test_blank_place_is_no_place(self):
        await self.vn()
        await self.turn("[[state: place= ; time=night]]\n" + BODY)  # the writer left the place empty
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 1)
        self.assertNotIn("vn", makes[0][2])
        self.assertEqual((await self.last())["layer"], "full")

    async def test_chat_mode_unchanged(self):
        _, data = await self.turn()  # a place is known, but the screen is in chat mode
        body = self.comfy.makes()[0][2]
        self.assertEqual(len(self.comfy.makes()), 1)
        self.assertNotIn("render_selection", body)
        self.assertNotIn("vn", body)
        self.assertEqual(self.comfy.cutouts(), [])
        self.assertIn("![scene](", self.content(data))
        j = await self.last()
        self.assertEqual(j["layer"], "full")
        self.assertNotIn("room", j)
        status, reg = await self.regen()
        self.assertEqual((status, reg["layer"]), (200, "full"))
        self.assertNotIn("room", reg)
        self.assertIsNone(self.saved_rooms())


class TestJanitorInline(LayerBase):
    async def test_sprite_not_inlined(self):
        await self.vn()
        _, data = await self.turn()
        self.assertNotIn("![scene]", self.content(data))  # the screen takes a sprite from /last, never from the chat text
        self.comfy.moment = "event"
        _, data = await self.turn(n=2)
        self.assertIn("![scene](https://host.example/img/", self.content(data))

    async def test_sprite_not_inlined_when_streaming(self):
        self.stream_pieces = [TAG, SCENE_MSG + "\n\n", "Bye"]
        await self.vn()
        _, body = await self.turn(stream=True)
        self.assertNotIn(b"![scene]", body)
        self.assertEqual((await self.last())["layer"], "sprite")
        self.comfy.moment = "event"
        _, body = await self.turn(n=2, stream=True)
        self.assertIn(b"![scene](https://host.example/img/", body)


class TestRegenAndRepeats(LayerBase):
    async def test_regen_returns_layer_and_room(self):
        await self.vn()
        await self.turn()
        status, reg = await self.regen()
        self.assertEqual((status, reg["layer"]), (200, "sprite"))
        self.assertEqual(await self.fetch(reg["room"]), b"wide_1.png")
        self.assertEqual(await self.fetch(reg["url"]), b"wide_5_cut.png")  # a regenerate draws a new sprite
        self.assertEqual(len(self.comfy.makes()), 5)  # the saved room is reused; check + new base sprite
        self.assertEqual(self.comfy.makes()[3][2]["vn"], {"room": "wide_1.png", "skip_talk": True})
        j = await self.last()
        self.assertEqual((j["url"], j["room"]), (reg["url"], reg["room"]))

    async def test_kept_scene_keeps_the_layers(self):
        await self.vn()
        await self.turn(NEW_JOY)
        before = await self.last()
        await self.turn("[scene: same; face: joy]\n" + SCENE_MSG, n=2)
        after = await self.last()
        self.assertEqual(after["state"], "kept")
        self.assertEqual([after[k] for k in ("layer", "url", "room")], [before[k] for k in ("layer", "url", "room")])
        self.assertEqual(len(self.comfy.makes()), 3)  # room, check, sprite

    async def test_face_change_on_sprite_turn_repaints_the_cached_sprite(self):
        await self.vn()
        await self.turn(NEW_JOY)
        await self.turn("[scene: same; face: sadness]\n" + SCENE_MSG, n=2)
        self.assertEqual([c[2] for c in self.comfy.faces()], [{"expression": "joy"}, {"expression": "sadness"}])
        self.assertEqual(len(self.comfy.makes()), 4)  # room, check, sprite, check: no new sprite
        j = await self.last()
        self.assertEqual(j["layer"], "sprite")
        self.assertEqual(await self.fetch(j["url"]), b"wide_3_cut_sadness.png")

    async def test_face_change_on_full_turn_still_repaints(self):
        self.comfy.moment = "event"
        await self.vn()
        await self.turn(NEW_JOY)
        await self.turn("[scene: same; face: sadness]\n" + SCENE_MSG, n=2)
        self.assertEqual(len(self.comfy.faces()), 1)
        self.assertEqual(len(self.comfy.makes()), 2)  # room and event only
        self.assertEqual((await self.last())["layer"], "full")


if __name__ == "__main__":
    unittest.main()


def chunk(**delta):
    return f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n".encode()


class TestReasoningStream(LayerBase):
    """OpenRouter/DeepSeek streams: reasoning chunks with empty content first, then the reply."""

    async def st_reply(self, stream):
        r = await self.client.post("/st/v1/chat/completions", headers=FWD, json={"messages": FIRST, "stream": stream,
                                   "max_tokens": 300, "reasoning_effort": "auto"})
        self.assertEqual(r.status, 200)
        return (await r.read()).decode() if stream else await r.json()

    @staticmethod
    def streamed_text(raw):
        out = ""
        for line in raw.splitlines():
            if line.startswith("data:") and "[DONE]" not in line:
                out += (json.loads(line[5:])["choices"][0].get("delta") or {}).get("content") or ""
        return out

    async def test_st_vn_stream_with_reasoning_chunks_keeps_content(self):
        await self.vn()
        self.stream_pieces = [chunk(reasoning="hmm", content=""), chunk(reasoning_content="more", content=None),
                              chunk(role="assistant", content=""), chunk(content=TAG), chunk(content=BODY)]
        text = self.streamed_text(await self.st_reply(True))
        self.assertIn("What do you do?", text)

    async def test_st_vn_non_stream_with_reasoning_keeps_content(self):
        await self.vn()
        self.reply = TAG + BODY
        data = await self.st_reply(False)
        self.assertIn("What do you do?", data["choices"][0]["message"]["content"])


class TestUpstreamPayloadAndErrors(LayerBase):
    """The client's reasoning_effort ("auto" from SillyTavern) is refused by some models; upstream errors stay visible."""

    def use_upstream(self, fn, **extra):
        self.upstream_calls = []
        cfg = {**CFG, "comfy_output_dir": self.out, 
               "state_file": self.state_file, **extra}

        async def upstream(payload, stream):
            self.upstream_calls.append(payload)
            return await fn(payload, stream)
        return proxy.make_app(cfg, upstream=upstream, comfy=self.comfy)

    async def post(self, app, stream, path="/st/v1/chat/completions"):
        from aiohttp.test_utils import TestClient, TestServer
        async with TestClient(TestServer(app)) as client:
            r = await client.post(path, headers=FWD, json={"messages": FIRST, "stream": stream,
                                  "reasoning_effort": "auto", "include_reasoning": True})
            return r.status, await r.read()

    async def test_reasoning_effort_is_not_forwarded(self):
        async def ok(payload, stream):
            return 200, {"choices": [{"message": {"role": "assistant", "content": "Hi"}}]}
        status, _ = await self.post(self.use_upstream(ok), False)
        self.assertEqual(status, 200)
        sent = self.upstream_calls[0]
        self.assertNotIn("reasoning_effort", sent)
        self.assertNotIn("include_reasoning", sent)
        self.assertEqual(sent["reasoning"], {"enabled": False})

    async def test_upstream_error_reaches_the_client_and_the_log(self):
        err = {"error": {"message": "reasoning_effort: Invalid option", "code": 400}}

        async def bad(payload, stream):
            return 400, err
        for stream in (True, False):
            with self.subTest(stream=stream), self.assertLogs("proxy", level="WARNING") as cm:
                status, raw = await self.post(self.use_upstream(bad), stream)
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(raw), err)
            self.assertTrue(any("upstream" in line and "400" in line for line in cm.output), cm.output)
            self.assertFalse(any("Invalid option" in line for line in cm.output), cm.output)  # no body text in the log

    async def test_fallback_model_still_answers_after_a_5xx(self):
        async def flaky(payload, stream):
            if payload["model"] == "primary/model":
                return 503, {"error": {"message": "busy"}}
            return 200, {"choices": [{"message": {"role": "assistant", "content": "Hi"}}]}
        app = self.use_upstream(flaky, fallback_model="fallback/model")
        status, raw = await self.post(app, False)
        self.assertEqual(status, 200)
        self.assertEqual([c["model"] for c in self.upstream_calls], ["primary/model", "fallback/model"])


class TestRestartAndKey(LayerBase):
    async def test_view_mode_survives_a_restart(self):
        from aiohttp.test_utils import TestClient, TestServer
        await self.vn()
        cfg = {**CFG, "comfy_output_dir": self.out, 
               "state_file": self.state_file}

        async def upstream(payload, stream):
            return 200, {"choices": [{"message": {"role": "assistant", "content": TAG + BODY}}]}
        app = proxy.make_app(cfg, upstream=upstream, comfy=self.comfy)  # a restart: same state file, new process state
        async with TestClient(TestServer(app)) as client:
            r = await client.post("/v1/chat/completions", headers=FWD, json={"messages": FIRST})
            self.assertEqual(r.status, 200)
        makes = self.comfy.makes()
        self.assertTrue(makes[0][2]["idea"].startswith("An empty Tavern"), makes[0][2]["idea"][:60])  # still VN

    async def test_chat_key_ignores_a_changing_system_prompt(self):
        await self.vn()

        async def st_turn(system, n):
            msgs = [{"role": "system", "content": system}, *FIRST]
            for i in range(1, n):
                msgs += [{"role": "assistant", "content": f"a{i}"}, {"role": "user", "content": f"u{i}"}]
            r = await self.client.post("/st/v1/chat/completions", headers=FWD, json={"messages": msgs})
            self.assertEqual(r.status, 200)
        await st_turn("Card text. Date: Monday. Lore: bar", 1)
        await st_turn("Card text. Date: Tuesday. Lore: bar, moth", 2)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 4)  # room, check, sprite, then only a check: the room was reused
        self.assertTrue(makes[0][2]["idea"].startswith("An empty Tavern"))
        self.assertIn("vn", makes[3][2])
        self.assertEqual(len(json.loads(Path(self.state_file).read_text(encoding="utf-8"))), 2)  # one chat + the view


class TestSkippedSceneIsLogged(LayerBase):
    """A scene job that does not render says why in the log (reason only, no chat text)."""

    def lines(self, cm):
        return " | ".join(cm.output)

    async def test_same_request_reuse_is_logged(self):
        await self.turn("[scene: new; face: joy]\n" + SCENE_MSG)
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn("[scene: new; face: joy]\n" + SCENE_MSG)
        self.assertEqual(len(self.comfy.makes()), 1)
        self.assertIn("scene reused", self.lines(cm))

    async def test_kept_scene_is_logged(self):
        await self.turn("[scene: new; face: joy]\n" + SCENE_MSG)
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn("[scene: same; face: joy]\n" + SCENE_MSG, n=2)
        self.assertIn("scene kept", self.lines(cm))

    async def test_reply_without_a_scene_paragraph_is_logged(self):
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn("Hello there.")
        self.assertEqual(self.comfy.makes(), [])
        self.assertIn("no scene paragraph", self.lines(cm))
        self.assertNotIn("Hello there", self.lines(cm))

    async def test_job_exception_is_logged_and_marked_failed(self):
        async def boom(*a, **k):
            raise RuntimeError("boom")
        with unittest.mock.patch.object(proxy, "_as_shot", side_effect=RuntimeError("boom")):
            with self.assertLogs("proxy", level="WARNING") as cm:
                await self.turn("[scene: new; face: joy]\n" + SCENE_MSG)
                await self.last()
        self.assertIn("scene job failed: RuntimeError", self.lines(cm))
        self.assertEqual((await self.last())["state"], "failed")
