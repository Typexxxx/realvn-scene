import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import face
import proxy
import state
import story
from test_proxy import FWD, MSGS, sse
from test_proxy_faces import FaceBase

NEW = "[scene: new; face: joy]\n"


class StoryBase(FaceBase):
    def extra_cfg(self, out):
        self.state_file = str(Path(out) / "chat_state.json")
        return {"state_file": self.state_file}

    def msgs(self, *visible):
        """The request after the client holds these bot replies (as the client saw them)."""
        out = list(MSGS)
        for i, text in enumerate(visible, 1):
            out += [{"role": "assistant", "content": text}, {"role": "user", "content": f"u{i}"}]
        return out

    async def say(self, msgs, reply, pieces=None, *, path="/v1/chat/completions"):
        """One chat request; pieces make the upstream stream. Returns the JSON reply, or the raw stream."""
        if pieces:
            self.upstream_fn = self.stream_upstream(pieces)
        else:
            self.upstream_fn, self.reply = self.default_upstream, reply
        r = await self.client.post(path, headers=FWD, json={"messages": msgs, "stream": bool(pieces)})
        return await r.read() if pieces else await r.json()

    def stream_upstream(self, pieces):
        async def up(payload, stream):
            async def gen():
                for p in pieces:
                    yield sse(p)
                yield b"data: [DONE]\n\n"
            return gen()
        return up

    async def story_map(self, marks, headers=FWD):
        r = await self.client.post("/v1/scene/story", headers=headers, json={"marks": marks})
        return r.status, await r.json()

    def saved(self):
        """The one chat's story as the state file holds it."""
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return next(v["story"] for v in data.values() if "story" in v)

    def line(self):
        return self.seen[-1]["messages"][-1]["content"]

    @staticmethod
    def text(data):
        return data["choices"][0]["message"]["content"]


class TestHeartmorrowStory(StoryBase):
    async def date_turn(self, date, player, text, messages, *, stream=False):
        payload = {"messages": messages, "stream": stream}
        self.reply = text
        self.upstream_fn = self.stream_upstream([text]) if stream else self.default_upstream
        headers = {**FWD, "X-Heartmorrow-Date-Id": date, "X-Heartmorrow-Player-Message-Id": player}
        response = await self.client.post("/st/v1/chat/completions", headers=headers, json=payload)
        self.assertEqual(response.status, 200)
        return await response.read()

    def date_story(self, date):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return data["heartmorrow:" + date]["story"]["scenes"]

    async def test_three_date_turns_continue_one_story(self):
        messages = self.msgs()
        with self.assertLogs("proxy", level="INFO") as logs:
            for index, venue in enumerate(("Terrace", "Gallery", "Courtyard"), 1):
                prompt = [
                    {"role": "system", "content": f"Dossier {index}; venue {venue}; previous-date summary {index}."},
                    *(messages if index == 1 else [{"role": "user", "content": f"I explore the {venue}."}]),
                ]
                reply = NEW + f"She opens the doors to the {venue}.\n[[story: title={venue}]]"
                await self.date_turn("date-a", f"player-{index}", reply, prompt, stream=index == 2)
        keys = [line.rsplit(" ", 1)[-1] for line in logs.output if "heartmorrow chat key:" in line]
        self.assertEqual(keys, ["heartmorrow:date-a"] * 3)
        _, page = await self.story_map([story.fingerprint("She opens the doors to the Courtyard.")])
        self.assertEqual([scene["title"] for scene in page["scenes"]], ["Terrace", "Gallery", "Courtyard"])

        await self.date_turn("date-b", "player-1", NEW + "She opens a new door.\n[[story: title=Other Date]]", messages)
        self.assertEqual(len(self.date_story("date-a")), 3)
        other, = self.date_story("date-b")
        self.assertIsNone(other["parent"])
        self.assertEqual(other["title"], "Other Date")

    async def test_heartmorrow_date_keeps_old_hidden_line(self):
        first = (NEW + "[[state: place=Foyer]]\nShe greets you.\n"
                 "[[story: title=Arrival; next=I wave | I smile; chapter=The Inn; arc=Talk | Leave]]")
        await self.date_turn("date-a", "player-1", first,
                             [{"role": "system", "content": "Dossier."}, *self.msgs()])
        self.assertNotIn(story.HINT, self.line())
        await self.date_turn("date-a", "player-2", NEW + "She walks to the river.",
                             [{"role": "system", "content": "Dossier."}, *self.msgs("She greets you.")])
        self.assertNotIn(story.HINT, self.line())
        self.assertNotIn(story.NEXT_AGAIN, self.line())

    async def test_regen_uses_original_story_parent(self):
        await self.date_turn("date-a", "player-1", NEW + "[[state: place=Foyer]]\nShe greets you.\n[[story: title=Arrival]]",
                             self.msgs())
        await self.date_turn("date-a", "player-2", NEW + "She walks to the river.\n[[story: title=River]]",
                             self.msgs("She greets you."))
        await self.date_turn("date-a", "player-3", NEW + "[[state: place=Hill]]\nShe climbs the hill.\n[[story: title=Hill]]",
                             self.msgs("She greets you.", "She walks to the river."))
        # The revised prompt would choose Hill as parent if the original choice were lost.
        await self.date_turn("date-a", "player-2", NEW + "She takes the bridge.\n[[story: title=Bridge]]",
                             self.msgs("She climbs the hill."), stream=True)
        self.assertIn("place=Foyer", self.line())
        _, page = await self.story_map([story.fingerprint("She takes the bridge.")])
        self.assertEqual([scene["title"] for scene in page["scenes"]], ["Arrival", "Bridge"])
        first, second, third = self.date_story("date-a")
        self.assertEqual((second["parent"], third["parent"]), (first["id"], second["id"]))
        self.assertEqual([scene["turns"] for scene in (first, second, third)], [1, 1, 1])


