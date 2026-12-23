import asyncio
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import heartmorrow_turns as heartmorrow
import proxy
import roam
import state
import story
from test_proxy import FWD, MSGS, SCENE
from test_proxy_story import NEW, StoryBase


class TestRoamState(unittest.TestCase):
    def test_old_state_reads_default(self):
        path = Path(tempfile.mkdtemp()) / "chat_state.json"
        path.write_text(json.dumps({"k": {}}), encoding="utf-8")
        states = state.ChatStates(path)
        self.assertEqual(states.roam("k"), {"areas": {}, "here": None, "followers": []})
        states = state.ChatStates("")
        self.assertEqual(states.roam("k"), {"areas": {}, "here": None, "followers": []})
        default = {"areas": {}, "here": None, "followers": []}
        for bad in ({"areas": [], "here": None, "followers": []},
                    {"areas": {}, "here": 5, "followers": []},
                    {"areas": {}, "here": None, "followers": {}},
                    "nope"):
            states.data["k"] = {"roam": bad}
            with self.assertLogs("state", level="WARNING"):
                self.assertEqual(states.roam("k"), default)


class RoamBase(StoryBase):
    def extra_cfg(self, out):
        self.out = out
        cfg = super().extra_cfg(out)
        Path(out, "room.png").write_bytes(b"png")
        return cfg

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.ollama_calls = []
        def fake_ask(cfg, prompt):
            self.ollama_calls.append(prompt)
            return "not json"
        p = mock.patch.object(proxy, "_ollama_ask", new=fake_ask)
        p.start()
        self.addCleanup(p.stop)
        self.chat_key = proxy._chat_key(MSGS)

    async def make_story(self):
        reply = NEW + "[[state: place=Tavern]]\nShe waves.\n[[story: title=Arrival]]"
        await self.say(self.msgs(), reply)
        self.mark = story.fingerprint("She waves.")

    async def roam_route(self, here=None, marks=None, headers=FWD):
        body = {"marks": [self.mark] if marks is None else marks, "here": here}
        r = await self.client.post("/v1/scene/roam", headers=headers, json=body)
        return r.status, await r.json()

    def state_json(self):
        try:
            return json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def roam_state(self):
        entry = self.state_json().get(self.chat_key)
        return entry.get("roam") if isinstance(entry, dict) else None

    def places(self):
        areas = (self.roam_state() or {}).get("areas") or {}
        return [p for a in areas.values() if isinstance(a, dict) for p in (a.get("places") or {}).values()]

    async def wait_for(self, pred, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if pred():
                return True
            await asyncio.sleep(0.01)
        return False

    def fake_render(self, handler=None):
        state = {"ideas": [], "active": 0, "max_active": 0}
        async def fake(cfg, comfy, idea, mhash, store, alias, character="", wide=False, room="", skip_talk=False,
                       gate=proxy._open, label="scene", **_):
            index = len(state["ideas"])
            state["ideas"].append(idea)
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
            try:
                result = await handler(idea, index) if handler else None
                if result is not None:
                    return result
                name = f"room{index}.png"
                Path(self.out, name).write_bytes(b"png")
                return proxy.Made(f"/img/room{index}", f"r{index}", "", name, "event", "room " + idea)
            finally:
                state["active"] -= 1
        return state, mock.patch.object(proxy, "_render", new=fake)

    async def wait_done_painting(self, count=6, timeout=2.0):
        return await self.wait_for(
            lambda: len(self.places()) >= count and all(p.get("picture") in ("ready", "failed") for p in self.places()),
            timeout)


class TestRoamRoute(RoamBase):
    async def test_roam_route_needs_auth(self):
        r = await self.client.post("/v1/scene/roam", json={"marks": [], "here": None})
        self.assertEqual(r.status, 401)
        r = await self.client.post("/v1/scene/roam", headers={"Authorization": "Bearer wrong"},
                                   json={"marks": [], "here": None})
        self.assertEqual(r.status, 401)

    async def test_roam_route_bad_body(self):
        message = "marks must be a list of strings (each at most 2000 characters)"
        for body in ({"marks": "x"}, {"marks": [1]}, {"marks": ["x" * 2001]}, {}, [], None):
            r = await self.client.post("/v1/scene/roam", headers=FWD, json=body)
            self.assertEqual(r.status, 400, body)
            self.assertEqual(await r.json(), {"error": {"message": message}})
        r = await self.client.post("/v1/scene/roam", headers=FWD, data=b"not json")
        self.assertEqual(r.status, 400)
        for bad in (5, [], {}):
            r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": [], "here": bad})
            self.assertEqual(r.status, 400, bad)
            self.assertEqual(await r.json(), {"error": {"message": "here must be a place id or null"}})

    async def test_roam_route_shape(self):
        await self.make_story()
        state, patch = self.fake_render()
        with patch:
            deadline = time.monotonic() + 2.0
            data = None
            while time.monotonic() < deadline:
                status, data = await self.roam_route()
                self.assertEqual(status, 200)
                if data.get("areas"):
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(data["areas"])
            self.assertEqual(set(data), {"areas", "here", "people", "ready"})
            self.assertEqual(data["people"], [])
            self.assertIsInstance(data["ready"], bool)
            places = [p for a in data["areas"].values() for p in a["places"].values()]
            self.assertEqual(len(places), 6)
            self.assertIn(data["here"], [p["id"] for p in places])
            for p in places:
                self.assertIn("url", p)
                self.assertTrue(p["url"] is None or p["url"].startswith("https://host.example/img/"), p.get("url"))

    async def test_layout_written_once(self):
        await self.make_story()
        _, patch = self.fake_render()
        with patch:
            _, data = await self.roam_route()
            self.assertEqual(data["areas"], {})
            self.assertTrue(await self.wait_for(lambda: bool(self.places())))
            status, data = await self.roam_route()
            self.assertEqual(status, 200)
            await asyncio.sleep(0.05)
            self.assertEqual(len(self.ollama_calls), 1)

    async def test_moving_reorders_painter(self):
        await self.make_story()
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(idea, index):
            if index == 0:
                started.set()
                await release.wait()
            return None

        state, patch = self.fake_render(handler)
        with patch:
            _, data = await self.roam_route()
            self.assertTrue(await self.wait_for(lambda: bool(self.places())))
            self.assertTrue(await self.wait_for(started.is_set))
            status, data = await self.roam_route(here="a1.bedroom")
            self.assertEqual(status, 200)
            self.assertEqual(data["here"], "a1.bedroom")
            release.set()
            self.assertTrue(await self.wait_for(lambda: len(state["ideas"]) >= 6))
        self.assertIn("An empty Bedroom", state["ideas"][1])

    async def test_painting_off_paints_nothing(self):
        await self.make_story()
        r = await self.client.post("/v1/scene/view", headers=FWD,
                                   json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        self.assertIs((await r.json())["roam_painting"], False)
        state, patch = self.fake_render()
        with patch:
            status, data = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: len(self.places()) == 6))
            await asyncio.sleep(0.05)
            self.assertEqual(state["ideas"], [])

    async def test_painter_one_at_a_time(self):
        await self.make_story()
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(idea, index):
            if index == 0:
                started.set()
                await release.wait()
            else:
                await asyncio.sleep(0.01)
            return None

        state, patch = self.fake_render(handler)
        with patch:
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(started.is_set))
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            release.set()
            self.assertTrue(await self.wait_done_painting())
        self.assertEqual(state["max_active"], 1)
        self.assertEqual(len(state["ideas"]), 6)

    async def test_failed_room_marked_failed(self):
        await self.make_story()
        async def handler(idea, index):
            return proxy.Made(None, "r", "boom")
        state, patch = self.fake_render(handler)
        with patch:
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(
                lambda: bool(self.places()) and all(p.get("picture") == "failed" for p in self.places())))
        self.assertTrue(state["ideas"])


