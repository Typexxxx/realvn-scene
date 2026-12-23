"""The story game through the bridge, with the real engine (engine/cli.js)."""
import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game
import proxy
import story
from test_proxy import FWD, reply
from test_proxy_story import StoryBase

FIRST = "Ann smiles at you in the old hall today."
SECOND = "She walks with you down to the river bank."
OTHER = "She stays by the fire and pours the tea."
START = json.dumps({"nature": "calm and dry", "stats": {"charm": 5}})


def tag(text):
    return f"\n[[game: {text}]]"


@unittest.skipUnless(game.engine_command(), "Node or engine/cli.js is missing")
class GameBase(StoryBase):
    def extra_cfg(self, out):
        return {**super().extra_cfg(out), "game": True, "faces": False}

    answer = START
    asked = ()

    async def default_upstream(self, payload, stream):
        if payload["messages"][0]["role"] == "system" and "story game" in payload["messages"][0]["content"]:
            self.asked = [*self.asked, payload]
            return 200, reply(self.answer)
        return 200, reply(self.reply)

    def stream_upstream(self, pieces):
        streamed = super().stream_upstream(pieces)

        async def up(payload, stream):
            return await (streamed if stream else self.default_upstream)(payload, stream)
        return up

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app[proxy.GAME].child.limit = 10  # a busy test machine must not skip turns

    async def settle(self):
        for _ in range(500):
            if not self.app[proxy.GAME].tasks:
                return
            await asyncio.sleep(0.01)

    async def page(self, *marks, path="/v1/scene/game", **body):
        newest_first = [story.fingerprint(m) for m in reversed(marks)]  # as the page sends them
        r = await self.client.post(path, headers=FWD, json={"marks": newest_first, **body})
        return r.status, await r.json()

    async def act(self, *marks, **body):
        return (await self.page(*marks, path="/v1/scene/game/act", **body))[1]

    def sent(self):
        return self.chats()[-1]["messages"][-1]["content"]

    def chats(self):
        """What was sent for chat replies, without the game's own requests."""
        return [p for p in self.seen if "story game" not in p["messages"][0]["content"]]

    @staticmethod
    def goals(page):
        return [g["text"] for g in page["view"]["goals"]]

    @staticmethod
    def stat(page, key):
        return next(s["value"] for s in page["view"]["stats"] if s["key"] == key)


