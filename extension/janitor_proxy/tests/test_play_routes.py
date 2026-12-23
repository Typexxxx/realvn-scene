"""Play page: the /play routes and the Play turn, with a fake AI and a fake scene node (no renders, no network)."""
import asyncio
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, TestClient, TestServer

import play
import proxy
import scheduler
import state
from test_proxy_queue import GateComfy
from test_proxy_regen import CFG, FWD
from test_proxy_vn_layers import BODY, TAG, LayerBase

REPLY = TAG + BODY
GREETING = "*waves* Hi"
DESCRIPTION = "A tall red-haired swordswoman with a scar."


def write_story(root, folder="Mira", name="Mira", messages=None, header=True, header_extra=None, card_extra=None):
    """A story folder as story_import makes it. messages: (text, is_user) pairs; default is a greeting."""
    path = Path(root, folder)
    path.mkdir(parents=True)
    data = {"name": name, "description": DESCRIPTION, "personality": "bold", "scenario": "", "first_mes": GREETING}
    data.update(card_extra or {})
    (path / "card.json").write_text(json.dumps({"spec": "chara_card_v3", "spec_version": "3.0", "data": data}),
                                    encoding="utf-8")
    lines = []
    if header:
        meta = {"state": {"location": "Inn"}, "source": "test", **(header_extra or {})}
        lines.append({"user_name": "Tom", "character_name": name, "create_date": "x",
                      "chat_metadata": {"scene_memory": meta}})
    for text, is_user in ([(GREETING, False)] if messages is None else messages):
        lines.append({"name": "Tom" if is_user else name, "is_user": is_user, "is_system": False,
                      "send_date": "December 16, 2026 9:00pm", "mes": text, "extra": {}})
    (path / "chat.jsonl").write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in lines), encoding="utf-8")
    return path