class TestRoamReuse(RoamBase):
    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        Path(self.state_file).write_text(json.dumps({
            proxy._chat_key(MSGS): {"rooms": {"hall": {"file": "room.png", "text": "saved"}}}
        }), encoding="utf-8")
        return cfg

    async def test_existing_room_reused(self):
        await self.make_story()
        state, patch = self.fake_render()
        with patch:
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_done_painting(timeout=2.0))
            places = {p["name"]: p for p in self.places()}
            self.assertEqual(places["Hall"]["picture"], "ready")
            self.assertEqual(len(self.places()), 6)
        self.assertNotIn("An empty Hall", state["ideas"])
        self.assertEqual(len(state["ideas"]), 5)


MARK = story.fingerprint("She waves.")


def _scene(sid, parent, outfits, time_text, mark):
    return {"id": sid, "parent": parent, "req": sid, "t": 1e12, "title": sid, "summary": "", "place": "Tavern",
            "time": time_text, "chapter": None, "next": [], "next_at": 0, "turns": 1, "beat": None, "mark": mark,
            "state_start": {}, "state_end": {"outfits": outfits, "place": "Tavern", "time": time_text}}


class PeopleBase(RoamBase):
    """A chat that has met Anna and Bea, then Cara; Anna and Cara are in the current scene."""
    roam_extra: dict = {}

    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        Path(out, "anna.png").write_bytes(b"png")
        stored = {"scenes": [_scene("s1", None, {"Anna": "red dress", "Bea": "blue coat"}, "day", "other"),
                             _scene("s2", "s1", {"ANNA": "white robe", "Cara": "green"}, "day", MARK)],
                  "chapters": [], "done": {}, "seq": 2}
        sprites = {"anna|white robe": {"recipe": "r", "file": "anna.png", "faces": {}},
                   "cara|green": {"recipe": "r", "file": "gone.png", "faces": {}}}
        Path(self.state_file).write_text(json.dumps({proxy._chat_key(MSGS): {
            "story": stored, "sprites": sprites,
            "roam": {"areas": {}, "here": None, "followers": [], **self.roam_extra}}}), encoding="utf-8")
        return cfg

    async def post(self, **extra):
        r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": [MARK], "here": None, **extra})
        return r.status, await r.json()

    async def until_areas(self, **extra):
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            status, data = await self.post(**extra)
            if data.get("areas"):
                return status, data
            await asyncio.sleep(0.01)
        self.fail("no layout")

    @staticmethod
    def by_name(data):
        return {p["name"]: p for p in data["people"]}


class TestRoamPeople(PeopleBase):
    async def test_route_lists_people_with_places(self):
        _, patch = self.fake_render()
        with patch:
            _, data = await self.until_areas()
        self.assertEqual([p["name"] for p in data["people"]], ["Anna", "Bea", "Cara"])
        ids = {pid for a in data["areas"].values() for pid in a["places"]}
        for p in data["people"]:
            self.assertEqual(set(p), {"name", "place", "sprite", "bang", "follows"})
            self.assertIn(p["place"], ids)
            self.assertIsNone(p["bang"])
            self.assertIs(p["follows"], False)

    async def test_scene_people_and_followers_with_you(self):
        _, patch = self.fake_render()
        with patch:
            _, data = await self.until_areas(followers=["bea"])
        people = self.by_name(data)
        here = data["here"]
        self.assertEqual(people["Anna"]["place"], here)
        self.assertEqual(people["Cara"]["place"], here)
        self.assertEqual(people["Bea"]["place"], here)
        self.assertEqual([n for n, p in people.items() if p["follows"]], ["Bea"])
        self.assertEqual(self.roam_state()["followers"], ["Bea"])

    async def test_followers_validated(self):
        message = "followers must be a list of at most 3 names (each at most 80 characters)"
        _, patch = self.fake_render()
        with patch:
            for bad in ("bea", [1], ["x" * 81], {}, 5):
                status, data = await self.post(followers=bad)
                self.assertEqual(status, 400, bad)
                self.assertEqual(data, {"error": {"message": message}})
            await self.until_areas(followers=["bea", "ZED", "cara", "anna"])
            self.assertEqual(self.roam_state()["followers"], ["Bea", "Cara"])
            await self.until_areas(followers=["anna", "bea", "cara", "zed"])
            self.assertEqual(self.roam_state()["followers"], ["Anna", "Bea", "Cara"])
            await self.until_areas()  # absent: unchanged
            self.assertEqual(self.roam_state()["followers"], ["Anna", "Bea", "Cara"])
            await self.until_areas(followers=[])
            self.assertEqual(self.roam_state()["followers"], [])

    async def test_sprite_url_when_cutout_saved(self):
        state_, patch = self.fake_render()
        with patch:
            _, data = await self.until_areas()
        people = self.by_name(data)
        self.assertTrue(people["Anna"]["sprite"].startswith("https://host.example/img/"), people["Anna"]["sprite"])
        self.assertIsNone(people["Bea"]["sprite"])  # no cut-out for her outfit
        self.assertIsNone(people["Cara"]["sprite"])  # saved, but the file is gone
        self.assertFalse(any("Anna" in i for i in state_["ideas"]))  # no render for a sprite

    async def test_bang_lines_written_in_background_once(self):
        _, patch = self.fake_render()
        asked = lambda: [c for c in self.ollama_calls if "Person:" in c]
        with patch:
            await self.until_areas()
            self.assertTrue(await self.wait_done_painting())
            self.assertTrue(await self.wait_for(lambda: len((self.roam_state() or {}).get("bangs", {})) == 3))
            self.assertEqual(len(asked()), 3)
            self.assertEqual(set((self.roam_state()["bangs"]).values()), {""})  # a failed ask is cached too
            await self.post()
            await asyncio.sleep(0.1)
        self.assertEqual(len(asked()), 3)

    async def test_bang_only_on_entering(self):
        def ask(cfg, prompt):
            self.ollama_calls.append(prompt)
            return '{"line": "Hi there"}' if "Person:" in prompt else "not json"
        rng = mock.Mock(random=lambda: 0.0, choice=lambda names: names[0])
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=ask), mock.patch.object(proxy, "_roam_rng", rng):
            _, data = await self.until_areas()
            bea = self.by_name(data)["Bea"]["place"]
            self.assertTrue(await self.wait_for(lambda: f"bea|{bea}" in (self.roam_state() or {}).get("bangs", {})))
            if data["here"] == bea:  # make the next move a real one
                other = next(pid for pid in data["areas"]["a1"]["places"] if pid != bea)
                _, data = await self.post(here=other)
            _, data = await self.post(here=bea)
            self.assertEqual(data["here"], bea)
            self.assertEqual({p["name"]: p["bang"] for p in data["people"]},
                             {"Anna": None, "Bea": "Hi there", "Cara": None})
            _, data = await self.post(here=bea)
            self.assertEqual([p["bang"] for p in data["people"]], [None, None, None])


