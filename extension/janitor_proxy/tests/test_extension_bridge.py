"""Real scheduler and bridge fixtures plus the extension's status translation."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from test_extension_transport import EXT, NODE, run_js
from test_proxy_vn_layers import CFG, FWD, NEW_JOY, SCENE_MSG, LayerBase, proxy
from extension_hub import ExtensionHub
from scheduler import GpuSlot


class QueueSnapshot(unittest.IsolatedAsyncioTestCase):
    async def test_waiting_excludes_holder_and_cancelled_job(self):
        self.assertTrue(hasattr(GpuSlot, "snapshot"), "missing queue snapshot")
        slot = GpuSlot()
        holder, one, two = (slot.chat_job(key) for key in ("h", "one", "two"))
        order = []

        async def step(job, label):
            async with slot.step(job, label):
                order.append(label)

        async with slot.step(holder, "room"):
            a = asyncio.create_task(step(one, "sprite"))
            b = asyncio.create_task(step(two, "portrait"))
            await asyncio.sleep(0)
            self.assertEqual(slot.snapshot(), {"waiting": 2, "activeStep": "room"})
            b.cancel()
            await asyncio.gather(b, return_exceptions=True)
            self.assertEqual(slot.snapshot(), {"waiting": 1, "activeStep": "room"})
        await a
        self.assertEqual(order, ["sprite"])
        self.assertEqual(slot.snapshot(), {"waiting": 0, "activeStep": ""})


class RecentFrames(LayerBase):
    async def hub(self, client=None):
        response = await (client or self.client).get("/v1/scene/last?hub=1", headers=FWD)
        return await response.json()

    async def test_closed_hub_sprite_kept_and_restart(self):
        self.assertNotIn("queue", await self.last())
        await self.vn()
        await self.turn(NEW_JOY)
        actual = await self.hub()
        self.assertIn("recent", actual)
        frames = actual["recent"]
        self.assertEqual(actual["queue"], {"waiting": 0, "activeStep": ""})
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["layer"], "sprite")
        self.assertTrue(frames[0]["room"].endswith((await self.last())["room"].split("/img/")[-1]))
        await self.turn("[scene: same; face: joy]\n" + SCENE_MSG, n=2)
        self.assertEqual((await self.last())["state"], "kept")
        self.assertEqual((await self.hub())["recent"], frames)
        cfg = {**CFG, "state_file": self.state_file, "comfy_output_dir": self.out}
        async with TestClient(TestServer(proxy.make_app(cfg, comfy=self.comfy))) as client:
            after = await self.hub(client)
            self.assertEqual(after["recent"], frames)
            expired = await client.get("/img/" + frames[0]["url"].split("/img/")[-1])
            self.assertEqual(expired.status, 404)

    def test_index_is_bounded_and_duplicate_does_not_renumber(self):
        self.assertTrue(hasattr(ExtensionHub, "record_shot"), "missing frame index")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work, "hub.sqlite3")
            store = ExtensionHub(path)
            for i in range(33):
                store.record_shot(i, f"/img/frame{i}", "full", "")
            store.record_shot(100, "/img/frame32", "full", "")
            frames = ExtensionHub(path).recent("https://fixture.invalid")
            self.assertEqual([f["frame"] for f in frames], list(range(33, 1, -1)))
            self.assertEqual(frames[0]["url"], "https://fixture.invalid/img/frame32")
            self.assertEqual(frames[0]["at"], 32)


@unittest.skipUnless(NODE, "Node is required for the bridge UI fixture")
class StatusPanelData(unittest.TestCase):
    def test_unknown_depth_unauthorized_offline_and_dependency_down(self):
        self.assertTrue((EXT / "bridge.js").is_file(), "missing hub bridge client")
        r = run_js("""
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
let mode = 'older';
const bridge = smBridge.create(async ({path}) => {
  if (mode === 'offline') throw Error('connection refused');
  if (mode === 'key') return {status: 401, text: ''};
  const data = path.endsWith('/setup') ? {comfyui: true, ollama: false} : {step: 'room'};
  return {status: 200, text: JSON.stringify(data)};
});
(async () => {
  const older = await bridge.refresh();
  mode = 'key';
  const key = await bridge.refresh();
  mode = 'offline';
  const offline = await bridge.refresh();
  console.log(JSON.stringify({older, key, offline}));
})();
""", "bridge.js")
        self.assertEqual(r["older"]["status"], "Up")
        self.assertIsNone(r["older"]["waiting"])
        self.assertEqual(r["older"]["dependencies"], {"comfyui": True, "ollama": False})
        self.assertEqual(r["key"]["status"], "Bridge reached · check key")
        self.assertEqual(r["offline"]["status"], "Down")

    def test_malformed_http_success_and_partial_failure_have_diagnostics(self):
        r = run_js("""
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
let mode = 'malformed';
const bridge = smBridge.create(async ({path}) => {
  if (mode === 'malformed') return {status: 200, text: '<html>Login</html>'};
  if (path.endsWith('/setup')) throw Error('request failed');
  return {status: 200, text: '{"queue":{"waiting":2}}'};
});
(async () => {
  const malformed = await bridge.refresh();
  mode = 'partial';
  const partial = await bridge.refresh();
  const poll = await bridge.refresh(false);
  console.log(JSON.stringify({malformed, partial, poll}));
})();
""", "bridge.js")
        self.assertFalse(r["malformed"]["up"])
        self.assertIn("invalid", r["malformed"]["status"].lower())
        self.assertTrue(r["partial"]["up"])
        self.assertEqual(r["partial"]["waiting"], 2)
        self.assertIn("dependency", r["partial"]["details"].lower())
        self.assertEqual(r["poll"]["details"], r["partial"]["details"])