class TestHiddenLine(StoryBase):
    async def test_hidden_line_has_story_rule(self):
        msgs = self.msgs()
        await self.say(msgs, "She waves.")
        line = self.line()
        self.assertTrue(line.startswith("[Player message]\n" + msgs[-1]["content"] + "\n\n[How to answer]\n"))
        self.assertIn(state.INSTRUCTION, line)
        self.assertIn("[[story:", line)
        self.assertTrue(line.endswith(story.instruction(story.empty(), None, every=True, hint=True)))
        self.assertIn(story.FIRST, line)

    async def test_later_st_turn_keeps_format_at_end_after_system_messages_are_lifted(self):
        visible = "They reach the inn."
        await self.say(self.msgs(), visible + "\n[[story: next=I sit | I wait; chapter=The Inn; arc=Talk | Leave]]",
                       path="/st/v1/chat/completions")
        msgs = [{"role": "system", "content": "Character and setting."}, *self.msgs(visible, "She nods.")]
        msgs[-1]["name"] = "Kai"
        # A client can also send a post-history system message.
        msgs.append({"role": "system", "content": "Stay in character."})
        await self.say(msgs, None, pieces=["She smiles."], path="/st/v1/chat/completions")
        sent = self.seen[-1]["messages"]
        # Systems become a preamble on providers that lift them; dialogue keeps its order.
        dialogue = [msg for msg in sent if msg["role"] != "system"]
        last = dialogue[-1]
        self.assertTrue(last["content"].startswith("[Player message]\nu2\n\n"))
        self.assertIn(state.INSTRUCTION, last["content"])
        self.assertIn(story.PLAN.format(step="Talk"), last["content"])
        self.assertTrue(last["content"].endswith("]]"))
        self.assertEqual(last["name"], "Kai")
        self.assertEqual(sent[:-2], msgs[:-2])
        self.assertEqual(sent[-1], msgs[-1])

    async def test_multipart_user_keeps_media_and_gets_final_format_text(self):
        parts = [{"type": "text", "text": "Look at this."},
                 {"type": "image_url", "image_url": {"url": "https://example.com/scene.png"}}]
        await self.say([{"role": "user", "content": parts}], "She waves.")
        sent = self.seen[-1]["messages"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["content"][:-1], parts)
        tail = sent[0]["content"][-1]
        self.assertEqual(tail["type"], "text")
        self.assertTrue(tail["text"].startswith("[How to answer]\n"))
        self.assertTrue(tail["text"].endswith("]]"))

    async def test_reply_cap_grows_by_hidden_tokens(self):  # live: ST's 300-token cap cut the tag off or left it out
        self.upstream_fn, self.reply = self.default_upstream, "She waves."
        for field in ("max_tokens", "max_completion_tokens"):
            await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": self.msgs(), field: 300})
            self.assertEqual(self.seen[-1][field], 300 + proxy.HIDDEN_TOKENS)
        await self.client.post("/v1/chat/completions", headers=FWD, json={"messages": self.msgs()})
        self.assertNotIn("max_tokens", self.seen[-1])  # no cap stays no cap

    async def test_every_reply_asks_for_next_by_default(self):
        visible = "They reach the inn."
        await self.say(self.msgs(), visible + "\n[[story: title=Inn; next=I sit | I wait; chapter=The Inn; arc=Talk | Leave]]")
        await self.say(self.msgs(visible), "More.")
        self.assertIn(story.NEXT_AGAIN, self.line())
        self.assertIn("This reply must end with", self.line())

    async def test_choices_scenes_setting_restores_the_six_turn_rule(self):
        visible = "They reach the inn."
        await self.say(self.msgs(), visible + "\n[[story: title=Inn; next=I sit | I wait; chapter=The Inn; arc=Talk | Leave]]")
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "choices": "scenes"})
        self.assertEqual(r.status, 200)
        await self.say(self.msgs(visible), "More.")
        self.assertNotIn(story.NEXT_AGAIN, self.line())

    async def test_hint_in_first_hidden_line_and_off_setting(self):
        await self.say([{"role": "user", "content": "first chat"}], "She waves.")
        self.assertIn(story.HINT, self.line())
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "hint": False})
        self.assertEqual(r.status, 200)
        await self.say([{"role": "user", "content": "second chat"}], "She nods.")
        self.assertNotIn(story.HINT, self.line())

    async def test_plan_line_after_arc(self):
        visible = "She waves."
        await self.say(self.msgs(), visible + "\n[[story: title=Inn; next=a | b; chapter=The Inn; arc=Talk | Leave]]")
        await self.say(self.msgs(visible), "More.")
        self.assertIn(story.PLAN.format(step="Talk"), self.line())
        self.assertNotIn(story.ARC, self.line())
        self.assertNotIn("Current scene state", self.line())  # a story alone is no scene state


