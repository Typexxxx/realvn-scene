"""a 409 'busy' from the node is not a render failure; scene jobs run one at a time;
a streamed reply without a scene paragraph logs one skip line, not one per chunk."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy
from test_proxy_vn_layers import LayerBase, LayerComfy, TAG, SCENE_MSG, FWD

BUSY = proxy.ComfyError(409, "Wait for the ComfyUI queue or Scene Memory batch to finish before writing.")
NEW = "[scene: new; face: joy]\n" + SCENE_MSG


class TestBusy(LayerBase):
    async def test_busy_make_waits_and_retries_without_failing_the_room(self):
        self.comfy.fail_makes = [BUSY, BUSY]
        await self.vn()
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn(TAG + NEW)
        self.assertFalse(any("room render failed" in line for line in cm.output), cm.output)
        self.assertEqual(len(self.comfy.makes()), 5)  # 2 refused + room + talk check + sprite
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_busy_for_too_long_is_not_a_room_failure_and_has_no_wide_fallback(self):
        self.comfy.fail_makes = [BUSY] * 500
        await self.vn()
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn(TAG + NEW)
        self.assertFalse(any("room render failed" in line for line in cm.output), cm.output)
        self.assertTrue(all(m[2]["idea"].startswith("An empty") for m in self.comfy.makes()))  # never a wide retry
        self.assertEqual((await self.last())["state"], "failed")
        self.comfy.fail_makes = []
        await self.turn(TAG + NEW, n=2)  # the next turn still tries the room
        self.assertEqual((await self.last())["layer"], "sprite")


UNCONFIRMED = proxy.ComfyError(409, '{"error": {"type": "scene_memory_writer_busy", "message": "Writer GPU release is '
                                    'unconfirmed. Open Writer settings and select Retry GPU release."}}')
RELEASE = "/scene-memory/writer/release-gpu"


class TestUnconfirmedRelease(LayerBase):
    """ComfyUI stopped mid-writing leaves the node's Writer marker; every make then gets 409."""

    def releases(self):
        return [c for c in self.comfy.calls if c[1] == RELEASE]

    def answer_release(self, exc=None):
        plain = type(self.comfy).__call__

        async def call(fake, method, path, body=None):
            if path == RELEASE:
                fake.calls.append((method, path, body))
                if exc:
                    raise exc
                return {"released": True}
            return await plain(fake, method, path, body)
        self.comfy.__class__ = type("Releasing", (LayerComfy,), {"__call__": call})

    async def test_unconfirmed_release_is_released_once_then_drawn(self):
        self.answer_release()
        self.comfy.fail_makes = [UNCONFIRMED]
        await self.vn()
        await self.turn(TAG + NEW)
        self.assertEqual(len(self.releases()), 1)
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_failed_release_still_waits_like_busy(self):
        self.answer_release(proxy.ComfyError(409, "Scene Memory is using or releasing the GPU."))
        self.comfy.fail_makes = [UNCONFIRMED, UNCONFIRMED]
        await self.vn()
        await self.turn(TAG + NEW)
        self.assertEqual(len(self.releases()), 1)  # once per picture, not once per retry
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_busy_give_up_logs_the_node_reason(self):
        self.comfy.fail_makes = [BUSY] * 500
        await self.vn()
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn(TAG + NEW)
        self.assertTrue(any("409 node still busy" in line and "Scene Memory batch" in line for line in cm.output),
                        cm.output)


class TestOneAtATime(LayerBase):
    async def test_two_turns_never_render_at_once(self):
        comfy = self.comfy
        comfy.active = comfy.peak = 0
        plain = type(comfy).__call__

        async def counting(method, path, body=None):
            if method == "POST" and path.endswith("/writer/make"):
                comfy.active += 1
                comfy.peak = max(comfy.peak, comfy.active)
                await asyncio.sleep(0.05)
            result = await plain(comfy, method, path, body)
            if method == "GET":
                await asyncio.sleep(0.05)
                comfy.active -= 1
            return result
        comfy.__class__ = type("Counting", (LayerComfy,), {"__call__": lambda self, *a, **k: counting(*a, **k)})
        self.reply = NEW

        async def post(first):
            r = await self.client.post("/v1/chat/completions", headers=FWD,
                                       json={"messages": [{"role": "user", "content": first}]})
            return r.status
        self.assertEqual(await asyncio.gather(post("one"), post("two")), [200, 200])
        self.assertEqual(len(comfy.makes()), 2)
        self.assertEqual(comfy.peak, 1)


class TestSkipLogOnce(LayerBase):
    async def test_streamed_reply_without_scene_logs_one_skip_line(self):
        self.stream_pieces = ["[scene: same; face: joy]\n"] + ["word "] * 12
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.turn(stream=True)
        self.assertEqual(sum("no scene paragraph" in line for line in cm.output), 1, cm.output)


if __name__ == "__main__":
    unittest.main()