class TestChat(GameBase):
    async def test_note_goes_in_and_tag_never_shows(self):
        data = await self.say(self.msgs(), FIRST + tag("time +2h"))
        self.assertEqual(self.text(data).strip(), FIRST)
        self.assertIn("[[game:", self.sent())

    async def test_stream_hides_the_tag_at_every_split(self):
        full = f"{FIRST}\n[[game: goal new: find the key]]\n[[state: place=Hall]]\n[[story: title=Night]]"
        for i in range(0, len(full) + 1, 4):
            raw = await self.say(self.msgs(), None, pieces=[p for p in (full[:i], full[i:]) if p])
            text = "".join(json.loads(line[6:])["choices"][0]["delta"].get("content", "")
                           for line in raw.decode().splitlines() if line.startswith("data: {"))
            self.assertEqual(text.strip(), FIRST, i)
        _, page = await self.page(FIRST)
        self.assertEqual(self.goals(page), ["find the key"])

    async def test_state_moves_and_a_swipe_takes_it_back(self):
        await self.say(self.msgs(), FIRST + tag("goal new: find the key"))
        await self.say(self.msgs(FIRST), SECOND + tag("goal new: cross the river"))
        await self.say(self.msgs(FIRST), None, pieces=[OTHER + tag("goal new: brew some tea")])
        self.assertNotIn("cross the river", self.sent())
        _, page = await self.page(FIRST, OTHER)
        self.assertEqual(self.goals(page), ["find the key", "brew some tea"])
        self.assertTrue(page["on"])
        self.assertIn("value", page["settings"][0])
        # the client sends an old reply back changed: an image link and trimmed spaces
        await self.say(self.msgs(FIRST, f"  {SECOND}\n\n![scene](https://x/img/a)"), "Third." + tag("time +1h"))
        self.assertIn("cross the river", self.sent())
        self.assertNotIn("brew some tea", self.sent())

    async def test_the_menu_follows_the_reply_on_screen_after_swiping_back(self):
        await self.say(self.msgs(), FIRST)
        await self.say(self.msgs(FIRST), SECOND + tag("goal new: cross the river"))
        await self.say(self.msgs(FIRST), OTHER + tag("goal new: brew some tea"))
        _, page = await self.page(FIRST, SECOND)
        self.assertEqual(self.goals(page), ["cross the river"])

    async def test_a_new_first_message_key_still_finds_the_reply(self):
        await self.say(self.msgs(), FIRST + tag("goal new: find the key"))
        trimmed = [self.msgs()[0], {"role": "user", "content": "much later"},
                   {"role": "assistant", "content": FIRST}, {"role": "user", "content": "on"}]
        await self.say(trimmed, SECOND)
        self.assertIn("find the key", self.sent())

    async def test_start_answer_is_a_plain_request_and_survives_a_swipe(self):
        await self.say(self.msgs(), FIRST)
        await self.settle()
        ask, = self.asked
        self.assertEqual((ask["model"], ask["max_tokens"], len(ask["messages"]), ask["reasoning"]),
                         ("primary/model", 400, 2, {"enabled": False}))
        _, page = await self.page(FIRST)
        self.assertEqual(self.stat(page, "charm"), 5)
        await self.say(self.msgs(), OTHER)  # the first reply written again
        await self.settle()
        _, page = await self.page(OTHER)
        self.assertEqual(self.stat(page, "charm"), 5)
        self.assertEqual(len(self.asked), 1)

    async def test_answer_arriving_after_the_next_reply_still_lands(self):
        gate = asyncio.Event()
        plain = self.default_upstream

        async def slow(payload, stream):
            if "story game" in payload["messages"][0]["content"]:
                await gate.wait()
            return await plain(payload, stream)
        self.default_upstream = slow
        await self.say(self.msgs(), FIRST)
        await self.say(self.msgs(FIRST), SECOND)  # a new turn and a rewrite while the request is open
        await self.say(self.msgs(FIRST), OTHER)
        gate.set()
        await self.settle()
        _, page = await self.page(FIRST, OTHER)
        self.assertEqual(self.stat(page, "charm"), 5)

    async def test_menu_choices_and_the_roll_survive_a_swipe(self):
        await self.say(self.msgs(), FIRST)
        await self.settle()
        done = await self.act(FIRST, act="roll", stat="charm", level="easy", text="I wink at her")
        self.assertIn("rolled", done["roll"])
        self.assertEqual(done["line"], "I wink at her")
        await self.say(self.msgs(FIRST), SECOND)
        rolled = f"rolled {done['roll']['rolled']}"
        self.assertIn(rolled, self.sent())
        await self.act(FIRST, SECOND, act="setting", key="pace", value=4)  # chosen after the reply that gets replaced
        await self.say(self.msgs(FIRST), OTHER)
        self.assertIn(rolled, self.sent())
        self.assertIn("Move fast", self.sent())
        await self.say(self.msgs(FIRST, OTHER), "Third.")
        self.assertNotIn("The dice say", self.sent())
        self.assertIn("Move fast", self.sent())

    async def test_game_off_sends_no_note_and_asks_nothing(self):
        await self.say(self.msgs(), FIRST)
        await self.settle()
        self.asked = []
        page = await self.act(FIRST, act="setting", key="game", value=False)
        self.assertFalse(page["on"])
        await self.say(self.msgs(FIRST), SECOND + tag("feel Bob: trust up, because x"))
        await self.settle()
        self.assertNotIn("[[game:", self.sent())
        self.assertEqual(self.asked, [])
        page = await self.act(FIRST, SECOND, act="setting", key="game", value=True)
        self.assertTrue(page["on"])

    async def test_failed_ask_is_tried_twice_and_the_light_stays(self):
        plain = self.default_upstream
        tries = []

        async def failing(payload, stream):
            if "story game" in payload["messages"][0]["content"]:
                tries.append(1)
                return 500, {"error": {"message": "no"}}
            return await plain(payload, stream)
        self.default_upstream = failing
        data = await self.say(self.msgs(), FIRST)
        await self.settle()
        self.assertEqual((self.text(data).strip(), len(tries)), (FIRST, 2))
        r = await self.client.get("/v1/scene/setup", headers=FWD)
        self.assertEqual((await r.json())["model"]["state"], "ok")

    async def test_failed_request_leaves_no_state(self):
        async def down(payload, stream):
            return 500, {"error": {"message": "no"}}
        self.default_upstream = down
        await self.say(self.msgs(), "x")
        _, page = await self.page(FIRST)
        self.assertEqual(page, {"on": True, "view": None})

    async def test_dead_engine_does_not_break_the_reply(self):
        self.app[proxy.GAME].child.cmd = [sys.executable, "-c", "raise SystemExit(1)"]
        with self.assertLogs("game", level="WARNING"):
            data = await self.say(self.msgs(), FIRST + tag("time +2h"))
        self.assertEqual(self.text(data).strip(), FIRST)
        status, page = await self.page(FIRST)
        self.assertEqual(status, 200)

    async def test_routes_need_the_key_and_good_input(self):
        r = await self.client.post("/v1/scene/game", json={"marks": []})
        self.assertEqual(r.status, 401)
        r = await self.client.post("/v1/scene/game", headers=FWD, json={"marks": "x"})
        self.assertEqual(r.status, 400)

    async def test_think_is_used_once(self):
        await self.say(self.msgs(), FIRST)
        status, _ = await self.page(FIRST, path="/v1/scene/think")
        self.assertEqual(status, 200)
        await self.say(self.msgs(FIRST), SECOND)
        self.assertEqual(self.chats()[-1]["reasoning"]["effort"], "high")
        self.assertIn("Think longer before you answer.", self.sent())
        await self.say(self.msgs(FIRST, SECOND), OTHER)
        self.assertEqual(self.chats()[-1]["reasoning"], {"enabled": False})