class TestStoryOff(StoryBase):
    def extra_cfg(self, out):
        return {**super().extra_cfg(out), "story_map": False}

    async def test_story_off_adds_nothing(self):
        data = await self.say(self.msgs(), "She waves.\n[[story: title=Arrival]]")
        self.assertNotIn("[[story:", self.line())
        self.assertIn("[[story: title=Arrival]]", self.text(data))  # not read, not removed
        self.assertFalse(Path(self.state_file).exists())
        self.assertEqual(await self.story_map([story.fingerprint("She waves.")]), (200, {"on": False}))


class TestStripAndStore(StoryBase):
    async def test_story_tag_hidden_nonstream(self):
        data = await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival; next=I wave | I sit]]")
        self.assertNotIn("[[story", self.text(data))
        self.assertEqual(self.text(data).strip(), "She waves.")
        status, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual(status, 200)
        self.assertEqual([s["title"] for s in got["scenes"]], ["Arrival"])
        self.assertEqual(got["next"], ["I wave", "I sit"])
        self.assertEqual(got["current"], got["scenes"][0]["id"])

    async def test_story_tag_hidden_in_stream(self):
        raw = await self.say(self.msgs(), None, pieces=["She waves.\n[[sto", "ry: title=Arr", "ival]]"])
        self.assertNotIn(b"[[", raw)
        self.assertNotIn(b"story", raw)
        self.assertIn(b"waves", raw)
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Arrival"])

    async def test_story_tag_never_closed_hidden_in_stream(self):
        raw = await self.say(self.msgs(), None, pieces=["She waves.\n[[story: title=Arrival; next=I wa"])
        self.assertNotIn(b"[[", raw)
        self.assertNotIn(b"story", raw)
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Arrival"])

    async def test_second_scene_parent_and_ended(self):
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival; next=I wave]]")
        await self.say(self.msgs("She waves."), NEW + "The woods.\n[[story: title=Woods; ended=They met; next=I run]]")
        _, got = await self.story_map([story.fingerprint("The woods.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Arrival", "Woods"])
        self.assertEqual(got["scenes"][0]["summary"], "They met")
        self.assertEqual(got["current"], got["scenes"][1]["id"])
        saved = self.saved()["scenes"]
        self.assertEqual(saved[1]["parent"], saved[0]["id"])

    async def test_live2_markdown_arc_and_end_tag_reach_story_map(self):
        path = "/st/v1/chat/completions"
        await self.say(self.msgs(), NEW + "Sana opened the door.\n[[story: title=At the Door]]", path=path)
        prose = "Sana led Kai to the railing."
        arc = ["They watch the city", "Kai asks about the view", "Sana tells him a story",
               "The bar quiets down", "They head downstairs"]
        reply = (NEW + "**Chapter 1 — City Lights**\r\n*Arc: " + " | ".join(arc) + "*\r\n\r\n---\r\n\r\n"
                 + prose + "\n[[story: title=The Rooftop Detour; ended=They agreed to go out; "
                 "next=I order a drink | I ask about the view | I move closer]]")
        data = await self.say(self.msgs("Sana opened the door."), reply, path=path)
        self.assertEqual(self.text(data).strip(), prose)
        _, got = await self.story_map([story.fingerprint(prose)])
        self.assertEqual([s["title"] for s in got["scenes"]], ["At the Door", "The Rooftop Detour"])
        self.assertEqual(got["scenes"][0]["summary"], "They agreed to go out")
        self.assertEqual(got["next"], ["I order a drink", "I ask about the view", "I move closer"])
        self.assertEqual([(c["name"], c["arc"]) for c in got["chapters"]], [("City Lights", arc)])
        self.assertEqual(got["scenes"][-1]["mark"], story.fingerprint(prose))

    async def test_unclosed_tag_hidden_nonstream(self):
        data = await self.say(self.msgs(), "She waves.\n[[story: title=Arrival; next=I wa")
        self.assertNotIn("[[story", self.text(data))
        self.assertEqual(self.text(data).strip(), "She waves.")
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Arrival"])

    async def test_long_tag_hidden_nonstream(self):
        tag = "[[story: title=Arrival; ended=" + "e" * 200 + "; next=" + " | ".join(["n" * 80] * 3) + "; arc=" + " | ".join(["a" * 120] * 7) + "]]"
        data = await self.say(self.msgs(), "She waves.\n" + tag)
        self.assertEqual(self.text(data).strip(), "She waves.")
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual(len(got["chapters"][0]["arc"]), 7)

    async def test_swipe_rerecords(self):
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival; next=I wave]]")
        await self.say(self.msgs(), NEW + "She stands up.\n[[story: title=Dawn; next=I follow]]")  # same request, new reply
        _, got = await self.story_map([story.fingerprint("She stands up.")])
        self.assertEqual([(s["title"], s["mark"]) for s in got["scenes"]], [("Dawn", story.fingerprint("She stands up."))])
        self.assertEqual(got["next"], ["I follow"])
        self.assertEqual((await self.story_map([story.fingerprint("She waves.")]))[1]["scenes"], [])
        scenes = self.saved()["scenes"]
        self.assertEqual((len(scenes), scenes[0]["turns"]), (1, 1))

    async def test_stream_swipe_rerecords(self):
        await self.say(self.msgs(), None, pieces=[NEW + "She waves.\n[[story: title=Arrival]]"])
        await self.say(self.msgs(), None, pieces=[NEW + "She stands up.\n[[story: title=D", "awn]]"])
        _, got = await self.story_map([story.fingerprint("She stands up.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Dawn"])
        self.assertEqual(len(self.saved()["scenes"]), 1)

    async def test_tag_only_reply_adds_no_scene(self):
        data = await self.say(self.msgs(), "[[story: title=Arrival; next=I wave]]")
        self.assertEqual(self.text(data).strip(), "")
        self.assertFalse(Path(self.state_file).exists())  # no scene, nothing saved

    async def test_swallowed_text_adds_no_scene(self):
        with self.assertLogs("story", level="WARNING") as cm:
            raw = await self.say(self.msgs(), None, pieces=["[[story: title=Arrival; she wa", "ves to you"])
        self.assertNotIn(b"waves", raw)
        self.assertIn("characters", cm.output[0])
        self.assertFalse(Path(self.state_file).exists())

    async def test_missing_tag_falls_back_to_a_title(self):
        data = await self.say(self.msgs(), "[[state: place=Inn; time=night]]\nShe waves.")
        self.assertEqual(self.text(data).strip(), "She waves.")
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["Inn, night"])

    async def test_retry_adds_nothing(self):
        reply = NEW + "She waves.\n[[story: title=Arrival; next=I wave]]"
        await self.say(self.msgs(), reply)
        await self.say(self.msgs(), reply)
        scenes = self.saved()["scenes"]
        self.assertEqual((len(scenes), scenes[0]["turns"]), (1, 1))

    async def test_stream_retry_adds_nothing(self):
        pieces = [NEW + "She waves.\n[[story: title=Arr", "ival]]"]
        await self.say(self.msgs(), None, pieces=pieces)
        await self.say(self.msgs(), None, pieces=pieces)
        scenes = self.saved()["scenes"]
        self.assertEqual((len(scenes), scenes[0]["turns"]), (1, 1))

    async def test_name_prefixed_history_still_matches(self):
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival]]")
        await self.say(self.msgs("Mia: She waves."), "[scene: same; face: joy]\nShe sits.")
        scenes = self.saved()["scenes"]
        self.assertEqual((len(scenes), scenes[0]["turns"]), (1, 2))
        self.assertNotIn(story.FIRST, self.line())

    async def test_name_prefixed_branch_restores_state(self):
        v1, v2, v3, v4 = ("Mia: " + t for t in ("She greets you.", "The trees close in.", "She hides.", "The castle looms."))
        await self.say(self.msgs(), NEW + "[[state: place=Inn; time=night]]\n" + v1[5:])
        await self.say(self.msgs(v1), NEW + "[[state: place=Forest; outfit Ann=red cloak]]\n" + v2[5:])
        await self.say(self.msgs(v1, v2), "[scene: same; face: joy]\n[[state: outfit Ann=blue cloak]]\n" + v3[5:])
        await self.say(self.msgs(v1, v2, v3), NEW + "[[state: place=Castle]]\n" + v4[5:])
        branch = self.msgs(v1, v2)[:-1] + [{"role": "user", "content": "something else"}]  # ends on the Forest scene's opener
        await self.say(branch, "[scene: same; face: joy]\nShe turns.")
        self.assertIn("Ann=red cloak", self.line())  # the opener check reads past the name: the scene's first state, not its last
        self.assertNotIn("blue", self.line())
        self.assertNotIn("Castle", self.line())

    async def test_same_scene_turns_count(self):
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival]]")
        await self.say(self.msgs("She waves."), "[scene: same; face: joy]\nShe sits.")
        scenes = self.saved()["scenes"]
        self.assertEqual((len(scenes), scenes[0]["turns"]), (1, 2))