class TestPeopleBranch(PeopleBase):
    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        path = Path(self.state_file)
        data = json.loads(path.read_text(encoding="utf-8"))
        stored = data[proxy._chat_key(MSGS)]["story"]
        # Bea changes clothes in s3, so the bridge can tell she is in that scene (merged outfits never drop a name)
        stored["scenes"].append(_scene("s3", "s1", {"Bea": "rain coat", "Dan": "grey"}, "night", "other3"))
        path.write_text(json.dumps(data), encoding="utf-8")
        return cfg

    async def test_people_follow_the_page_branch(self):
        _, patch = self.fake_render()
        with patch:
            _, data = await self.until_areas()  # MARK is the older branch (s2); s3 is last in the list
            self.assertEqual([p["name"] for p in data["people"]], ["Anna", "Bea", "Cara"])
            people = self.by_name(data)
            self.assertEqual(people["Anna"]["place"], data["here"])
            self.assertEqual(people["Cara"]["place"], data["here"])
            r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": ["other3"], "here": None})
            data = await r.json()
            self.assertEqual([p["name"] for p in data["people"]], ["Anna", "Bea", "Dan"])
            people = self.by_name(data)
            self.assertEqual(people["Bea"]["place"], data["here"])
            self.assertEqual(people["Dan"]["place"], data["here"])

    def line_ask(self, cfg, prompt):
        self.ollama_calls.append(prompt)
        return '{"line": "Hi"}' if "Person:" in prompt else "not json"

    def bang_keys(self, data):
        return {f"{p['name'].casefold()}|{p['place']}" for p in data["people"]}

    def cached(self):
        return set((self.roam_state() or {}).get("bangs", {}))

    async def test_bang_lines_cached_for_the_page_branch(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.line_ask):
            _, data = await self.until_areas()  # the page is on the day branch (s2); s3 (night) is newest overall
            people = self.by_name(data)
            self.assertNotEqual(people["Bea"]["place"], data["here"])  # she is not with you, so her place is the day one
            keys = self.bang_keys(data)
            self.assertEqual(len(keys), 3)
            self.assertTrue(await self.wait_for(lambda: keys <= self.cached()), self.cached())

    async def test_bang_lines_follow_a_branch_switch(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.line_ask):
            _, first = await self.until_areas()
            first_keys = self.bang_keys(first)
            self.assertTrue(await self.wait_for(lambda: first_keys <= self.cached()))
            self.assertTrue(await self.wait_done_painting())
            r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": ["other3"], "here": None})
            second_keys = self.bang_keys(await r.json())
            self.assertFalse(second_keys <= first_keys)
            self.assertTrue(await self.wait_for(lambda: second_keys <= self.cached()), self.cached())
            self.assertTrue(first_keys <= self.cached())

    async def test_bang_shows_on_entering_on_a_branch(self):
        rng = mock.Mock(random=lambda: 0.0, choice=lambda names: names[0])
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.line_ask), mock.patch.object(proxy, "_roam_rng", rng):
            _, data = await self.until_areas()
            bea = self.by_name(data)["Bea"]["place"]
            self.assertTrue(await self.wait_for(lambda: f"bea|{bea}" in self.cached()), self.cached())
            if data["here"] == bea:
                other = next(pid for pid in data["areas"]["a1"]["places"] if pid != bea)
                _, data = await self.post(here=other)
            _, data = await self.post(here=bea)
            self.assertEqual({p["name"]: p["bang"] for p in data["people"]},
                             {"Anna": None, "Bea": "Hi", "Cara": None})


class TestOldStateWithoutBangs(PeopleBase):
    async def test_old_state_without_bangs(self):
        self.assertNotIn("bangs", self.roam_state())
        _, patch = self.fake_render()
        with patch:
            status, data = await self.until_areas()
            self.assertEqual(status, 200)
            self.assertEqual(len(data["people"]), 3)
            self.assertTrue(await self.wait_for(lambda: isinstance((self.roam_state() or {}).get("bangs"), dict)))


class TestBadBangsType(PeopleBase):
    roam_extra = {"bangs": []}

    async def test_bad_bangs_type_is_replaced(self):
        _, patch = self.fake_render()
        with patch:
            await self.until_areas()
            self.assertTrue(await self.wait_for(lambda: isinstance((self.roam_state() or {}).get("bangs"), dict)))


PRE_MARK = story.fingerprint("Preloaded scene.")


def _pre_roam(picture="none", here="a1.hall"):
    area = roam.default_house("a1")
    for p in area["places"].values():
        p["picture"] = picture
    return {"areas": {"a1": area}, "here": here, "followers": []}


class PreloadBase(RoamBase):
    def chat_entry(self):
        return {"story": {"scenes": [_scene("s1", None, {}, "day", PRE_MARK)],
                          "chapters": [], "done": {}, "seq": 1}}

    def state_data(self):
        return {proxy._chat_key(MSGS): self.chat_entry()}

    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        Path(self.state_file).write_text(json.dumps(self.state_data()), encoding="utf-8")
        return cfg

    async def pre_route(self, **extra):
        r = await self.client.post("/v1/scene/roam", headers=FWD,
                                   json={"marks": [PRE_MARK], "here": None, **extra})
        return r.status, await r.json()


