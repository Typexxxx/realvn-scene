"""Scene work goes through one GPU slot. The newest turn of a chat first, an older waiting turn is
dropped (its room is still drawn), regenerate shares the queue, GET /v1/scene/last reports the step."""
import asyncio
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy
from test_proxy_regen import CFG
from test_proxy_vn_layers import BODY, FIRST, FWD, TAG, LayerBase, LayerComfy

GARDEN = "[[state: place=Garden]]\n"
OTHER_CHAT = "Chat A"


class GateComfy(LayerComfy):
    """Fake node whose chosen writer calls (1-based) wait until released; counts writer calls running at once."""

    def __init__(self, out):
        super().__init__(out)
        self.holds, self.reached, self.started, self.active, self.peak = {}, {}, 0, 0, 0

    def hold(self, n):
        """Make number n waits. Returns (event that releases it, event set when it has started)."""
        self.holds[n], self.reached[n] = asyncio.Event(), asyncio.Event()
        return self.holds[n], self.reached[n]

    async def __call__(self, method, path, body=None):
        if method == "POST" and path.endswith("/writer/make"):
            self.started += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            if self.started in self.holds:
                self.reached[self.started].set()
                await self.holds[self.started].wait()
        result = await super().__call__(method, path, body)
        if method == "GET" or (method == "POST" and path.endswith("/writer/make") and result["recipe_id"] is None):
            self.active -= 1  # a render's last poll, or a talk check that draws nothing
        return result


class FaceGateComfy(GateComfy):
    """GateComfy whose first face repaint waits until released."""

    def __init__(self, out):
        super().__init__(out)
        self.face_hold, self.face_reached = asyncio.Event(), asyncio.Event()

    async def __call__(self, method, path, body=None):
        if method == "POST" and path.endswith("/face") and not self.face_reached.is_set():
            self.face_reached.set()
            await self.face_hold.wait()
        return await super().__call__(method, path, body)


class QueueBase(LayerBase):
    cfg_extra: dict = {}
    comfy_class = GateComfy

    async def get_application(self):
        self.out = tempfile.mkdtemp()
        self.state_file = str(Path(self.out, "chat_state.json"))
        cfg = {**CFG, "comfy_output_dir": self.out, 
               "state_file": self.state_file, **self.cfg_extra}
        self.comfy, self.reply, self.stream_pieces = self.comfy_class(self.out), TAG + BODY, None
        self.replies = {}  # last user message -> the model's answer, for turns that are in flight together

        async def upstream(payload, stream):
            turn = proxy._last_user_text(payload["messages"]).partition("\n\n")[0].removeprefix("[Player message]\n")
            text = self.replies.get(turn, self.reply)
            return 200, {"choices": [{"message": {"role": "assistant", "content": text}}]}
        return proxy.make_app(cfg, upstream=upstream, comfy=self.comfy)

    def start(self, coro):
        return asyncio.create_task(coro)

    async def started(self, reached):
        await asyncio.wait_for(reached.wait(), 2)

    async def until_step(self, step):
        """Wait (at most 1 s) until GET /v1/scene/last reports this step; a missing field just times out."""
        for _ in range(100):
            if (await self.last()).get("step") == step:
                return
            await asyncio.sleep(0.01)

    async def chat(self, first, n=1):
        """Turn n of the chat that starts with this first message (the reply comes from self.replies / self.reply)."""
        msgs = [{"role": "user", "content": first}]
        for i in range(1, n):
            msgs += [{"role": "assistant", "content": f"a{i}"}, {"role": "user", "content": f"u{i}"}]
        r = await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": msgs})
        self.assertEqual(r.status, 200)


class FillBase(QueueBase):
    comfy_class = FaceGateComfy

    async def until(self, cond):
        for _ in range(300):
            if cond():
                return
            await asyncio.sleep(0.01)
        self.fail("timed out")

    def fill(self, *names):
        patcher = unittest.mock.patch.object(proxy, "FILL_FACES", names)
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved_faces(self):
        return ((self.saved_sprites() or {}).get("|") or {}).get("faces", {})

    def expressions(self):
        return [c[2]["expression"] for c in self.comfy.faces()]