class TestBranch(StoryBase):
    async def test_branch_restores_state(self):
        v1, v2, v3 = "She greets you.", "The trees close in.", "The castle looms."
        await self.say(self.msgs(), NEW + "[[state: place=Inn; time=night]]\n" + v1)
        await self.say(self.msgs(v1), NEW + "[[state: place=Forest]]\n" + v2)
        await self.say(self.msgs(v1, v2), NEW + "[[state: place=Castle]]\n" + v3)
        self.assertIn("place=Forest", self.line())  # turn 3's own line still shows what turn 2 left
        branch = self.msgs(v1, v2)[:-1] + [{"role": "user", "content": "something else"}]
        await self.say(branch, "[scene: same; face: joy]\nShe turns.")
        self.assertIn("place=Forest", self.line())
        self.assertNotIn("Castle", self.line())


class TestRoute(StoryBase):
    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        Path(out, "tavern.png").write_bytes(b"png")
        Path(out, "anna.png").write_bytes(b"png")
        rooms = {proxy._chat_key(MSGS): {
            "rooms": {"tavern": {"file": "tavern.png", "text": ""}},
            "sprites": {"mira|red dress": {"recipe": "r", "file": "anna.png", "faces": {}}}}}
        Path(self.state_file).write_text(json.dumps(rooms), encoding="utf-8")
        return cfg

    async def test_route_auth_and_body(self):
        r = await self.client.post("/v1/scene/story", json={"marks": []})
        self.assertEqual(r.status, 401)
        r = await self.client.post("/v1/scene/story", headers={"Authorization": "Bearer wrong"}, json={"marks": []})
        self.assertEqual(r.status, 401)
        message = "marks must be a list of strings (each at most 2000 characters)"
        for body in ({"marks": "x"}, {"marks": [1]}, {"marks": ["x" * 2001]}, {}, [], None):
            r = await self.client.post("/v1/scene/story", headers=FWD, json=body)
            self.assertEqual(r.status, 400, body)
            self.assertEqual(await r.json(), {"error": {"message": message}})
        r = await self.client.post("/v1/scene/story", headers=FWD, data=b"not json")
        self.assertEqual(r.status, 400)
        r = await self.client.post("/v1/scene/story", headers=FWD, json={"marks": ["x" * 2000]})
        self.assertEqual(r.status, 200)

    async def test_route_long_mark(self):
        reply = " ".join("x" * 40 + f"{n:02d}" for n in range(24))  # 24 long words: the stored marker is about 1,000 characters
        mark = story.fingerprint(reply)
        self.assertGreater(len(mark), 1000)
        await self.say(self.msgs(), NEW + reply + "\n[[story: title=Long]]")
        status, got = await self.story_map([mark])
        self.assertEqual((status, [s["title"] for s in got["scenes"]]), (200, ["Long"]))

    async def test_route_unknown_marks_empty(self):
        empty = {"on": True, "current": None, "scenes": [], "chapters": [], "next": [], "beat": None,
                 "fresh": False, "place": "", "time": "", "chapter": None, "people": [], "places": []}
        self.assertEqual(await self.story_map(["nothing here"]), (200, empty))
        self.assertEqual(await self.story_map([]), (200, empty))
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival]]")
        self.assertEqual(await self.story_map(["x"] * 50 + [story.fingerprint("She waves.")]), (200, empty))  # only 50 used

    async def test_route_newest_chat_wins(self):
        for first, title in (("hello", "Old"), ("other chat", "New")):
            msgs = [{"role": "user", "content": first}]
            await self.say(msgs, NEW + "Same words.\n[[story: title=" + title + "]]")
        _, got = await self.story_map([story.fingerprint("Same words.")])
        self.assertEqual([s["title"] for s in got["scenes"]], ["New"])

    async def test_route_room_url(self):
        await self.say(self.msgs(), NEW + "[[state: place=Tavern]]\nShe waves.\n[[story: title=Arrival]]")
        _, got = await self.story_map([story.fingerprint("She waves.")])
        room = got["scenes"][0]["room"]
        self.assertTrue(room.startswith("https://host.example/img/"), room)
        r = await self.client.get(room.removeprefix("https://host.example"))
        self.assertEqual((r.status, await r.read()), (200, b"png"))

    async def test_route_room_token_reused(self):
        await self.say(self.msgs(), NEW + "[[state: place=Tavern]]\nShe waves.\n[[story: title=Arrival]]")
        mark = story.fingerprint("She waves.")
        rooms = [(await self.story_map([mark]))[1]["scenes"][0]["room"] for _ in range(3)]
        self.assertEqual(len(set(rooms)), 1)
        tokens = [t for t, (path, _, _) in self.client.app[proxy.IMAGES]._items.items() if path.name == "tavern.png"]
        self.assertEqual(len(tokens), 1)

    async def test_route_scene_without_room_has_none(self):
        await self.say(self.msgs(), NEW + "[[state: place=Cellar]]\nShe waves.\n[[story: title=Arrival]]")
        _, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertIsNone(got["scenes"][0]["room"])

    async def test_story_people_have_sprite_links(self):
        reply = (NEW + "[[state: outfit Mira=red dress; outfit Tom=coat; place=Tavern]]\n"
                 "She waves.\n[[story: title=Arrival]]")
        await self.say(self.msgs(), reply)
        _, got = await self.story_map([story.fingerprint("She waves.")])
        people = {p["name"]: p for p in got["people"]}
        self.assertTrue(people["Mira"]["sprite"].startswith("https://host.example/img/"), people["Mira"]["sprite"])
        self.assertIsNone(people["Tom"]["sprite"])

    async def test_route_fresh_and_strip_fields(self):
        reply = (NEW + "[[state: outfit Mira=red dress; outfit Tom=coat; place=Tavern; time=evening]]\n"
                 "She waves.\n[[story: title=Arrival; next=I wave | I sit]]")
        await self.say(self.msgs(), reply)
        status, got = await self.story_map([story.fingerprint("She waves.")])
        self.assertEqual(status, 200)
        self.assertIs(got["fresh"], True)
        self.assertEqual(got["place"], "Tavern")
        self.assertEqual(got["time"], "evening")
        self.assertIsNone(got["chapter"])
        self.assertEqual([(p["name"], p["outfit"]) for p in got["people"]],
                         [("Mira", "red dress"), ("Tom", "coat")])
        self.assertEqual(set(got["people"][0]), {"name", "outfit", "sprite"})
        self.assertEqual(got["places"][0]["name"], "Tavern")
        self.assertTrue(got["places"][0]["room"].startswith("https://host.example/img/"))