class TestRoamSync(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        entry["roam"] = _pre_roam("failed")
        entry["rooms"] = {"hall": {"file": "room.png", "text": "x"}}
        return entry

    async def test_failed_place_with_room_becomes_ready(self):
        _, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route()
        self.assertEqual(status, 200)
        places = {p["name"]: p for p in data["areas"]["a1"]["places"].values()}
        self.assertEqual(places["Hall"]["picture"], "ready")
        self.assertTrue(places["Hall"]["url"])


class TestRoamMissingFile(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        entry["roam"] = _pre_roam("ready")
        entry["rooms"] = {"hall": {"file": "room.png", "text": "x"}}
        return entry

    async def test_ready_place_missing_file_becomes_none_and_repainted(self):
        Path(self.out, "room.png").unlink()
        state, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route()
            self.assertEqual(status, 200)
            places = {p["name"]: p for p in data["areas"]["a1"]["places"].values()}
            self.assertEqual(places["Hall"]["picture"], "none")
            self.assertTrue(await self.wait_for(lambda: any(
                p.get("name") == "Hall" and p.get("picture") == "ready" for p in self.places())))
        self.assertTrue(state["ideas"])


class TestRoamQueuedRecheck(RoamBase):
    async def test_queued_place_painted_by_chat_not_repainted(self):
        await self.make_story()
        layout = json.dumps({"name": "Cave", "entrance": "a", "places": [
            {"id": "a", "name": "Kitchen", "links": {"north": "b"}},
            {"id": "b", "name": "Hall", "links": {"north": "c"}},
            {"id": "c", "name": "Garden"}]})
        r = await self.client.post("/v1/scene/view", headers=FWD,
                                   json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        with mock.patch.object(proxy, "_ollama_ask", new=lambda cfg, p: layout):
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: bool(self.places())))
        await asyncio.sleep(0.1)
        r = await self.client.post("/v1/scene/view", headers=FWD,
                                   json={"mode": "vn", "roam_painting": True})
        self.assertEqual(r.status, 200)
        calls = []
        real_paint = proxy._paint_room

        async def paint(cfg, comfy, store, states, key, place, when, who):
            calls.append(place)
            return await real_paint(cfg, comfy, store, states, key, place, when, who)

        started, release = asyncio.Event(), asyncio.Event()

        async def handler(idea, index):
            if index == 0:
                started.set()
                await release.wait()
            return None

        state, patch = self.fake_render(handler)
        reply = NEW + "[[state: place=Kitchen]]\n" + SCENE + "\n[[story: title=Next]]"
        with patch, mock.patch.object(proxy, "_paint_room", new=paint):
            chat = asyncio.create_task(self.say(self.msgs(), reply))
            self.assertTrue(await self.wait_for(started.is_set))
            status, data = await self.roam_route(marks=[story.fingerprint(SCENE)])
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: any(
                p.get("name") == "Kitchen" and p.get("picture") == "queued" for p in self.places())))
            release.set()
            await chat
            self.assertTrue(await self.wait_for(lambda: any(
                p.get("name") == "Kitchen" and p.get("picture") == "ready" for p in self.places())))
        self.assertEqual(calls.count("Kitchen"), 1)


class TestRoamRetry(RoamBase):
    async def test_failed_room_retry_window(self):
        await self.make_story()
        clock = [1000.0]

        async def handler(idea, index):
            return proxy.Made(None, "r", "boom")

        state, patch = self.fake_render(handler)
        with patch, mock.patch.object(proxy, "_now", new=lambda: clock[0]):
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(
                lambda: bool(self.places()) and all(p.get("picture") == "failed" for p in self.places())))
            await asyncio.sleep(0.05)
            r = await self.client.post("/v1/scene/view", headers=FWD,
                                       json={"mode": "chat", "roam_painting": False})
            self.assertEqual(r.status, 200)
            clock[0] = 1100.0
            await self.roam_route()
            await asyncio.sleep(0.1)
            self.assertTrue(all(p.get("picture") == "failed" for p in self.places()))
            clock[0] = 1600.0
            await self.roam_route()
            self.assertTrue(await self.wait_for(
                lambda: bool(self.places()) and all(p.get("picture") == "none" for p in self.places())))


class TestExitAreaUsesPageScene(PeopleBase):
    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        path = Path(self.state_file)
        data = json.loads(path.read_text(encoding="utf-8"))
        data[proxy._chat_key(MSGS)]["story"]["scenes"].append(
            _scene("s3", "s1", {"Bea": "rain coat", "Dan": "grey"}, "night", "other3"))
        path.write_text(json.dumps(data), encoding="utf-8")
        return cfg

    async def test_new_area_prompt_follows_the_page_branch(self):
        _, patch = self.fake_render()
        with patch:
            await self.until_areas()
            await self.client.post("/v1/scene/roam", headers=FWD,
                                   json={"marks": [MARK], "here": None, "go": {"area": "a1", "exit": 0}})
            self.assertTrue(await self.wait_for(lambda: any("Write this area" in c for c in self.ollama_calls)))
        prompt = next(c for c in self.ollama_calls if "Write this area" in c)
        self.assertIn("Cara", prompt)  # the page is on the s2 branch; Dan belongs to s3
        self.assertNotIn("Dan", prompt)


class TestRoamLayoutDown(RoamBase):
    async def test_layout_retried_when_model_down(self):
        await self.make_story()
        attempted = asyncio.Event()

        def down(cfg, prompt):
            attempted.set()
            raise RuntimeError("down")

        with mock.patch.object(proxy, "_ollama_ask", new=down):
            with self.assertLogs("proxy", level="WARNING") as logs:
                status, _ = await self.roam_route()
                self.assertEqual(status, 200)
                self.assertTrue(await self.wait_for(attempted.is_set))
                await asyncio.sleep(0.05)
            self.assertTrue(any("roam layout: local model unavailable, retry later" in line
                                for line in logs.output), logs.output)
        self.assertEqual((self.roam_state() or {}).get("areas", {}), {})
        layout = json.dumps({"name": "Cave", "entrance": "a", "places": [
            {"id": "a", "name": "A", "links": {"north": "b"}},
            {"id": "b", "name": "B", "links": {"north": "c"}},
            {"id": "c", "name": "C"}]})
        with mock.patch.object(proxy, "_ollama_ask", new=lambda cfg, p: layout):
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: bool(self.places())))
        self.assertEqual(self.roam_state()["areas"]["a1"]["name"], "Cave")

    async def test_failed_retry_keeps_first_layout_and_is_not_retried_later(self):
        await self.make_story()
        calls = []
        layout = json.dumps({"name": "Cave", "entrance": "a", "places": [
            {"id": "a", "name": "A", "links": {"north": "b"}},
            {"id": "b", "name": "B", "links": {"north": "c"}},
            {"id": "c", "name": "C"}]})

        def ask(cfg, prompt):
            calls.append(prompt)
            if len(calls) > 1:
                raise RuntimeError("down")
            return layout

        with mock.patch.object(proxy, "_ollama_ask", new=ask):
            status, _ = await self.roam_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: bool(self.places())))
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.roam_state()["areas"]["a1"]["name"], "Cave")


class TestRoamAddAreaCap(RoamBase):
    async def test_add_area_cap_warns(self):
        await self.make_story()
        with mock.patch.object(roam, "add_area", return_value=False):
            with self.assertLogs("proxy", level="WARNING") as logs:
                status, _ = await self.roam_route()
                self.assertEqual(status, 200)
                await asyncio.sleep(0.1)
            self.assertTrue(any("roam: chat place cap reached, area not added" in line
                                for line in logs.output), logs.output)
        self.assertEqual((self.roam_state() or {}).get("areas", {}), {})


