"""POST /v1/scene/view: the screen mode; VN mode renders wide pictures."""
import json
import tempfile
import unittest
from pathlib import Path

from test_proxy_regen import FWD, RegenBase

ST = "http://127.0.0.1:8000"
WIDE = {"width": 1216, "height": 832}


class ViewBase(RegenBase):
    def get_application(self):
        tmp = tempfile.mkdtemp()
        self.state_file = str(Path(tmp) / "chat_state.json")
        self.extra_cfg = {"state_file": self.state_file}
        return super().get_application()

    async def view(self, mode, headers=FWD):
        r = await self.client.post("/v1/scene/view", headers=headers, json={"mode": mode})
        return r.status, await r.json()


class TestViewRoute(ViewBase):
    async def test_view_requires_bearer(self):
        r = await self.client.post("/v1/scene/view", json={"mode": "vn"})
        self.assertEqual(r.status, 401)

    async def test_view_rejects_bad_mode(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "big"})
        self.assertEqual(r.status, 400)
        self.assertEqual((await r.json())["error"]["message"], "mode must be vn or chat")
        r = await self.client.post("/v1/scene/view", headers=FWD, data="x")
        self.assertEqual(r.status, 400)
        r = await self.client.post("/v1/scene/view", headers=FWD, json=["vn"])
        self.assertEqual(r.status, 400)

    async def test_view_echoes_mode(self):
        self.assertEqual(await self.view("vn"), (200, {"mode": "vn"}))

    async def test_view_stores_choices_and_hint(self):
        r = await self.client.post("/v1/scene/view", headers=FWD,
                                   json={"mode": "vn", "choices": "off", "hint": False})
        self.assertEqual((r.status, await r.json()), (200, {"mode": "vn", "choices": "off", "hint": False}))
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        self.assertEqual(data["_view"], {"mode": "vn", "choices": "off", "hint": False})
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat"})
        self.assertEqual((r.status, await r.json()), (200, {"mode": "chat"}))
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        self.assertEqual(data["_view"], {"mode": "chat", "choices": "off", "hint": False})

    async def test_view_rejects_bad_choices_and_hint(self):
        for body, message in (
            ({"mode": "vn", "choices": "sometimes"}, "choices must be every, scenes or off"),
            ({"mode": "vn", "choices": None}, "choices must be every, scenes or off"),
            ({"mode": "vn", "hint": "yes"}, "hint must be true or false"),
            ({"mode": "vn", "hint": 1}, "hint must be true or false"),
        ):
            r = await self.client.post("/v1/scene/view", headers=FWD, json=body)
            self.assertEqual(r.status, 400, body)
            self.assertEqual((await r.json())["error"]["message"], message)

    async def test_view_cors_for_st_origin(self):
        r = await self.client.options("/v1/scene/view", headers={"Origin": ST})
        self.assertEqual(r.status, 204)
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), ST)


class TestWideRenders(ViewBase):
    async def test_chat_mode_render_has_no_size(self):
        await self.ask()
        self.assertNotIn("render_selection", self.comfy.makes()[0][2])

    async def test_vn_mode_renders_wide(self):
        await self.view("vn")
        await self.ask()
        self.assertEqual(self.comfy.makes()[0][2]["render_selection"],
                         {"writer_auto": True, "render_settings": WIDE})

    async def test_regen_follows_current_mode(self):
        await self.ask()
        await self.view("vn")
        await self.regen()
        self.assertEqual(self.comfy.makes()[1][2]["render_selection"]["render_settings"], WIDE)
        await self.view("chat")
        await self.regen()
        self.assertNotIn("render_selection", self.comfy.makes()[2][2])


if __name__ == "__main__":
    unittest.main()