class TestOldStateFile(StoryBase):
    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        old = {"id": "s1", "parent": None, "req": "r", "t": 1e12, "title": "T", "summary": "", "place": "Tavern",
               "time": "night", "chapter": None, "next": [], "turns": 1, "beat": None, "mark": GOOD_MARK}
        stored = {"scenes": [old], "chapters": [], "done": {}, "seq": 1}
        Path(self.state_file).write_text(json.dumps({proxy._chat_key(MSGS): {"story": stored}}), encoding="utf-8")
        return cfg

    async def test_old_state_file_without_new_fields(self):
        status, got = await self.story_map([GOOD_MARK])
        self.assertEqual(status, 200)
        self.assertIs(got["fresh"], False)
        self.assertEqual(got["place"], "")
        self.assertEqual(got["time"], "")
        self.assertIsNone(got["chapter"])
        self.assertEqual(got["people"], [])


GOOD_MARK = story.fingerprint("She waves.")
OPEN_SCENE = {"id": "s1", "parent": None, "req": "r", "t": 1e12, "title": "T", "summary": "", "place": "", "time": "",
              "chapter": "c1", "next": [], "next_at": 0, "turns": 1, "beat": "x", "mark": GOOD_MARK,
              "state_start": {}, "state_end": {}}
CORRUPT = {  # what the state file may hold for one chat's story
    "empty_dict": {},
    "list": [],
    "string": "oops",
    "null": None,
    "scenes_not_a_list": {"scenes": {}, "chapters": [], "done": {}, "seq": 0},
    "scene_without_mark": {"scenes": [{"id": "s1", "t": 1e12}], "chapters": [], "done": {}, "seq": 1},
    "chapter_without_arc_and_string_beat": {"scenes": [OPEN_SCENE], "chapters": [{"id": "c1", "name": "N"}], "done": {}, "seq": 1},
    "string_seq": {"scenes": [], "chapters": [], "done": {}, "seq": "x"},
}