class TestFaceFill(FillBase):
    async def test_fill_runs_after_live_turn(self):
        self.fill("joy")
        await self.vn()
        await self.turn()
        await self.started(self.comfy.face_reached)  # the filler is inside its face step
        live = self.start(self.turn(n=2))
        await self.until_step("waiting")
        self.comfy.face_hold.set()
        await live
        await self.until(lambda: "joy" in self.saved_faces())
        paths = [c[1] for c in self.comfy.calls]
        live_make = max(i for i, c in enumerate(self.comfy.calls) if c[1].endswith("/writer/make"))
        cut = next(i for i, path in enumerate(paths) if path.endswith("/cutout?expression=joy"))
        self.assertLess(live_make, cut)  # the live turn took the slot before the filler's next step

    async def test_fill_not_shown_in_status(self):
        self.fill("joy")
        await self.vn()
        await self.turn()
        await self.started(self.comfy.face_reached)
        self.assertEqual((await self.last())["step"], "")
        self.comfy.face_hold.set()
        await self.until(lambda: "joy" in self.saved_faces())

    async def test_fill_does_not_stale_chat_turn(self):
        self.fill("joy")
        await self.vn()
        await self.turn()
        await self.started(self.comfy.face_reached)
        live = self.start(self.turn(n=2))
        await self.until_step("waiting")
        self.comfy.face_hold.set()
        await live
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "sprite"))  # the live turn was not dropped
        await self.until(lambda: "joy" in self.saved_faces())  # nor was the filler

    async def test_fill_skips_cached_and_neutral(self):
        self.fill("neutral", "joy", "sadness")
        await self.vn()
        self.comfy.face_hold.set()
        await self.turn()
        await self.until(lambda: len(self.saved_faces()) == 2)
        await self.turn(n=2)
        await asyncio.sleep(0.1)
        self.assertEqual(self.expressions(), ["joy", "sadness"])

    async def test_fill_stops_on_no_face(self):
        self.fill("joy", "sadness")
        self.comfy.face_exc = proxy.ComfyError(409, "no_face_detailer")
        await self.vn()
        self.comfy.face_hold.set()
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn()
            await self.until(lambda: len(self.comfy.faces()) >= 1)
            await asyncio.sleep(0.1)
        self.assertEqual(self.saved_faces(), {})
        self.assertEqual([c for c in self.comfy.cutouts() if "expression" in c[1]], [])

    async def test_fill_redraws_a_cached_face_whose_file_is_gone(self):
        self.fill("joy")
        self.comfy.face_hold.set()
        await self.vn()
        await self.turn()
        await self.until(lambda: "joy" in self.saved_faces())
        Path(self.out, self.saved_faces()["joy"]).unlink()
        await self.turn(n=2)
        await self.until(lambda: len(self.comfy.faces()) == 2)

    async def test_fill_ends_on_a_face_failure(self):
        self.fill("joy", "sadness")
        self.comfy.face_exc = proxy.ComfyError(500, "boom")
        self.comfy.face_hold.set()
        await self.vn()
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn()
            await self.until(lambda: len(self.comfy.faces()) >= 1)
            await asyncio.sleep(0.2)
        self.assertEqual(self.expressions(), ["joy"])  # sadness is not tried after the failure

    async def test_one_filler_per_sprite(self):
        self.fill("joy", "sadness")
        await self.vn()
        await self.turn()
        await self.started(self.comfy.face_reached)
        live = self.start(self.turn(n=2))
        await self.until_step("waiting")
        self.comfy.face_hold.set()
        await live
        await self.until(lambda: len(self.saved_faces()) == 2)
        await asyncio.sleep(0.1)
        self.assertEqual(self.expressions(), ["joy", "sadness"])


class TestNewestTurnFirst(QueueBase):
    async def test_newer_turn_drops_older_scene_keeps_room(self):
        await self.vn()
        hold, reached = self.comfy.hold(1)
        turn1 = self.start(self.turn())
        await self.started(reached)  # turn 1 is inside its room step
        turn2 = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold.set()
        await asyncio.gather(turn1, turn2)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 3)  # turn 1's room, then only turn 2's talk check and base sprite
        self.assertTrue(makes[0][2]["idea"].startswith("An empty Tavern"))
        self.assertIn("u1", makes[1][2]["idea"])
        self.assertEqual(makes[1][2]["vn"], {"room": "wide_1.png", "skip_talk": True})  # turn 2 uses the room turn 1 drew
        self.assertEqual(self.saved_rooms()["tavern"]["file"], "wide_1.png")
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_dropped_turn_leaves_scene_last_alone(self):
        await self.vn()
        hold1, reached1 = self.comfy.hold(1)
        hold2, reached2 = self.comfy.hold(2)
        turn1 = self.start(self.turn())
        await self.started(reached1)
        turn2 = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold1.set()
        await self.started(reached2)  # turn 1 has ended (dropped); turn 2 is drawing its scene
        j = await self.last()
        self.assertEqual((j["state"], j["at"]), ("none", 0))  # no "failed" and no "dropped" from turn 1
        self.assertNotIn("url", j)
        hold2.set()
        await asyncio.gather(turn1, turn2)
        self.assertIn("u1", self.comfy.makes()[1][2]["idea"])  # the scene drawn was turn 2's, turn 1's was dropped
        self.assertEqual((await self.last())["state"], "ok")


class TwoChats(QueueBase):
    async def two_chats(self):
        """Chat A holds the slot in its room step; chat B's turn 1 (Tavern) waits and is made stale by its turn 2
        (Garden). Returns the room names saved for chat B and the room ideas drawn."""
        self.replies = {"u1": GARDEN + BODY}
        await self.vn()
        hold, reached = self.comfy.hold(1)
        chat_a = self.start(self.chat(OTHER_CHAT))
        await self.started(reached)
        b1 = self.start(self.chat(FIRST[0]["content"]))
        await self.until_step("waiting")
        b2 = self.start(self.chat(FIRST[0]["content"], n=2))
        await asyncio.sleep(0.1)
        hold.set()
        await asyncio.gather(chat_a, b1, b2)
        return set(self.saved_rooms())