class PlayBase(LayerBase):
    cfg_extra: dict = {}

    async def get_application(self):
        self.out = tempfile.mkdtemp()
        self.stories = Path(tempfile.mkdtemp(), "stories")
        self.stories.mkdir()
        self.state_file = str(Path(self.out, "chat_state.json"))
        self.record_dir = Path(self.out, "rec")
        self.cfg = {**CFG, "comfy_output_dir": self.out,
                    "record_dir": str(self.record_dir), "state_file": self.state_file,
                    "stories_dir": str(self.stories), **self.cfg_extra}
        self.comfy = GateComfy(self.out)
        self.reply, self.seen = REPLY, []

        async def default(payload, stream):
            return 200, {"choices": [{"message": {"role": "assistant", "content": self.reply}}]}
        self.upstream_fn = default

        async def upstream(payload, stream):
            self.seen.append(payload)
            return await self.upstream_fn(payload, stream)
        self.upstream = upstream
        return proxy.make_app(dict(self.cfg), upstream=upstream, comfy=self.comfy)

    # ---- helpers ----------------------------------------------------------
    @staticmethod
    def url(folder, tail=""):
        return "/play/api/stories/" + quote(folder, safe="") + tail

    async def call(self, method, folder, tail, body=None, client=None, headers=FWD):
        r = await getattr(client or self.client, method)(self.url(folder, tail), headers=headers, json=body)
        return r.status, await r.json()

    async def open(self, folder="Mira"):
        return await self.call("post", folder, "/open", {})

    async def turn(self, text="Hi", folder="Mira"):
        return await self.call("post", folder, "/turn", {"text": text})

    async def picture(self, folder="Mira", client=None):
        return await self.call("get", folder, "/picture", client=client)

    async def wait_picture(self, folder="Mira", want="ok", timeout=3.0, client=None):
        end = time.monotonic() + timeout
        answer = None
        while time.monotonic() < end:
            _, answer = await self.picture(folder, client)
            if answer.get("state") == want:
                return answer
            await asyncio.sleep(0.02)
        self.fail(f"picture never became {want}: {answer}")

    def file_lines(self, folder="Mira"):
        text = Path(self.stories, folder, "chat.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def raw(self, folder="Mira"):
        return Path(self.stories, folder, "chat.jsonl").read_bytes()

    def header(self, folder="Mira"):
        return self.file_lines(folder)[0]["chat_metadata"]["scene_memory"]

    def messages(self, folder="Mira"):
        return self.file_lines(folder)[1:]

    def saved_state(self):
        return json.loads(Path(self.state_file).read_text(encoding="utf-8"))

    def last_user_text(self):
        return [m for m in self.seen[-1]["messages"] if m["role"] == "user"][-1]["content"]


class TestPageAndAuth(PlayBase):
    async def test_page_and_files_need_no_key(self):
        pages = Path(tempfile.mkdtemp())
        (pages / "index.html").write_text("<!doctype html><title>Play</title>", encoding="utf-8")
        (pages / "home.js").write_text("// home", encoding="utf-8")
        with mock.patch.object(play, "PAGE_DIR", pages):
            r = await self.client.get("/play")
            self.assertEqual(r.status, 200)
            self.assertTrue(r.headers["Content-Type"].startswith("text/html"))
            r = await self.client.get("/play/files/core.js")
            self.assertEqual(r.status, 200)
            core = await r.text()
            self.assertIn("function createSceneCore", core)
            self.assertIn("const SceneRoam", core)  # roam.js is spliced after core.js, as build.py does
            r = await self.client.get("/play/files/home.js")
            self.assertEqual(r.status, 200)
            self.assertEqual(await r.text(), "// home")
            for name in ("x.js", "..%2Fproxy.py", "%2E%2E%2Fproxy.py", "..%5Cproxy.py"):
                r = await self.client.get("/play/files/" + name)
                self.assertEqual(r.status, 404, name)

    async def test_api_needs_key(self):
        write_story(self.stories)
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            for method, tail in (("get", ""), ("post", "/open"), ("post", "/turn"), ("post", "/redo"),
                                 ("get", "/picture"), ("post", "/redraw")):
                path = "/play/api/stories" + ("/Mira" + tail if tail else "")
                r = await getattr(self.client, method)(path, headers=headers, json={"text": "Hi"})
                self.assertEqual(r.status, 401, (headers, method, tail))
        self.assertEqual(self.messages(), self.messages())
        self.assertNotIn("play_id", self.header())

    async def test_list(self):
        write_story(self.stories, "Old Tom", "Tom the Old", messages=[("one", False)])
        write_story(self.stories, "Mira", "Mira", messages=[(GREETING, False), ("Hi", True)])
        os.utime(self.stories / "Old Tom" / "chat.jsonl", (1_000_000, 1_000_000))
        r = await self.client.get("/play/api/stories", headers=FWD)
        status, got = r.status, await r.json()
        self.assertEqual(status, 200)
        self.assertEqual([(s["folder"], s["name"], s["messages"]) for s in got],
                         [("Mira", "Mira", 2), ("Old Tom", "Tom the Old", 1)])

    async def test_open_unknown_folder_404(self):
        for folder in ("nope", "../x"):
            status, got = await self.open(folder)
            self.assertEqual((status, got), (404, {"error": {"message": "no such story"}}), folder)


class TestOpen(PlayBase):
    async def test_open_makes_play_id_and_vn_view(self):
        write_story(self.stories)
        status, first = await self.open()
        self.assertEqual(status, 200)
        self.assertRegex(first["play_id"], r"^[0-9a-f]{16}$")
        self.assertEqual(self.header()["play_id"], first["play_id"])
        self.assertEqual((first["name"], first["user_name"]), ("Mira", "Tom"))
        self.assertEqual(first["messages"], [{"id": "m0s0", "name": "Mira", "is_user": False, "mes": GREETING}])
        _, second = await self.open()
        self.assertEqual(second["play_id"], first["play_id"])
        self.assertEqual(self.saved_state()["_view"]["mode"], "vn")

    async def test_open_restores_bridge_copy(self):
        write_story(self.stories, header_extra={"play_id": "abcd1234abcd1234", "bridge": {"place": "Kitchen"}})
        status, _ = await self.open()
        self.assertEqual(status, 200)
        self.assertEqual(self.saved_state()["play:abcd1234abcd1234"]["place"], "Kitchen")

    async def test_open_keeps_a_known_bridge_entry(self):
        write_story(self.stories, header_extra={"play_id": "abcd1234abcd1234", "bridge": {"place": "Kitchen"}})
        await self.open()
        await self.turn()
        _, _ = await self.open()
        self.assertEqual(self.saved_state()["play:abcd1234abcd1234"]["place"], "Tavern")

    async def test_open_broken_line_names_the_line_and_writes_nothing(self):
        path = write_story(self.stories)
        with open(path / "chat.jsonl", "a", encoding="utf-8") as f:
            f.write("{not json\n")
        before = self.raw()
        status, got = await self.open()
        self.assertEqual((status, got["error"]["message"]), (500, "line 3 of chat.jsonl is broken"))
        self.assertEqual(self.raw(), before)


class TestTurn(PlayBase):
    async def test_turn_saves_both_lines(self):
        write_story(self.stories)
        await self.open()
        status, got = await self.turn("Hi")
        self.assertEqual(status, 200)
        self.assertEqual(got["player"]["mes"], "Hi")
        self.assertEqual((got["player"]["is_user"], got["player"]["name"]), (True, "Tom"))
        self.assertFalse(got["reply"]["is_user"])
        mes = got["reply"]["mes"]
        self.assertNotIn("[[", mes)
        self.assertIn("moonlit garden", mes)
        saved = self.messages()
        self.assertEqual([m["mes"] for m in saved][-2:], ["Hi", mes])
        self.assertEqual(len(saved), 3)
        self.assertEqual(got["reply"]["id"], "m2s0")
        self.assertRegex(saved[-1]["send_date"], r"^[A-Z][a-z]+ \d{1,2}, 20\d\d \d{1,2}:\d\d[ap]m$")
        self.assertIn(DESCRIPTION, self.seen[-1]["messages"][0]["content"])
        self.assertIn("bridge", self.header())

    async def test_turn_uses_story_key(self):
        write_story(self.stories)
        _, opened = await self.open()
        await self.turn()
        data = self.saved_state()
        self.assertEqual(sorted(k for k in data if k != "_view"), ["play:" + opened["play_id"]])
        self.assertEqual(data["play:" + opened["play_id"]]["place"], "Tavern")
        self.assertEqual(self.header()["bridge"]["place"], "Tavern")
        self.assertNotIn("rooms", self.header()["bridge"])

    async def test_turn_no_capture_no_record(self):
        write_story(self.stories)
        await self.open()
        await self.turn()
        for folder in (self.record_dir,):
            self.assertEqual(list(folder.glob("*")) if folder.exists() else [], [])

    async def test_turn_ai_error_saves_nothing(self):
        write_story(self.stories)
        await self.open()

        async def failing(payload, stream):
            return 500, {"error": {"message": "boom"}}
        self.upstream_fn = failing
        before = self.raw()
        status, got = await self.turn("Hi")
        self.assertEqual(status, 502)
        self.assertEqual(got, {"error": {"message": "The AI did not answer (status 500). Your line was not sent."}})
        self.assertEqual(self.raw(), before)

    async def test_turn_blank_text_400(self):
        write_story(self.stories)
        await self.open()
        before = self.raw()
        for body in ({"text": "  "}, {}, {"text": 5}, None):
            status, got = await self.call("post", "Mira", "/turn", body)
            self.assertEqual((status, got), (400, {"error": {"message": "Say something first."}}), body)
        self.assertEqual(self.raw(), before)
        self.assertEqual(self.seen, [])

    async def test_turn_busy_409(self):
        write_story(self.stories)
        await self.open()
        release, reached = asyncio.Event(), asyncio.Event()

        async def held(payload, stream):
            reached.set()
            await release.wait()
            return 200, {"choices": [{"message": {"role": "assistant", "content": "Held reply."}}]}
        self.upstream_fn = held
        first = asyncio.create_task(self.turn("one"))
        await asyncio.wait_for(reached.wait(), 3)
        status, got = await self.turn("two")
        self.assertEqual((status, got), (409, {"error": {"message": "a turn is still running"}}))
        release.set()
        self.assertEqual((await first)[0], 200)
        self.assertEqual([m["mes"] for m in self.messages()], [GREETING, "one", "Held reply."])

    async def test_turn_unknown_story_404(self):
        status, got = await self.turn("Hi", "nope")
        self.assertEqual((status, got), (404, {"error": {"message": "no such story"}}))

    async def test_turn_on_header_only_story(self):
        write_story(self.stories, messages=[])
        status, got = await self.turn("Hello")
        self.assertEqual(status, 200)
        self.assertEqual([m["mes"] for m in self.messages()][0], "Hello")
        self.assertEqual(len(self.messages()), 2)
        self.assertEqual([m["role"] for m in self.seen[-1]["messages"]], ["system", "user"])
        self.assertIn("play_id", self.header())

    async def test_turn_on_story_with_no_chat_file(self):
        path = write_story(self.stories, messages=[])
        (path / "chat.jsonl").unlink()
        status, _ = await self.turn("Hello")
        self.assertEqual(status, 200)
        self.assertEqual(len(self.messages()), 2)

    async def test_folder_names_unicode(self):
        write_story(self.stories, "Café (2)", "Café")
        status, opened = await self.open("Café (2)")
        self.assertEqual((status, opened["name"]), (200, "Café"))
        status, _ = await self.turn("Hi", "Café (2)")
        self.assertEqual(status, 200)
        self.assertEqual(len(self.messages("Café (2)")), 3)

    async def test_imported_chat_ending_on_player_line(self):
        write_story(self.stories, messages=[(GREETING, False), ("Where are we?", True)])
        await self.open()
        status, got = await self.turn("Hello?")
        self.assertEqual(status, 200)
        self.assertEqual([m["mes"] for m in self.messages()][:3], [GREETING, "Where are we?", "Hello?"])
        self.assertEqual(len(self.messages()), 4)
        self.reply = "A second answer."
        status, redone = await self.call("post", "Mira", "/redo")
        self.assertEqual(status, 200)
        self.assertEqual(redone["reply"]["mes"], "A second answer.")
        last = self.messages()[-1]
        self.assertEqual((len(self.messages()), last["mes"], last["swipes"][-1]), (4, "A second answer.", "A second answer."))


class TestRedo(PlayBase):
    async def test_redo_replaces_reply(self):
        write_story(self.stories)
        await self.open()
        self.reply = TAG + BODY + " R1"
        _, first = await self.turn("Hi")
        await self.wait_picture()
        made = len(self.comfy.makes())
        self.reply = TAG + BODY + " R2"
        status, got = await self.call("post", "Mira", "/redo")
        self.assertEqual(status, 200)
        self.assertTrue(got["reply"]["mes"].endswith("R2"))
        self.assertEqual(got["reply"]["id"], "m2s1")
        saved = self.messages()
        self.assertEqual(len(saved), 3)
        self.assertEqual(saved[-1]["swipes"], [first["reply"]["mes"], got["reply"]["mes"]])
        self.assertEqual(saved[-1]["mes"], got["reply"]["mes"])
        self.assertEqual(self.last_user_text().split("\n\n")[0], "[Player message]\nHi")
        self.assertEqual([m["role"] for m in self.seen[0]["messages"]], [m["role"] for m in self.seen[1]["messages"]])
        await self.wait_picture()
        ids = [c[2]["request_id"] for c in self.comfy.makes()]
        self.assertTrue(set(ids[:made]).isdisjoint(ids[made:]), ids)
        self.assertGreater(len(ids), made)

    async def test_redo_nothing_400(self):
        write_story(self.stories)
        await self.open()
        before = self.raw()
        status, got = await self.call("post", "Mira", "/redo")
        self.assertEqual((status, got), (400, {"error": {"message": "nothing to redo"}}))
        self.assertEqual(self.raw(), before)

    async def test_redo_ai_error_keeps_the_reply(self):
        write_story(self.stories)
        await self.open()
        await self.turn("Hi")
        before = self.raw()

        async def failing(payload, stream):
            return 500, {"error": {"message": "boom"}}
        self.upstream_fn = failing
        status, got = await self.call("post", "Mira", "/redo")
        self.assertEqual(status, 502)
        self.assertEqual(self.raw(), before)


class TestPictures(PlayBase):
    async def test_picture_states(self):
        write_story(self.stories, "A", "Mira")
        write_story(self.stories, "B", "Bea")
        release, reached = self.comfy.hold(1)
        await self.open("A")
        await self.open("B")
        self.assertEqual((await self.picture("A"))[1]["state"], "kept")  # nothing drawn yet
        await self.turn("Hi", "A")
        await asyncio.wait_for(reached.wait(), 3)
        status, got = await self.picture("A")
        self.assertEqual((status, got["state"], got["reason"]), (200, "none", ""))
        self.assertIn("step", got)
        self.assertEqual((await self.picture("B"))[1]["state"], "kept")  # never A's picture
        release.set()
        got = await self.wait_picture("A")
        self.assertTrue(got["url"].startswith("/img/"), got)
        self.assertTrue(got["room"].startswith("/img/"), got)
        self.assertEqual(got["layer"], "sprite")
        self.assertEqual((await self.picture("B"))[1]["state"], "kept")
        saved = self.messages("A")[-1]["extra"]["scene_memory"]["picture"]
        self.assertEqual(saved["layer"], "sprite")
        for name in (saved["file"], saved["room"]):
            self.assertFalse(Path(name).is_absolute())
            self.assertTrue(Path(self.out, name).is_file(), name)
        # a new bridge on the same folders answers from the saved files
        app = proxy.make_app(dict(self.cfg), upstream=self.upstream, comfy=self.comfy)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            _, again = await self.picture("A", client)
            self.assertEqual((again["state"], again["layer"]), ("ok", "sprite"))
            self.assertTrue(again["url"].startswith("/img/") and again["room"].startswith("/img/"))
            self.assertEqual((await self.picture("B", client))[1]["state"], "kept")
        finally:
            await client.close()

    async def test_picture_links_stable(self):
        write_story(self.stories)
        await self.open()
        await self.turn("Hi")
        first = await self.wait_picture()
        _, second = await self.picture()
        self.assertEqual((first["url"], first["room"]), (second["url"], second["room"]))

    async def test_picture_failed(self):
        write_story(self.stories)
        await self.open()
        self.comfy.fail_makes = [RuntimeError("no")] * 8
        await self.turn("Hi")
        got = await self.wait_picture(want="failed")
        self.assertEqual(got["reason"], "the picture could not be drawn")

    async def test_picture_kept_turn_has_no_new_picture(self):
        write_story(self.stories)
        await self.open()
        self.reply = "No scene paragraph here."
        await self.turn("Hi")
        self.assertEqual((await self.picture())[1]["state"], "kept")

    async def test_redraw_other_chat_404(self):
        write_story(self.stories, "A", "Mira")
        write_story(self.stories, "B", "Bea")
        await self.open("A")
        await self.open("B")
        message = "Play a turn first: PIC redraws this story's last scene."
        status, got = await self.call("post", "B", "/redraw", {})
        self.assertEqual((status, got), (404, {"error": {"message": message}}))
        await self.turn("Hi", "A")
        await self.wait_picture("A")
        status, got = await self.call("post", "B", "/redraw", {})
        self.assertEqual((status, got), (404, {"error": {"message": message}}))

    async def test_redraw_saves_picture(self):
        write_story(self.stories)
        await self.open()
        await self.turn("Hi")
        await self.wait_picture()
        old = self.messages()[-1]["extra"]["scene_memory"]["picture"]
        status, got = await self.call("post", "Mira", "/redraw", {})
        self.assertEqual(status, 200)
        self.assertTrue(got["url"])
        new = self.messages()[-1]["extra"]["scene_memory"]["picture"]
        self.assertNotEqual(new["file"], old["file"])
        self.assertTrue(Path(self.out, new["file"]).is_file())
        _, shown = await self.picture()
        self.assertEqual(shown["state"], "ok")


class TestMarks(AioHTTPTestCase):
    """The marks handed to chat() come from every reply in the file, not only those that fit the prompt."""

    async def get_application(self):
        self.stories = Path(tempfile.mkdtemp(), "stories")
        self.stories.mkdir()
        replies = ["First reply, quite long.", "Second reply, also long.", "Third reply, long as well."]
        messages = [(GREETING, False)]
        for i, text in enumerate(replies):
            messages += [(f"player {i} says something", True), (text, False)]
        write_story(self.stories, messages=messages)
        self.replies = [GREETING, *replies]
        self.got = {}
        cfg = {**CFG, "stories_dir": str(self.stories), "play_history_chars": 5}

        async def fake_chat(request, inline_image=True, attempt=None, *, body=None, chat_key=None, card=None, marks=None):
            self.got = {"body": body, "chat_key": chat_key, "card": card, "marks": marks, "inline": inline_image,
                        "story_id": attempt.story_id, "render_key": attempt.render_key}
            attempt.complete("Reply.")
            return web.json_response({"choices": [{"message": {"content": "Reply."}}]})

        def story_marks(messages):
            return {m["content"] for m in messages if m["role"] == "assistant"}
        app = web.Application()
        play.add_routes(app, cfg=cfg, chat=fake_chat, states=state.ChatStates(""),
                        check_auth=proxy.check_auth, find=lambda token: None, register=lambda name: None,
                        story_marks=story_marks, last_render={}, slot=scheduler.GpuSlot(), regen=None,
                        view={"mode": "chat"}, public_base=lambda request: "", output_root=Path(tempfile.mkdtemp()))
        return app

    async def test_marks_from_all_replies(self):
        r = await self.client.post("/play/api/stories/Mira/turn", headers=FWD, json={"text": "Go"})
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual(self.got["marks"], set(self.replies))
        self.assertLess(len(self.got["body"]["messages"]), 1 + len(self.replies) * 2 + 2)  # the prompt was cut
        self.assertEqual(self.got["body"]["messages"][-1], {"role": "user", "content": "Go"})
        self.assertRegex(self.got["chat_key"], r"^play:[0-9a-f]{16}$")
        self.assertRegex(self.got["story_id"], r"^play:[0-9a-f]{16}:7$")  # the index of the new player line
        self.assertRegex(self.got["render_key"], r"^[0-9a-f]{32}$")
        self.assertFalse(self.got["inline"])
        card = self.got["card"]
        self.assertEqual((card.name, card.appearance, card.traits), ("Mira", DESCRIPTION, "bold"))

    async def test_redo_marks_stop_before_the_redone_reply(self):
        await self.client.post("/play/api/stories/Mira/turn", headers=FWD, json={"text": "Go"})
        r = await self.client.post("/play/api/stories/Mira/redo", headers=FWD, json={})
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual(self.got["marks"], set(self.replies))
        self.assertRegex(self.got["story_id"], r"^play:[0-9a-f]{16}:7$")  # the same player line as the turn


class TestLore(PlayBase):
    CASTLE = {"entries": [{"id": "c1", "keys": ["castle"], "content": "Castle lore."}]}

    async def test_turn_records_lore_log_and_last(self):
        write_story(self.stories, card_extra={"character_book": self.CASTLE})
        await self.open()
        status, _ = await self.turn("to the castle")
        self.assertEqual(status, 200)
        meta = self.header()
        self.assertEqual(meta["lore_log"], {"2": ["c1"]})
        self.assertEqual(meta["lore_last"], {"at": 2, "used": ["c1"], "left_out": 0})

    async def test_redo_overwrites_lore_log_index(self):
        write_story(self.stories, card_extra={"character_book": self.CASTLE})
        await self.open()
        await self.turn("to the castle")
        self.assertEqual(self.header()["lore_log"], {"2": ["c1"]})
        status, _ = await self.call("post", "Mira", "/lore", {"entries": [{"id": "c1", "enabled": False}]})
        self.assertEqual(status, 200)
        status, _ = await self.call("post", "Mira", "/redo")
        self.assertEqual(status, 200)
        meta = self.header()
        self.assertNotIn("2", meta["lore_log"])
        self.assertEqual(meta["lore_last"], {"at": 2, "used": [], "left_out": 0})

    async def test_sticky_survives_redo_of_next_turn(self):
        write_story(self.stories, card_extra={"character_book": {"entries": [
            {"id": 5, "keys": ["castle"], "content": "The castle is old.", "extensions": {"sticky": 4}}]}})
        await self.open()
        status, _ = await self.turn("to the castle")
        self.assertEqual(status, 200)
        status, _ = await self.turn("hello")
        self.assertEqual(status, 200)
        self.assertIn("The castle is old.", json.dumps(self.seen[-1]["messages"]))
        status, _ = await self.call("post", "Mira", "/redo")
        self.assertEqual(status, 200)
        self.assertIn("The castle is old.", json.dumps(self.seen[-1]["messages"]))
        self.assertEqual(self.header()["lore_log"], {"2": ["5"]})

    async def test_lore_get(self):
        write_story(self.stories, card_extra={"character_book": {
            "scan_depth": 3, "entries": [{"id": "c1", "keys": ["castle"], "content": "Castle lore."}]}})
        await self.open()
        status, got = await self.call("get", "Mira", "/lore")
        self.assertEqual(status, 200)
        self.assertEqual((got["scan_depth"], got["recursive"], got["token_budget"]), (3, True, None))
        self.assertEqual(got["budget_chars"], 20000)
        self.assertEqual(got["fired"], [])
        self.assertEqual([e["id"] for e in got["entries"]], ["c1"])
        self.assertEqual(got["entries"][0]["content"], "Castle lore.")
        await self.turn("to the castle")
        status, got = await self.call("get", "Mira", "/lore")
        self.assertEqual(status, 200)
        self.assertEqual(got["fired"], ["c1"])

    async def test_lore_post_saves_card(self):
        write_story(self.stories)
        await self.open()
        card_path = Path(self.stories, "Mira", "card.json")
        before = card_path.read_text(encoding="utf-8")
        status, got = await self.call("post", "Mira", "/lore",
                                      {"entries": [{"keys": ["dragon"], "content": "Dragon lore."}]})
        self.assertEqual(status, 200)
        after = card_path.read_text(encoding="utf-8")
        self.assertNotEqual(after, before)
        card = json.loads(after)
        self.assertEqual(card["data"]["character_book"]["entries"][0]["content"], "Dragon lore.")
        self.assertEqual(got["entries"][0]["keys"], ["dragon"])
        self.assertEqual(got["budget_chars"], 20000)
        status, again = await self.call("get", "Mira", "/lore")
        self.assertEqual(status, 200)
        self.assertEqual(got, again)

    async def test_lore_post_409_while_busy(self):
        write_story(self.stories)
        await self.open()
        release, reached = asyncio.Event(), asyncio.Event()

        async def held(payload, stream):
            reached.set()
            await release.wait()
            return 200, {"choices": [{"message": {"role": "assistant", "content": "Held reply."}}]}
        self.upstream_fn = held
        task = asyncio.create_task(self.turn("one"))
        await asyncio.wait_for(reached.wait(), 3)
        status, got = await self.call("post", "Mira", "/lore", {"entries": []})
        self.assertEqual((status, got), (409, {"error": {"message": "a turn is still running"}}))
        release.set()
        self.assertEqual((await task)[0], 200)

    async def test_lore_post_400_bad_body(self):
        write_story(self.stories)
        await self.open()
        before = Path(self.stories, "Mira", "card.json").read_bytes()
        status, got = await self.call("post", "Mira", "/lore", {"entries": "x"})
        self.assertEqual(status, 400)
        self.assertTrue(got["error"]["message"])
        r = await self.client.post(self.url("Mira", "/lore"), headers={**FWD, "Content-Type": "application/json"},
                                   data=b"{oops")
        self.assertEqual(r.status, 400)
        self.assertTrue((await r.json())["error"]["message"])
        self.assertEqual(Path(self.stories, "Mira", "card.json").read_bytes(), before)

    async def test_lore_routes_need_key(self):
        write_story(self.stories)
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            r = await self.client.get(self.url("Mira", "/lore"), headers=headers)
            self.assertEqual(r.status, 401)
            r = await self.client.post(self.url("Mira", "/lore"), headers=headers, json={"entries": []})
            self.assertEqual(r.status, 401)


class TestSaves(PlayBase):
    async def test_new_routes_need_key(self):
        routes = (("get", "/saves", None), ("post", "/saves", {}),
                  ("post", "/saves/20261217-120000-aaaa/load", {}),
                  ("post", "/saves/20261217-120000-aaaa/branch", {}),
                  ("post", "/rewind", {"index": 0}), ("get", "/album", None))
        for method, tail, body in routes:
            for headers in ({}, {"Authorization": "Bearer wrong"}):
                kwargs = {"headers": headers}
                if method == "post":
                    kwargs["json"] = body
                r = await getattr(self.client, method)(self.url("Mira", tail), **kwargs)
                self.assertEqual(r.status, 401, (method, tail, headers))

    async def test_save_and_list_slots(self):
        write_story(self.stories)
        status, meta = await self.call("post", "Mira", "/saves", {})
        self.assertEqual(status, 200)
        self.assertEqual((meta["name"], meta["picture"]), ("Quick save", None))
        status, slots = await self.call("get", "Mira", "/saves")
        self.assertEqual(status, 200)
        self.assertEqual([s["name"] for s in slots], ["Quick save"])
        self.assertEqual(slots[0]["id"], meta["id"])

    async def test_rewind_busy_409(self):
        write_story(self.stories)
        await self.open()
        release, reached = asyncio.Event(), asyncio.Event()

        async def held(payload, stream):
            reached.set()
            await release.wait()
            return 200, {"choices": [{"message": {"role": "assistant", "content": "Held reply."}}]}
        self.upstream_fn = held
        task = asyncio.create_task(self.turn("one"))
        await asyncio.wait_for(reached.wait(), 3)
        before = self.raw()
        status, got = await self.call("post", "Mira", "/rewind", {"index": 0})
        self.assertEqual((status, got), (409, {"error": {"message": "A turn is still running."}}))
        self.assertEqual(self.raw(), before)
        release.set()
        self.assertEqual((await task)[0], 200)

    async def test_branch_shows_in_stories(self):
        write_story(self.stories)
        _, meta = await self.call("post", "Mira", "/saves", {})
        status, got = await self.call("post", "Mira", "/saves/" + meta["id"] + "/branch", {})
        self.assertEqual((status, got), (200, {"folder": "Mira (branch 1)"}))
        r = await self.client.get("/play/api/stories", headers=FWD)
        got = await r.json()
        self.assertIn("Mira (branch 1)", [s["folder"] for s in got])

    async def test_list_has_cover_people_chapter(self):
        write_story(self.stories)
        r = await self.client.get("/play/api/stories", headers=FWD)
        entry = (await r.json())[0]
        self.assertEqual((entry["cover"], entry["people"], entry["chapter"]), (None, [], ""))


CARD_BODY = json.dumps({"spec": "chara_card_v3", "spec_version": "3.0",
                        "data": {"name": "Test Mia", "description": "A test.", "personality": "",
                                 "scenario": "", "first_mes": "Hi.", "mes_example": ""}}).encode()


class TestImport(PlayBase):
    async def post_import(self, body, filename="upload", headers=FWD):
        r = await self.client.post("/play/api/import?filename=" + quote(filename), headers=headers, data=body)
        return r.status, (await r.json() if r.content_type == "application/json" else {})

    async def test_import_card_appears_in_list(self):
        status, got = await self.post_import(CARD_BODY, "mia.json")
        self.assertEqual(status, 200, got)
        self.assertEqual(got["name"], "Test Mia")
        r = await self.client.get("/play/api/stories", headers=FWD)
        self.assertIn("Test Mia", [s["name"] for s in await r.json()])

    async def test_import_empty_body_400(self):
        status, got = await self.post_import(b"", "mia.json")
        self.assertEqual(status, 400)
        self.assertTrue(got["error"]["message"])

    async def test_import_bad_bytes_400(self):
        status, got = await self.post_import(b"not a card", "x.json")
        self.assertEqual(status, 400)
        self.assertTrue(got["error"]["message"])

    async def test_import_needs_key(self):
        status, _ = await self.post_import(CARD_BODY, "mia.json", headers={})
        self.assertEqual(status, 401)

    async def test_import_too_big_413(self):
        old = play.IMPORT_MAX
        play.IMPORT_MAX = 10
        try:
            status, got = await self.post_import(b"x" * 11, "x.json")
        finally:
            play.IMPORT_MAX = old
        self.assertEqual(status, 413)
        self.assertTrue(got["error"]["message"])


if __name__ == "__main__":
    unittest.main()