class CorruptStoryTests:
    """A chat whose story is corrupt: its turns still get their reply, and the map still answers for the other chats."""
    corrupt = None

    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        Path(self.state_file).write_text(json.dumps({proxy._chat_key(MSGS): {"story": self.corrupt}}), encoding="utf-8")
        return cfg

    async def test_nonstream_turn_survives(self):
        with self.assertLogs(level="WARNING"):
            data = await self.say(self.msgs("She waves."), NEW + "She sits.\n[[story: title=Next]]")
        self.assertEqual(self.text(data).strip(), "She sits.")

    async def test_stream_turn_survives(self):
        with self.assertLogs(level="WARNING"):
            raw = await self.say(self.msgs("She waves."), None, pieces=[NEW + "She sits.\n[[sto", "ry: title=Next]]"])
        self.assertIn(b"[DONE]", raw)
        self.assertIn(b"sits", raw)
        self.assertNotIn(b"[[", raw)

    async def test_map_still_answers_for_a_good_chat(self):
        with self.assertLogs(level="INFO"):
            await self.say([{"role": "user", "content": "hello"}], NEW + "She waves.\n[[story: title=Good]]")
            status, got = await self.story_map([GOOD_MARK])
        self.assertEqual(status, 200)
        self.assertEqual([s["title"] for s in got["scenes"]], ["Good"])