class TestRoamStoryMatchLog(PreloadBase):
    def state_data(self):
        entry = {"story": {"scenes": [_scene("s1", None, {}, "day", PRE_MARK)],
                           "chapters": [], "done": {}, "seq": 1}}
        return {proxy._chat_key(MSGS): entry, "otherchat": json.loads(json.dumps(entry))}

    async def test_story_match_error_logged(self):
        calls = {"n": 0}

        def flaky(scene):
            calls["n"] += 1
            return 0.0 if calls["n"] <= 3 else None

        with mock.patch.object(proxy, "_scene_time", new=flaky):
            with self.assertLogs("proxy", level="WARNING") as logs:
                status, _ = await self.pre_route()
                self.assertEqual(status, 200)
                self.assertTrue(await self.wait_for(lambda: any(
                    "roam story match failed: TypeError" in line for line in logs.output)))
        await asyncio.sleep(0.05)


class TestRoamBackgroundOff(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        entry["roam"] = _pre_roam("none")
        return entry

    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        cfg["background_jobs"] = False
        return cfg

    async def test_background_jobs_off_leaves_nothing_queued(self):
        with self.assertLogs("proxy", level="INFO") as logs:
            status, _ = await self.pre_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: any(
                "roam painting stopped: background jobs are off" in line for line in logs.output)))
            await asyncio.sleep(0.05)
        self.assertEqual({p.get("picture") for p in self.places()}, {"none"})


class TestRoamPeopleOrder(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        entry["story"] = {"scenes": [_scene("s1", None, {"Anna": "red"}, "day", PRE_MARK)],
                          "chapters": [], "done": {}, "seq": 1}
        entry["roam"] = _pre_roam("none")
        return entry

    async def test_painter_order_gets_people(self):
        seen = []

        def spy(areas, here, people_at, first=None):
            seen.append(set(people_at))
            return []

        with mock.patch.object(roam, "painter_order", new=spy):
            status, _ = await self.pre_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_for(lambda: bool(seen)))
        self.assertEqual(seen[0], {"a1.hall"})

    async def test_people_error_logged_and_painter_continues(self):
        real = roam.who_is_where
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 2:
                raise RuntimeError("boom")
            return real(*args, **kwargs)

        with mock.patch.object(roam, "who_is_where", new=flaky), \
                mock.patch.object(roam, "painter_order", new=lambda *a, **k: []):
            with self.assertLogs("proxy", level="WARNING") as logs:
                status, _ = await self.pre_route()
                self.assertEqual(status, 200)
                self.assertTrue(await self.wait_for(lambda: any(
                    "roam people failed: RuntimeError" in line for line in logs.output)))
        await asyncio.sleep(0.05)


def _branch_scene(sid, parent, before, after, time_text, mark):
    scene = _scene(sid, parent, after, time_text, mark)
    scene["state_start"] = {"outfits": before, "place": "Tavern", "time": time_text}
    scene["state_end"] = {"outfits": after, "place": "Tavern", "time": time_text}
    return scene


class TestRoamWithYou(PreloadBase):
    def chat_entry(self):
        scenes = [
            _branch_scene("s1", None, {}, {"Mira": "red"}, "night", "m1"),
            _branch_scene("s2", "s1", {"Mira": "red"},
                          {"Mira": "red", "Ken": "blue", "Aya": "yellow"}, "night", "m2"),
            _branch_scene("s3", "s2", {"Mira": "red", "Ken": "blue", "Aya": "yellow"},
                          {"Mira": "green", "Ken": "blue", "Aya": "yellow"}, "night", PRE_MARK),
        ]
        return {"story": {"scenes": scenes, "chapters": [], "done": {}, "seq": 3, "card": "Mira"},
                "roam": _pre_roam("none", here="a1.hall")}

    async def test_with_you_is_card_and_last_scene_changes(self):
        _, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route()
        self.assertEqual(status, 200)
        people = {p["name"]: p for p in data["people"]}
        self.assertEqual(people["Mira"]["place"], "a1.hall")
        self.assertEqual(people["Ken"]["place"], "a1.bedroom")
        self.assertEqual(people["Aya"]["place"], "a1.bedroom")


class TestRoamWithYouOpeningReply(PreloadBase):
    """A scene's state_start already holds its opening reply's tags: compare with the parent scene instead."""
    def chat_entry(self):
        scenes = [
            _branch_scene("s1", None, {}, {"Mira": "red", "Aya": "yellow"}, "night", "m1"),
            _branch_scene("s2", "s1", {"Mira": "red", "Aya": "yellow", "Ken": "blue"},
                          {"Mira": "red", "Aya": "yellow", "Ken": "blue"}, "night", PRE_MARK),
        ]
        return {"story": {"scenes": scenes, "chapters": [], "done": {}, "seq": 2, "card": "Mira"},
                "roam": _pre_roam("none", here="a1.hall")}

    async def test_person_from_the_opening_reply_is_with_you(self):
        _, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route()
        self.assertEqual(status, 200)
        people = {p["name"]: p for p in data["people"]}
        self.assertEqual(people["Ken"]["place"], "a1.hall")
        self.assertEqual(people["Mira"]["place"], "a1.hall")
        self.assertEqual(people["Aya"]["place"], "a1.bedroom")