class TestBackgroundOff(TwoChats):
    cfg_extra = {"background_jobs": False}

    async def test_background_off_drops_stale_room(self):
        self.assertEqual(await self.two_chats(), {"garden"})  # turn 1's Tavern room was never drawn
        self.assertEqual(len(self.comfy.makes()), 6)  # per chat: room, talk check, base sprite


class TestBackgroundOn(TwoChats):
    async def test_background_on_still_draws_stale_room(self):
        self.assertEqual(await self.two_chats(), {"garden", "tavern"})
        self.assertEqual(len(self.comfy.makes()), 7)


class TestRegenNeverDropsATurn(QueueBase):
    async def test_regen_while_a_turn_is_drawing_is_refused(self):
        await self.vn()
        await self.turn()  # a finished scene to regenerate
        hold, reached = self.comfy.hold(4)
        self.reply = GARDEN + BODY
        turn = self.start(self.turn(n=2))
        await self.started(reached)  # the new turn is inside its (Garden) room step
        status, body = await self.regen()
        self.assertEqual((status, body), (409, {"error": {"message": "a picture is still drawing"}}))
        hold.set()
        await turn
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 5)  # first turn: room, check, sprite; the new turn: Garden room + check (sprite cached)
        self.assertEqual(self.comfy.peak, 1)
        j = await self.last()
        self.assertEqual((j["layer"], await self.fetch(j["url"])), ("sprite", b"wide_3_cut.png"))  # the cached sprite
        status, _ = await self.regen()  # nothing is drawing now
        self.assertEqual(status, 200)


class TestStepOnScreen(QueueBase):
    async def test_scene_last_reports_step(self):
        await self.vn()
        hold, reached = self.comfy.hold(1)
        turn = self.start(self.turn())
        await self.started(reached)
        self.assertEqual((await self.last()).get("step"), "room")
        hold.set()
        await turn
        self.assertEqual((await self.last()).get("step"), "")


class TestStaleJobWritesNothing(QueueBase):
    cfg_extra = {"busy_wait_s": 0}  # a refused (409) room render comes back busy at once

    async def test_one_step_job_made_stale_mid_step_leaves_last_alone(self):
        hold1, reached1 = self.comfy.hold(1)
        hold2, reached2 = self.comfy.hold(2)
        turn1 = self.start(self.turn())  # chat mode: one render step
        await self.started(reached1)
        turn2 = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold1.set()  # turn 1's render finishes, but a newer turn came during it
        await self.started(reached2)
        j = await self.last()
        self.assertEqual((j["state"], j["at"]), ("none", 0))
        self.assertNotIn("url", j)
        hold2.set()
        await asyncio.gather(turn1, turn2)
        self.assertEqual((await self.last())["state"], "ok")

    async def test_stale_room_step_that_comes_back_busy_notes_nothing(self):
        await self.vn()
        hold1, reached1 = self.comfy.hold(1)
        hold2, reached2 = self.comfy.hold(2)
        self.comfy.fail_makes = [proxy.ComfyError(409, "busy")]  # turn 1's room make is refused
        turn1 = self.start(self.turn())
        await self.started(reached1)
        turn2 = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold1.set()
        await self.started(reached2)  # turn 1 is over; turn 2 draws its own room
        j = await self.last()
        self.assertEqual((j["state"], j["at"]), ("none", 0))  # not "failed"
        hold2.set()
        await asyncio.gather(turn1, turn2)
        self.assertEqual((await self.last())["state"], "ok")

    async def test_regen_made_stale_mid_step_notes_nothing(self):
        await self.turn()  # chat mode: one render
        before = await self.last()
        hold2, reached2 = self.comfy.hold(2)
        hold3, reached3 = self.comfy.hold(3)
        regen = self.start(self.regen())
        await self.started(reached2)
        turn = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold2.set()
        await self.started(reached3)  # the regenerate is over, the new turn draws
        self.assertEqual(await regen, (409, {"error": {"message": "replaced by a newer turn"}}))
        j = await self.last()
        self.assertEqual((j["at"], j["url"]), (before["at"], before["url"]))
        hold3.set()
        await turn


class TestRoomFailedRecheck(QueueBase):
    async def test_waiting_turn_does_not_retry_a_room_that_just_failed(self):
        self.comfy.fail_makes = [proxy.ComfyError(503, "node down")]
        await self.vn()
        hold, reached = self.comfy.hold(1)
        turn1 = self.start(self.turn())
        await self.started(reached)
        turn2 = self.start(self.turn(n=2))
        await self.until_step("waiting")
        hold.set()  # turn 1's room fails while turn 2 waits for its own room step
        await asyncio.gather(turn1, turn2)
        makes = self.comfy.makes()
        self.assertEqual(len(makes), 2)  # turn 1's refused room, then turn 2 goes straight to one wide picture
        self.assertTrue(makes[0][2]["idea"].startswith("An empty Tavern"))
        self.assertFalse(makes[1][2]["idea"].startswith("An empty"))
        self.assertNotIn("vn", makes[1][2])
        self.assertEqual((await self.last())["layer"], "full")


if __name__ == "__main__":
    unittest.main()