for _name, _value in CORRUPT.items():  # one test class per corrupt value
    globals()["TestCorrupt_" + _name] = type("TestCorrupt_" + _name, (CorruptStoryTests, StoryBase), {"corrupt": _value})


class TestLogging(StoryBase):
    async def test_story_text_logs_marks_and_scene_never_chat_words(self):
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.say(self.msgs(), NEW + "Secret words.\n[[story: title=Hidden title]]")
            await self.say(self.msgs("Secret words."), "[scene: same; face: joy]\nMore secrets.")
        text = "\n".join(cm.output)
        self.assertRegex(text, r"story: \d+ request marks, no match")
        self.assertRegex(text, r"story: \d+ request marks, scene s1")
        for word in ("Secret", "Hidden", "secrets"):
            self.assertNotIn(word, text)

    async def test_rewind_is_logged(self):
        v1, v2 = "She greets you.", "The trees close in."
        await self.say(self.msgs(), NEW + "[[state: place=Inn]]\n" + v1)
        await self.say(self.msgs(v1), NEW + "[[state: place=Forest]]\n" + v2)
        branch = self.msgs(v1)[:-1] + [{"role": "user", "content": "else"}]  # back to the Inn scene
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.say(branch, "[scene: same; face: joy]\nShe turns.")
        self.assertTrue(any("scene state back to s1 (was s2)" in line for line in cm.output), cm.output)

    async def test_map_logs_chat_prefix_and_scene(self):
        await self.say(self.msgs(), NEW + "She waves.\n[[story: title=Arrival]]")
        key = proxy._chat_key(MSGS)
        with self.assertLogs("proxy", level="INFO") as cm:
            await self.story_map([story.fingerprint("She waves.")])
            await self.story_map(["nothing here"])
        self.assertTrue(any(f"story map: chat {key[:8]}, scene s1" in line for line in cm.output), cm.output)
        self.assertTrue(any("story map: no match" in line for line in cm.output), cm.output)
        self.assertNotIn(key, "\n".join(cm.output))  # the prefix only