class TestRoamOrder(PeopleBase):
    async def test_rooms_painted_before_any_line(self):
        events = []

        async def handler(idea, index):
            events.append("room")
            return None

        _, patch = self.fake_render(handler)

        def ask(cfg, prompt):
            self.ollama_calls.append(prompt)
            if "Person:" in prompt:
                events.append("line")
            return "not json"

        with patch, mock.patch.object(proxy, "_ollama_ask", new=ask):
            _, data = await self.until_areas()
            self.assertTrue(await self.wait_done_painting())
            self.assertTrue(await self.wait_for(lambda: len((self.roam_state() or {}).get("bangs", {})) == 3))
        first_line = events.index("line")
        self.assertEqual(events[:first_line], ["room"] * 6)

    async def test_bang_error_logged_painting_continues(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(roam, "bang_line", side_effect=RuntimeError("boom")):
            with self.assertLogs("proxy", level="WARNING") as logs:
                await self.until_areas()
                self.assertTrue(await self.wait_done_painting())
                self.assertTrue(await self.wait_for(lambda: any(
                    "roam lines failed: RuntimeError" in line for line in logs.output)))
        self.assertTrue(all(p.get("picture") == "ready" for p in self.places()))


TOWN_PLACES = [{"name": n, "look": f"The {n.lower()}."} for n in ("Cafe", "Park", "Library", "Beach", "Shop")]


class TestTownRoute(RoamBase):
    PATH = "/v1/scene/heartmorrow/town/w1/roam"

    def town_key(self):
        return heartmorrow.town_chat_key("w1")

    def town_state(self):
        entry = self.state_json().get(self.town_key())
        return entry.get("roam") if isinstance(entry, dict) else None

    def town_places(self):
        areas = (self.town_state() or {}).get("areas") or {}
        return [p for a in areas.values() for p in a["places"].values()]

    async def town_route(self, places=TOWN_PLACES, here=None, context="Town: Test.", headers=FWD):
        r = await self.client.post(self.PATH, headers=headers, json={"context": context, "places": places, "here": here})
        return r.status, await r.json()

    def test_town_key_is_not_a_date(self):
        self.assertTrue(heartmorrow.town_chat_key("w1").startswith("hmtown:"))
        self.assertFalse(heartmorrow.is_date(heartmorrow.town_chat_key("w1")))
        self.assertTrue(heartmorrow.is_date(heartmorrow.date_chat_key("w1")))

    async def test_town_route_needs_auth(self):
        r = await self.client.post(self.PATH, json={"context": "", "places": TOWN_PLACES, "here": None})
        self.assertEqual(r.status, 401)
        r = await self.client.post(self.PATH, headers={"Authorization": "Bearer wrong"},
                                   json={"context": "", "places": TOWN_PLACES, "here": None})
        self.assertEqual(r.status, 401)

    async def test_town_route_bad_body(self):
        place = {"name": "Cafe", "look": ""}
        bad = [
            {"places": [place]}, {"context": 5, "places": [place]}, {"context": "x" * 2001, "places": [place]},
            {"context": "", "places": []}, {"context": "", "places": [place] * 9}, {"context": "", "places": "x"},
            {"context": "", "places": [{"name": ""}]}, {"context": "", "places": [{"name": "x" * 81}]},
            {"context": "", "places": [{"name": "A", "look": "x" * 301}]}, {"context": "", "places": [{"name": 5}]},
            {"context": "", "places": [place], "here": 5}, {"context": "", "places": ["Cafe"]}, [], None,
        ]
        for body in bad:
            r = await self.client.post(self.PATH, headers=FWD, json=body)
            self.assertEqual(r.status, 400, body)
            self.assertIn("message", (await r.json())["error"])
        r = await self.client.post(self.PATH, headers=FWD, data=b"not json")
        self.assertEqual(r.status, 400)
        r = await self.client.post("/v1/scene/heartmorrow/town/" + "w" * 201 + "/roam", headers=FWD,
                                   json={"context": "", "places": [place]})
        self.assertEqual(r.status, 400)

    async def test_town_route_shape(self):
        state, patch = self.fake_render()
        with patch:
            deadline = time.monotonic() + 2.0
            data = None
            while time.monotonic() < deadline:
                status, data = await self.town_route()
                self.assertEqual(status, 200)
                if data["areas"]:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(set(data), {"areas", "here", "people", "ready", "painting"})
            self.assertIs(data["painting"], True)
            self.assertEqual(data["people"], [])
            places = [p for a in data["areas"].values() for p in a["places"].values()]
            self.assertEqual([p["name"] for p in places], [t["name"] for t in TOWN_PLACES])
            for p in places:
                self.assertIn("url", p)
            self.assertTrue(await self.wait_for(lambda: len(self.town_places()) == 5 and all(
                p.get("picture") == "ready" for p in self.town_places())))
            _, data = await self.town_route()
            self.assertTrue(data["ready"])
            self.assertTrue(all(p["url"].startswith("https://host.example/img/")
                                for a in data["areas"].values() for p in a["places"].values()))

    async def test_town_layout_written_once(self):
        _, patch = self.fake_render()
        with patch:
            await self.town_route()
            self.assertTrue(await self.wait_for(lambda: bool(self.town_places())))
            await self.town_route()
            await asyncio.sleep(0.05)
            self.assertEqual(len(self.ollama_calls), 1)
            self.assertIn("Town: Test.", self.ollama_calls[0])
            self.assertIn("Cafe, Park, Library, Beach, Shop", self.ollama_calls[0])

    async def test_town_here_moves(self):
        _, patch = self.fake_render()
        with patch:
            await self.town_route()
            self.assertTrue(await self.wait_for(lambda: bool(self.town_places())))
            status, data = await self.town_route(here="a1.park")
            self.assertEqual(status, 200)
            self.assertEqual(data["here"], "a1.park")
            self.assertEqual(self.town_state()["here"], "a1.park")
            status, data = await self.town_route(here="nowhere")
            self.assertEqual(data["here"], "a1.park")  # an unknown place changes nothing

    async def test_town_painting_off_paints_nothing(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        state, patch = self.fake_render()
        with patch:
            await self.town_route()
            self.assertTrue(await self.wait_for(lambda: bool(self.town_places())))
            await asyncio.sleep(0.1)
            self.assertEqual(state["ideas"], [])

    async def test_town_places_change_lays_out_again(self):
        _, patch = self.fake_render()
        with patch:
            await self.town_route()
            self.assertTrue(await self.wait_for(lambda: len(self.town_places()) == 5))
            await self.wait_done_painting_town()
            other = [{"name": n, "look": ""} for n in ("Dock", "Mill", "Farm", "Inn")]
            await self.town_route(places=other)
            self.assertTrue(await self.wait_for(lambda: sorted(p["name"] for p in self.town_places()) == sorted(
                p["name"] for p in other)))

    async def wait_done_painting_town(self):
        return await self.wait_for(lambda: all(p.get("picture") in ("ready", "failed") for p in self.town_places()))

    async def test_town_answer_says_painting_is_off(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        _, data = await self.town_route()
        self.assertIs(data["painting"], False)

    async def test_town_street_built_when_model_is_down(self):
        _, patch = self.fake_render()

        def down(cfg, prompt):
            raise RuntimeError("down")

        with patch, mock.patch.object(proxy, "_ollama_ask", new=down):
            await self.town_route()
            self.assertTrue(await self.wait_for(lambda: len(self.town_places()) == 5))
        self.assertEqual([p["name"] for p in self.town_places()], [t["name"] for t in TOWN_PLACES])

    async def test_layout_for_old_places_is_dropped_when_places_changed_meanwhile(self):
        _, patch = self.fake_render()
        started, release = threading.Event(), threading.Event()

        def slow(cfg, prompt):
            if not started.is_set():
                started.set()
                release.wait(2.0)
            return "not json"

        other = [{"name": n, "look": ""} for n in ("Dock", "Mill", "Farm", "Inn")]
        with patch, mock.patch.object(proxy, "_ollama_ask", new=slow):
            await self.town_route()
            self.assertTrue(await self.wait_for(started.is_set))
            await self.town_route(places=other)
            release.set()
            for _ in range(200):
                await self.town_route(places=other)
                if sorted(p["name"] for p in self.town_places()) == sorted(p["name"] for p in other):
                    break
                await asyncio.sleep(0.01)
        self.assertEqual(sorted(p["name"] for p in self.town_places()), sorted(p["name"] for p in other))

    async def test_town_route_leaves_story_route_alone(self):
        _, patch = self.fake_render()
        with patch:
            await self.town_route()
            await asyncio.sleep(0.05)
            status, data = await self.roam_route(marks=[])
            self.assertEqual(status, 200)
            self.assertEqual(data["areas"], {})


if __name__ == "__main__":
    unittest.main()


HOUSE = json.dumps({"name": "House", "entrance": "h", "exits": ["Street"], "places": [
    {"id": "h", "name": "Hall", "links": {"north": "k", "east": "s", "west": "d"}},
    {"id": "k", "name": "Kitchen", "links": {"east": "g"}},
    {"id": "s", "name": "Study", "links": {"north": "g"}},
    {"id": "d", "name": "Bedroom", "links": {}},
    {"id": "g", "name": "Garden", "links": {}},
    {"id": "b", "name": "Bath", "links": {"south": "d"}}]})


def _street(extra=None):
    places = [{"id": "s", "name": "Street", "links": {"north": "p", "east": "a", "west": "q"}},
              {"id": "p", "name": "Park", "links": {"north": "f"}},
              {"id": "a", "name": "Alley"}, {"id": "q", "name": "Shop"}, {"id": "f", "name": "Fountain"}]
    if extra:
        places.append(extra)
    return json.dumps({"name": "Main Street", "entrance": "s", "exits": ["Beach", "Station"], "places": places})


STREET = _street()


class GoBase(RoamBase):
    model_down = False

    def layout_ask(self, street=STREET):
        def ask(cfg, prompt):
            self.ollama_calls.append(prompt)
            if "Person:" in prompt:
                return '{"line": "Hi"}'
            if "Write this area" in prompt:
                if self.model_down:
                    raise RuntimeError("down")
                return street
            return HOUSE
        return ask

    def layouts(self):
        return [c for c in self.ollama_calls if "Known place names" in c]

    async def route(self, **extra):
        r = await self.client.post("/v1/scene/roam", headers=FWD, json={"marks": [self.mark], "here": None, **extra})
        return r.status, await r.json()

    async def house_ready(self):
        await self.make_story()
        status, _ = await self.route()
        self.assertEqual(status, 200)
        self.assertTrue(await self.wait_done_painting())

    def area(self, aid):
        return ((self.roam_state() or {}).get("areas") or {}).get(aid)

    async def exit_state(self):
        _, data = await self.route()
        return data["areas"]["a1"]["exits"][0]["state"]

    async def until_exit_state(self, want):
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if await self.exit_state() == want:
                return True
            await asyncio.sleep(0.01)
        return False


class TestRoamGo(GoBase):
    async def test_go_writes_the_new_area_once(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.house_ready()
            self.assertEqual(len(self.layouts()), 1)
            _, data = await self.route()
            self.assertEqual(data["areas"]["a1"]["exits"], [{"name": "Street", "to": None, "state": "new"}])
            status, _ = await self.route(go={"area": "a1", "exit": 0})
            self.assertEqual(status, 200)
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            await asyncio.sleep(0.1)
        self.assertEqual(len(self.layouts()), 2)
        a1, a2 = self.area("a1"), self.area("a2")
        self.assertTrue(3 <= len(a2["places"]) <= 8)
        self.assertEqual(a1["exits"], [{"name": "Main Street", "to": "a2"}])
        self.assertEqual(a2["exits"][0], {"name": "House", "to": "a1"})
        self.assertEqual([e["name"] for e in a2["exits"]], ["House", "Beach", "Station"])
        self.assertEqual(self.roam_state()["going"], "a2.street")
        self.assertIn("reached from House", self.layouts()[1])
        self.assertIn("Write this area: Street", self.layouts()[1])

    async def test_go_bad_body(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.house_ready()
            await asyncio.sleep(0.05)
            before, asks = json.dumps(self.roam_state(), sort_keys=True), len(self.ollama_calls)
            for go in ([], "a1", 5, {"area": 5, "exit": 0}, {"area": "a1", "exit": "0"}, {"area": "a1"}, {"exit": 0},
                       {"area": "a1", "exit": 3}, {"area": "a1", "exit": -1}, {"area": "a1", "exit": True},
                       {"area": "a1", "exit": 1.5}, {"area": "x" * 81, "exit": 0},
                       {"area": "nope", "exit": 0}, {"area": "a1", "exit": 2}):
                status, data = await self.route(go=go)
                self.assertEqual(status, 400, go)
                self.assertIn("go ", data["error"]["message"])
            await asyncio.sleep(0.05)
            self.assertEqual(json.dumps(self.roam_state(), sort_keys=True), before)
            self.assertEqual(len(self.ollama_calls), asks)

    async def test_go_on_a_built_exit_asks_nothing(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.house_ready()
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            self.assertTrue(await self.wait_done_painting(count=11))
            asks = len(self.ollama_calls)
            status, data = await self.route(go={"area": "a1", "exit": 0})
            self.assertEqual(status, 200)
            await asyncio.sleep(0.1)
            self.assertEqual(data["areas"]["a1"]["exits"][0]["to"], "a2")
            self.assertEqual(len(self.ollama_calls), asks)
            self.assertEqual(len(self.areas_in_state()), 2)

    def areas_in_state(self):
        return (self.roam_state() or {}).get("areas") or {}

    async def test_new_area_entrance_painted_first(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(idea, index):
            if index == 0:
                started.set()
                await release.wait()
            return None

        state, patch = self.fake_render(handler)
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.make_story()
            await self.route()
            self.assertTrue(await self.wait_for(started.is_set))
            _, data = await self.route(go={"area": "a1", "exit": 0})
            self.assertEqual(data["areas"]["a1"]["exits"][0]["state"], "writing")
            release.set()
            self.assertTrue(await self.wait_for(lambda: len(state["ideas"]) >= 11))
        self.assertIn("An empty Hall", state["ideas"][0])
        self.assertIn("An empty Street", state["ideas"][1])

    async def test_go_during_painting_is_written_between_rooms(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(idea, index):
            if index == 1:
                started.set()
                await release.wait()
            return None

        state, patch = self.fake_render(handler)
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.make_story()
            await self.route()
            self.assertTrue(await self.wait_for(started.is_set))
            await self.route(go={"area": "a1", "exit": 0})
            await asyncio.sleep(0.05)
            self.assertIsNone(self.area("a2"))  # the room being painted is not cut off
            release.set()
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            self.assertTrue(await self.wait_for(lambda: len(state["ideas"]) >= 11))
        self.assertEqual(state["max_active"], 1)

    async def test_new_area_skips_place_names_of_old_areas(self):
        _, patch = self.fake_render()
        street = _street({"id": "k", "name": "  kitchen ", "links": {"north": "q"}})
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask(street)):
            await self.house_ready()
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
        names = [p["name"] for p in self.area("a2")["places"].values()]
        self.assertEqual(sorted(names), ["Alley", "Fountain", "Park", "Shop", "Street"])
        prompt = self.layouts()[1]
        self.assertIn("3-8", prompt)
        known_line = next(line for line in prompt.splitlines() if line.startswith("Known place names"))
        self.assertNotIn("Kitchen", known_line)

    async def test_unusable_layout_for_a_new_area_is_failed_not_a_copy_house(self):
        _, patch = self.fake_render()

        def ask(cfg, prompt):
            self.ollama_calls.append(prompt)
            return "not json" if "Write this area" in prompt else HOUSE

        with patch, mock.patch.object(proxy, "_ollama_ask", new=ask):
            await self.house_ready()
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.until_exit_state("failed"))
        self.assertIsNone(self.area("a2"))

    async def test_go_with_painting_off_still_writes_but_paints_nothing(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        state, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.make_story()
            await self.route()
            self.assertTrue(await self.wait_for(lambda: len(self.places()) == 6))
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            await asyncio.sleep(0.05)
        self.assertEqual(state["ideas"], [])

    async def test_go_after_the_task_finished_is_written(self):
        state, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.house_ready()
            await asyncio.sleep(0.2)  # the roam task has ended
            await self.route(go={"area": "a1", "exit": 0})
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            self.assertTrue(await self.wait_done_painting(count=11))
        self.assertEqual(len(state["ideas"]), 11)

    async def test_go_when_model_down_flags_failed_and_retry_works(self):
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.house_ready()
            self.model_down = True
            with self.assertLogs("proxy", level="WARNING") as logs:
                await self.route(go={"area": "a1", "exit": 0})
                self.assertTrue(await self.until_exit_state("failed"))
            self.assertTrue(any("roam layout: local model unavailable, retry later" in line
                                for line in logs.output), logs.output)
            self.assertIsNone(self.area("a2"))
            self.assertEqual(len(self.layouts()), 2)
            self.model_down = False
            _, data = await self.route(go={"area": "a1", "exit": 0})
            self.assertEqual(data["areas"]["a1"]["exits"][0]["state"], "writing")
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            await asyncio.sleep(0.05)
            self.assertEqual(len(self.layouts()), 3)

    async def test_route_shows_exit_states(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat", "roam_painting": False})
        self.assertEqual(r.status, 200)
        _, patch = self.fake_render()
        with patch, mock.patch.object(proxy, "_ollama_ask", new=self.layout_ask()):
            await self.make_story()
            await self.route()
            self.assertTrue(await self.wait_for(lambda: len(self.places()) == 6))
            self.assertEqual(await self.exit_state(), "new")
            _, data = await self.route(go={"area": "a1", "exit": 0})
            self.assertEqual(data["areas"]["a1"]["exits"][0]["state"], "writing")
            self.assertTrue(await self.wait_for(lambda: self.area("a2") is not None))
            self.assertTrue(await self.until_exit_state("painting"))
            _, data = await self.route()
            self.assertEqual([e["state"] for e in data["areas"]["a2"]["exits"]], ["painting", "new", "new"])  # the way back leads to an unpainted hall
            r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "chat", "roam_painting": True})
            self.assertEqual(r.status, 200)
            await self.route()
            self.assertTrue(await self.until_exit_state("ready"))


class TestGoBackgroundOff(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        entry["roam"] = _pre_roam("none")
        return entry

    def extra_cfg(self, out):
        cfg = super().extra_cfg(out)
        cfg["background_jobs"] = False
        return cfg

    async def test_dropped_go_is_failed_not_writing_forever(self):
        status, _ = await self.pre_route(go={"area": "a1", "exit": 0})
        self.assertEqual(status, 200)
        state = None
        for _ in range(100):
            await asyncio.sleep(0.01)
            _, data = await self.pre_route()
            state = data["areas"]["a1"]["exits"][0]["state"]
            if state != "writing":
                break
        self.assertEqual(state, "failed")


class TestGoFromTown(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        area = roam.write_town("a1", "", ["Cafe", "Park", "Library", "Beach"], {}, lambda p: "")
        area["exits"] = [{"name": "Outside", "to": None}]
        for p in area["places"].values():
            p["picture"] = "ready"
        entry["roam"] = {"areas": {"a1": area}, "here": area["entrance"], "followers": []}
        return entry

    async def test_fallback_house_is_not_added_behind_an_exit(self):
        _, patch = self.fake_render()
        with patch:
            await self.pre_route(go={"area": "a1", "exit": 0})
            state = None
            for _ in range(100):
                await asyncio.sleep(0.01)
                _, data = await self.pre_route()
                state = data["areas"]["a1"]["exits"][0]["state"]
                if state != "writing":
                    break
        self.assertEqual(state, "failed")
        self.assertEqual(list(self.roam_state()["areas"]), ["a1"])


class TestGoFull(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        roam_state = _pre_roam("ready")
        for i in range(1, 5):
            places = {f"f{i}.p{j}": {"id": f"f{i}.p{j}", "name": f"F{i} P{j}", "links": {}, "out": j == 0,
                                     "picture": "ready", "seen": False, "look": ""} for j in range(8)}
            roam_state["areas"][f"f{i}"] = {"id": f"f{i}", "name": f"F{i}", "places": places,
                                            "entrance": f"f{i}.p0", "exits": []}
        entry["roam"] = roam_state
        return entry

    async def test_go_refused_when_fewer_than_3_places_left(self):
        _, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route(go={"area": "a1", "exit": 0})
            self.assertEqual(status, 200)
            self.assertEqual(data["areas"]["a1"]["exits"], [{"name": "Outside", "to": None, "state": "full"}])
            await asyncio.sleep(0.1)
        self.assertEqual([c for c in self.ollama_calls if "Known place names" in c], [])
        self.assertEqual(len(self.roam_state()["areas"]), 5)


class TestGoOldState(PreloadBase):
    def chat_entry(self):
        entry = super().chat_entry()
        roam_state = _pre_roam("none")
        del roam_state["areas"]["a1"]["exits"]
        entry["roam"] = roam_state
        return entry

    async def test_old_area_without_exits_gets_outside(self):
        _, patch = self.fake_render()
        with patch:
            status, data = await self.pre_route()
            self.assertEqual(status, 200)
            self.assertEqual(data["areas"]["a1"]["exits"], [{"name": "Outside", "to": None, "state": "new"}])
            status, data = await self.pre_route(go={"area": "a1", "exit": 0})
            self.assertEqual(status, 200)

    async def test_old_state_without_going_reads_default(self):
        self.assertNotIn("going", self.roam_state())
        _, patch = self.fake_render()
        with patch:
            status, _ = await self.pre_route()
            self.assertEqual(status, 200)
            self.assertTrue(await self.wait_done_painting())