class TestLiveFindings(GameBase):
    SYSTEM = ("<Ann's Persona>Ann runs the old hall.</Ann's Persona>\n"
              "<UserPersona>Kai is a sailor.</UserPersona>")

    def chat(self, *said, system=SYSTEM, bot=()):
        out = [{"role": "system", "content": system}, {"role": "user", "content": "."}]
        for i, text in enumerate(said):
            out += [{"role": "assistant", "content": bot[i] if i < len(bot) else f"Hello {i}."},
                    {"role": "user", "content": text}]
        return out

    def test_the_player_name(self):
        name = proxy._player_name
        other = "<UserPersona>A sailor.</UserPersona>"
        self.assertEqual(name(self.chat("Kai: hi"), "Ann"), "Kai")
        self.assertEqual(name(self.chat("Note: be brief"), "Ann"), "")
        self.assertEqual(name(self.chat("Ann: she says"), "Ann"), "")
        self.assertEqual(name(self.chat("Mo: hi", system=other), "Ann"), "")
        self.assertEqual(name(self.chat("Mo: hi", "Mo: again", system=other), "Ann"), "Mo")
        self.assertEqual(name(self.chat("hi", system="<UserPersona>Name: Rin Vale\nA sailor.</UserPersona>"), "Ann"), "Rin Vale")
        self.assertEqual(name([{"role": "user", "content": "x", "name": "Sue"}], "Ann"), "Sue")

    async def test_a_wrong_stored_player_name_is_corrected_by_a_sure_one(self):
        game_ = self.app[proxy.GAME]
        msgs = [{"role": "user", "content": "hi"}]
        turn = await game_.prepare("fix", msgs, "Ann", "Mo", "", "Kai is a sailor.")
        await game_.commit(turn, FIRST, "")
        msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": FIRST}, {"role": "user", "content": "go"}]
        unsure = await game_.prepare("fix", msgs, "Ann", "Zed", "", "Kai is a sailor.")
        self.assertNotIn("player", [e["type"] for e in unsure.events])
        turn = await game_.prepare("fix", msgs, "Ann", "Kai", "", "Kai is a sailor.")
        await game_.commit(turn, SECOND, "")
        self.assertEqual(game_._saved(turn.chat, story.fingerprint(SECOND))[0]["player"], "Kai")

    async def test_the_player_never_shows_as_a_person_also_on_an_old_save(self):
        nameless = "<Ann's Persona>Ann runs the old hall.</Ann's Persona>"
        block = "\n[[state:\nplace=Hall\npresent=Ann, Kai\n]]"
        first, second = FIRST, SECOND
        await self.say(self.chat("hi", system=nameless), first + block)
        await self.say(self.chat("hi", "go", system=nameless, bot=["Hello.", first]),
                       second + block.replace("Hall", "River") + tag("time +3h"))
        _, page = await self.page(second)
        self.assertIn("Kai", [p["name"] for p in page["view"]["people"]])
        await self.say(self.chat("hi", "Kai: go", "Kai: on", bot=["Hello.", first, second]), OTHER + tag("status Kai: +tired 4h"))
        _, page = await self.page(OTHER)
        self.assertEqual([p["name"] for p in page["view"]["people"]], ["Ann"])
        self.assertEqual([s["who"] for s in page["view"]["statuses"]], ["You"])

    async def test_a_missing_tag_gets_one_reminder_and_risk_needs_ideas(self):
        await self.say(self.msgs(), FIRST)
        self.assertNotIn("left the hidden line out", self.sent())
        await self.say(self.msgs(FIRST), SECOND + tag("none"))
        self.assertIn("left the hidden line out", self.sent())
        self.assertIn("give its risk, with the number", self.sent())
        await self.say(self.msgs(FIRST, SECOND), OTHER)
        self.assertNotIn("left the hidden line out", self.sent())

    async def test_the_clock_follows_the_state_line(self):
        await self.say(self.msgs(), FIRST + "\n[[state:\ntime=Monday morning\n]]" + tag("time +10m"))
        await self.say(self.msgs(FIRST), SECOND + "\n[[state:\ntime=Monday evening\n]]")
        _, page = await self.page(SECOND)
        self.assertEqual(page["view"]["now"]["clock"], "18:00")


class TestOff(StoryBase):
    async def test_config_off(self):
        await self.say(self.msgs(), "Hi.")
        r = await self.client.post("/v1/scene/game", headers=FWD, json={"marks": []})
        self.assertEqual(await r.json(), {"on": False})


if __name__ == "__main__":
    unittest.main()