class TestStateHelpers(unittest.TestCase):
    def test_same_place(self):
        self.assertTrue(state.same_place("quiet lounge at night", "Quiet lounge"))
        self.assertTrue(state.same_place("  Tavern ", "tavern"))
        self.assertFalse(state.same_place("tavern", "forest"))
        self.assertFalse(state.same_place("", "forest"))

    def test_story_created_once_and_saved(self):
        path = Path(tempfile.mkdtemp()) / "s.json"
        states = state.ChatStates(path)
        data = states.story("k")
        self.assertEqual(data, story.empty())
        data["seq"] = 5
        self.assertIs(states.story("k"), data)
        states.save()
        self.assertEqual(state.ChatStates(path).story("k")["seq"], 5)

    def test_story_corrupt_values_are_reset_with_a_warning(self):
        for name, value in CORRUPT.items():
            if name in ("scene_without_mark", "chapter_without_arc_and_string_beat", "string_seq"):
                continue  # shaped right: the proxy's own guards deal with those
            states = state.ChatStates("")
            states.data["k"] = {"story": value, "place": "hall"}
            with self.assertLogs("state", level="WARNING"):
                self.assertEqual(states.story("k"), story.empty(), name)
            self.assertEqual(states.get("k")["place"], "hall")

    def test_story_good_value_is_kept_and_an_old_done_list_dropped(self):
        states = state.ChatStates("")
        good = {"scenes": [OPEN_SCENE], "chapters": [], "done": {"r": "s1"}, "seq": 1}
        states.data["k"] = {"story": good}
        with self.assertNoLogs("state", level="WARNING"):
            self.assertIs(states.story("k"), good)
        states.data["k"] = {"story": {**good, "done": ["r"]}}
        with self.assertNoLogs("state", level="WARNING"):
            data = states.story("k")
        self.assertEqual((data["scenes"], data["done"]), ([OPEN_SCENE], {}))

    def test_set_scene_state_is_exact(self):
        states = state.ChatStates("")
        states.update("k", {"outfits": {"A": "red", "B": "blue"}, "place": "hall", "time": "day"})
        states.set_room("k", "hall", "r.png", "t")
        states.story("k")["seq"] = 3
        snap = {"outfits": {"A": "green"}, "place": "Forest"}
        states.set_scene_state("k", snap)
        snap["outfits"]["A"] = "changed"
        got = states.get("k")
        self.assertEqual((got["outfits"], got["place"], "time" in got), ({"A": "green"}, "Forest", False))
        self.assertEqual(got["rooms"], {"hall": {"file": "r.png", "text": "t"}})
        self.assertEqual(got["story"]["seq"], 3)

    def test_view_options_defaults_bad_values_and_mode_keeps_them(self):
        states = state.ChatStates("")
        self.assertEqual(states.view_options(), {"choices": "every", "hint": True, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True})
        states.set_view_mode("vn")
        states.set_view_options(choices="off", hint=False)
        self.assertEqual(states.view_options(), {"choices": "off", "hint": False, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True})
        states.set_view_mode("chat")
        self.assertEqual(states.view_mode(), "chat")
        self.assertEqual(states.view_options(), {"choices": "off", "hint": False, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True})
        states.set_view_options(choices="scenes")
        self.assertEqual(states.view_options(), {"choices": "scenes", "hint": False, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True})
        for bad_choices, bad_hint in (("x", True), (None, "yes"), (3, 1), ("every", 0)):
            states.data[state.VIEW_KEY] = {"mode": "vn", "choices": bad_choices, "hint": bad_hint}
            self.assertEqual(states.view_options(), {"choices": "every", "hint": True, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True}, (bad_choices, bad_hint))
        states.data[state.VIEW_KEY] = "bad"
        self.assertEqual(states.view_options(), {"choices": "every", "hint": True, "roam_painting": True, "posed_pictures": True, "paint_ahead": True, "same_look": True})

    def test_instruction_ignores_keys_that_are_no_state(self):
        self.assertEqual(state.instruction({"story": story.empty(), "rooms": {}}), state.INSTRUCTION)
        self.assertIn("place=hall", state.instruction({"place": "hall"}))


class TestFilterLine(unittest.TestCase):
    def test_story_stripper_in_the_chain(self):
        strip, tags, states, stories = proxy.ThinkStripper(), face.TagStripper(), state.StateStripper(), story.StoryStripper()
        out = ""
        for piece in ("Hi. [[sto", "ry: title=A", "rrival]] bye"):
            line = b"data: " + json.dumps({"choices": [{"delta": {"content": piece}}]}).encode()
            sendable, clean = proxy._filter_line(line, strip, tags, states, stories)
            out += json.loads(sendable[5:])["choices"][0]["delta"]["content"]
            self.assertNotIn("[[", clean)
        self.assertEqual(out, "Hi.  bye")
        self.assertEqual(stories.items, {"title": "Arrival"})


if __name__ == "__main__":
    unittest.main()
