"""Poses in the hidden tag, one full picture for a pose that is not standing, the new-look flag,
the missing-tag sentence and the switch. Fake scene memory node only; texts are neutral."""
import asyncio
import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import proxy
import state
from test_proxy_regen import FWD
from test_proxy_vn_layers import BODY, LayerBase, LayerComfy

SANA = {"name": "Sana", "description": "d", "personality": "p"}
WORDS = r"(?i)\b(sitting|lying|kneeling|leaning|standing)\b"


def reply(pose="standing", outfit="white t-shirt", place="Living room", others="", face=None, scene="new"):
    scene = f"[scene: {scene}; face: {face}]\n" if face else ""
    return f"{scene}[[state: outfit Sana={outfit}; pose Sana={pose}; place={place}; time=evening{others}]]\n" + BODY


class TestPoseItem(unittest.TestCase):
    def test_pose_item_is_read_per_person(self):
        text, got = state.parse_states("Hi.\n[[state: pose Sana=sitting; pose Kai=lying; place=couch]]")
        self.assertEqual((text, got), ("Hi.\n", {"poses": {"Sana": "sitting", "Kai": "lying"}, "place": "couch"}))

    def test_pose_is_read_by_its_nearest_word_or_dropped(self):
        for value, want in (("sits on the couch", "sitting"), ("seated", "sitting"), ("on the couch", "sitting"),
                            ("lying down", "lying"), ("lays on the bed", "lying"), ("kneels by the door", "kneeling"),
                            ("leaning on the wall", "leaning"), ("standing near the couch", "standing"),
                            ("Sitting", "sitting")):
            self.assertEqual(state.parse_states(f"[[state: pose Sana={value}]]")[1], {"poses": {"Sana": want}}, value)
        for value in ("dancing", "happy", "x"):
            self.assertIsNone(state.parse_states(f"[[state: pose Sana={value}]]")[1], value)

    def test_pose_without_a_name_is_dropped(self):
        self.assertIsNone(state.parse_states("[[state: pose=sitting]]")[1])

    def test_poses_merge_like_outfits(self):
        got = state.merge({"poses": {"A": "sitting"}, "place": "hall"}, {"poses": {"B": "lying"}, "time": "night"})
        self.assertEqual(got, {"poses": {"A": "sitting", "B": "lying"}, "place": "hall", "time": "night"})

    def test_a_new_place_drops_the_poses_the_tag_does_not_give(self):
        old = {"place": "Living room", "poses": {"A": "sitting", "B": "lying"}}
        self.assertEqual(state.merge(old, {"place": "Kitchen", "poses": {"A": "standing"}})["poses"], {"A": "standing"})
        self.assertNotIn("poses", state.merge(old, {"place": "Kitchen"}))
        self.assertEqual(state.merge(old, {"place": "living room at night"})["poses"], old["poses"])  # same room, reworded
        self.assertEqual(state.merge(old, {"time": "night"})["poses"], old["poses"])
        self.assertEqual(state.merge({"poses": {"A": "sitting"}}, {"place": "Kitchen"})["poses"], {"A": "sitting"})  # no old place

    def test_current_pose_matches_by_full_name_or_one_word(self):
        cur = {"poses": {"Sana": "lying"}}
        self.assertEqual((state.current_pose(cur, "Sana Hart"), state.current_pose(cur, "Mira")), ("lying", None))
        self.assertIsNone(state.current_pose(None, "Sana"))

    def test_describe_and_instruction_name_poses_only_when_asked(self):
        cur = {"outfits": {"Sana": "white t-shirt"}, "poses": {"Sana": "sitting"}, "place": "couch"}
        self.assertNotIn("pose", state.describe(cur))
        self.assertEqual(state.describe(cur, poses=True), "outfit Sana=white t-shirt; pose Sana=sitting; place=couch")
        self.assertEqual(state.instruction({}), state.INSTRUCTION)
        asked = state.instruction(cur, poses=True)
        self.assertIn(state.POSE_INSTRUCTION, asked)
        self.assertIn("pose Sana=sitting", asked)
        self.assertNotIn(state.POSE_INSTRUCTION, state.instruction(cur))
        self.assertIn(state.MISSING, state.instruction(cur, missing=True))
        self.assertNotIn(state.MISSING, state.instruction(cur))

    def test_scene_state_goes_back_with_its_poses_and_old_ones_have_none(self):
        states = state.ChatStates("")
        states.data["k"] = {"outfits": {"A": "x"}, "poses": {"A": "sitting"}, "place": "hall"}
        states.set_scene_state("k", {"outfits": {"A": "y"}, "poses": {"A": "lying"}, "place": "hall"})
        self.assertEqual(states.get("k")["poses"], {"A": "lying"})
        states.set_scene_state("k", {"outfits": {"A": "y"}, "place": "hall"})  # a snapshot from before poses existed
        self.assertNotIn("poses", states.get("k"))

    def test_view_options_have_posed_pictures_on_by_default(self):
        states = state.ChatStates("")
        self.assertIs(states.view_options()["posed_pictures"], True)
        states.set_view_options(posed_pictures=False)
        self.assertIs(states.view_options()["posed_pictures"], False)
        states.data[state.VIEW_KEY]["posed_pictures"] = "no"
        self.assertIs(states.view_options()["posed_pictures"], True)


class PoseBase(LayerBase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertEqual((await self.client.post("/v1/scene/card", headers=FWD, json=SANA)).status, 200)
        await self.vn()

    def chat_data(self):
        data = json.loads(Path(self.state_file).read_text(encoding="utf-8"))
        return next(v for k, v in data.items() if k != "_view")

    def asked(self):
        """The text the model was last asked (the last user message with the hidden lines)."""
        return self.payloads[-1]["messages"][-1]["content"]

    def bodies(self):
        return [m[2] for m in self.comfy.makes()]


class TestPosedPicture(PoseBase):
    async def test_standing_stays_a_sprite_over_the_room_and_asks_no_pose_of_the_sprite(self):
        await self.turn(reply("standing"))
        self.assertEqual(len(self.comfy.makes()), 3)  # room, talk check, base sprite
        self.assertTrue(all("moment" not in b.get("vn", {}) for b in self.bodies()))
        self.assertNotRegex(self.bodies()[2]["idea"], WORDS)
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_a_pose_draws_one_full_picture_in_the_saved_room(self):
        await self.turn(reply("sitting"))
        makes = self.bodies()
        self.assertEqual(len(makes), 3)  # room, talk check, the posed picture
        self.assertEqual(makes[2]["vn"], {"room": "wide_1.png", "moment": "event"})
        self.assertRegex(makes[2]["idea"], r"Sana is sitting in the Living room, wearing white t-shirt")
        self.assertEqual(self.comfy.cutouts(), [])
        j = await self.last()
        self.assertEqual((j["state"], j["layer"]), ("ok", "full"))
        self.assertNotIn("room", j)
        self.assertEqual(await self.fetch(j["url"]), b"vn_3.png")

    async def test_the_same_look_is_painted_once(self):
        await self.turn(reply("sitting"))
        await self.turn(reply("sitting"), n=2)
        self.assertEqual(len(self.comfy.makes()), 4)  # only the second talk check
        j = await self.last()
        self.assertEqual((j["layer"], await self.fetch(j["url"])), ("full", b"vn_3.png"))

    async def test_a_same_scene_reply_still_shows_a_new_pose_or_outfit(self):
        """The face tag's "same" only speaks of place and time: she may have sat down or changed clothes."""
        await self.turn(reply("standing", face="joy"))
        await self.turn(reply("sitting", face="joy", scene="same"), n=2)
        self.assertEqual((await self.last())["layer"], "full")
        await self.turn(reply("sitting", outfit="blue coat", face="sadness", scene="same"), n=3)
        self.assertRegex(self.bodies()[-1]["idea"], r"Sana is sitting in the Living room, wearing blue coat")
        await self.turn(reply("standing", outfit="blue coat", face="sadness", scene="same"), n=4)
        self.assertEqual((await self.last())["layer"], "sprite")

    async def test_a_same_scene_reply_with_the_same_look_keeps_the_picture(self):
        await self.turn(reply("sitting", face="joy"))
        before = len(self.comfy.makes())
        await self.turn(reply("sitting", face="joy", scene="same"), n=2)
        self.assertEqual(len(self.comfy.makes()), before)
        self.assertEqual((await self.last())["state"], "kept")

    async def test_another_outfit_or_other_people_is_another_picture_a_reworded_outfit_is_not(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "paint_ahead": False})  # no sprite for Kai
        self.assertEqual(r.status, 200)
        await self.turn(reply("sitting"))
        await self.turn(reply("sitting", outfit="blue coat"), n=2)
        self.assertEqual(len(self.comfy.makes()), 5)
        await self.turn(reply("sitting", outfit="a white t-shirt"), n=3)
        self.assertEqual(len(self.comfy.makes()), 6)  # the check only: the first picture is reused
        await self.turn(reply("sitting", others="; outfit Kai=jeans"), n=4)
        self.assertEqual(len(self.comfy.makes()), 8)
        await self.turn(reply("sitting", place="Kitchen"), n=5)  # a new room: its picture, then the posed one
        self.assertEqual(len(self.comfy.makes()), 11)
        self.assertEqual(len(self.chat_data()["posed"]), 4)

    async def test_another_expression_repaints_only_the_face_and_caches_it(self):
        await self.turn(reply("sitting"))
        await self.turn(reply("sitting", face="joy"), n=2)
        self.assertEqual([c[2] for c in self.comfy.faces()], [{"expression": "joy"}])
        self.assertEqual(len(self.comfy.makes()), 4)  # no new picture
        (entry,) = self.chat_data()["posed"].values()
        self.assertEqual(entry["faces"], {"joy": "vn_3.png"})
        await self.turn(reply("sitting", face="joy"), n=3)
        self.assertEqual(len(self.comfy.faces()), 1)

    async def test_a_regenerate_paints_a_new_one(self):
        await self.turn(reply("sitting"))
        status, regen = await self.regen()
        self.assertEqual(status, 200)
        self.assertEqual(regen["layer"], "full")
        self.assertEqual(await self.fetch(regen["url"]), b"vn_5.png")
        (entry,) = self.chat_data()["posed"].values()
        self.assertEqual((entry["recipe"], entry["file"]), ("r5", "vn_5.png"))

    async def test_a_missing_file_is_painted_again(self):
        await self.turn(reply("sitting"))
        Path(self.out, "vn_3.png").unlink()
        await self.turn(reply("sitting"), n=2)
        self.assertEqual(await self.fetch((await self.last())["url"]), b"vn_5.png")

    async def test_a_turn_the_node_calls_an_event_keeps_todays_path(self):
        self.comfy.moment = "event"
        await self.turn(reply("sitting"))
        self.assertEqual(len(self.comfy.makes()), 2)  # room, the node's own event picture
        self.assertEqual((await self.last())["layer"], "full")
        self.assertNotIn("posed", self.chat_data())

    async def test_only_the_main_character_is_drawn_in_a_pose(self):
        await self.turn(reply("standing", others="; pose Kai=sitting"))
        self.assertEqual((len(self.comfy.makes()), (await self.last())["layer"]), (3, "sprite"))

    async def test_a_failed_posed_picture_falls_back_to_the_sprite_and_is_not_retried_for_600_seconds(self):
        clock = [1000.0]
        posed = lambda: sum(b.get("vn", {}).get("moment") == "event" for b in self.bodies())  # noqa: E731
        with unittest.mock.patch.object(proxy, "_now", lambda: clock[0]), self.assertLogs("proxy", level="WARNING"):
            self.comfy.fail_makes = [None, None, proxy.ComfyError(500, "boom")]
            await self.turn(reply("sitting"))
            self.assertEqual((posed(), (await self.last())["layer"]), (1, "sprite"))
            self.assertNotRegex(self.bodies()[3]["idea"], WORDS)  # the sprite's own request has no pose
            clock[0] += 599
            await self.turn(reply("sitting"), n=2)
            self.assertEqual((posed(), (await self.last())["layer"]), (1, "sprite"))
            clock[0] += 2
            await self.turn(reply("sitting"), n=3)
            self.assertEqual((posed(), (await self.last())["layer"]), (2, "full"))


class TestSwitchAndInstruction(PoseBase):
    async def test_the_instruction_asks_for_poses_and_gives_the_current_ones(self):
        await self.turn(reply("sitting"))
        self.assertIn(state.POSE_INSTRUCTION, self.asked())
        await self.turn(reply("sitting"), n=2)
        self.assertIn("pose Sana=sitting", self.asked())

    async def test_poses_are_kept_in_the_story_scene_state(self):
        await self.turn(reply("sitting"))
        (scene,) = self.chat_data()["story"]["scenes"]
        self.assertEqual(scene["state_end"]["poses"], {"Sana": "sitting"})

    async def test_the_switch_is_posted_stored_and_checked(self):
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "posed_pictures": False})
        self.assertEqual((r.status, await r.json()), (200, {"mode": "vn", "posed_pictures": False}))
        r = await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "posed_pictures": "yes"})
        self.assertEqual(r.status, 400)
        self.assertEqual((await r.json())["error"]["message"], "posed_pictures must be true or false")

    async def test_off_is_todays_behaviour(self):
        await self.client.post("/v1/scene/view", headers=FWD, json={"mode": "vn", "posed_pictures": False})
        await self.turn(reply("sitting"))
        self.assertNotIn(state.POSE_INSTRUCTION, self.asked())
        self.assertEqual((len(self.comfy.makes()), (await self.last())["layer"]), (3, "sprite"))
        await self.turn(reply("sitting"), n=2)
        self.assertNotIn("pose Sana", self.asked())
        self.assertTrue(all("moment" not in b.get("vn", {}) for b in self.bodies()))


class TestMissingTag(PoseBase):
    async def test_a_reply_without_the_tag_makes_the_next_request_ask_once(self):
        await self.turn(BODY)
        self.assertNotIn(state.MISSING, self.payloads[0]["messages"][-1]["content"])
        await self.turn(reply("standing"), n=2)
        self.assertIn(state.MISSING, self.asked())
        await self.turn(reply("standing"), n=3)
        self.assertNotIn(state.MISSING, self.asked())

    async def test_a_streamed_reply_without_the_tag_does_the_same(self):
        self.stream_pieces = [BODY]
        await self.turn(stream=True)
        await self.turn(n=2, stream=True)
        self.assertIn(state.MISSING, self.asked())

    async def test_chat_mode_never_asks(self):
        await self.vn("chat")
        await self.turn(BODY)
        await self.turn(BODY, n=2)
        self.assertNotIn(state.MISSING, self.asked())


class SlowComfy(LayerComfy):
    """Holds every writer call until the test lets it go."""

    def __init__(self, out):
        super().__init__(out)
        self.hold, self.reached = None, asyncio.Event()

    async def __call__(self, method, path, body=None):
        if self.hold and method == "POST" and path.endswith("/writer/make"):
            self.reached.set()
            await self.hold.wait()
        return await super().__call__(method, path, body)


class OldNode(LayerComfy):
    """A ComfyUI not restarted since vn.moment came: it ignores that item, and its talk answer lacks takes_moment."""

    async def __call__(self, method, path, body=None):
        if body and "moment" in body.get("vn", {}):
            body = {**body, "vn": {k: v for k, v in body["vn"].items() if k != "moment"}}
        answer = await super().__call__(method, path, body)
        answer.pop("takes_moment", None)
        return answer


class TestNodeNotRestarted(PoseBase):
    comfy_class = OldNode

    async def test_the_sprite_shows_the_right_clothes_and_the_screen_says_restart(self):
        with self.assertLogs("proxy", level="WARNING") as logs:
            await self.turn(reply("sitting", outfit="white t-shirt"))
        self.assertIn(proxy.RESTART_COMFY, "\n".join(logs.output))
        j = await self.last()
        self.assertEqual((j["state"], j["layer"], j["reason"]), ("ok", "sprite", proxy.RESTART_COMFY))
        self.assertIn("white t-shirt", self.bodies()[-1]["idea"])
        self.assertEqual(len(self.comfy.makes()), 3)  # room, talk check, sprite: no standing portrait painted for nothing
        self.assertNotIn("posed", self.chat_data())

    async def test_standing_never_asks_for_a_restart(self):
        await self.turn(reply("standing"))
        self.assertEqual((await self.last())["reason"], "")

    async def test_after_the_restart_the_next_turn_paints_the_pose_even_when_the_scene_is_the_same(self):
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn(reply("sitting", face="neutral"))
        self.comfy.__class__ = LayerComfy  # ComfyUI restarted, the bridge kept running
        await self.turn(reply("sitting", face="neutral", scene="same"), n=2)
        j = await self.last()
        self.assertEqual((j["state"], j["layer"], j["reason"]), ("ok", "full", ""))


class TestNewLookFlag(PoseBase):
    comfy_class = SlowComfy

    async def during(self, text, n, expect):
        """Start a turn that waits at the node, read /v1/scene/last meanwhile, let it finish."""
        self.comfy.hold, self.comfy.reached = asyncio.Event(), asyncio.Event()
        turn = asyncio.ensure_future(self.turn(text, n=n))
        await asyncio.wait_for(self.comfy.reached.wait(), 5)
        self.assertIs((await self.last())["new_look"], expect)
        self.comfy.hold.set()
        await turn
        self.comfy.hold = None

    async def test_a_new_pose_flags_a_new_look_until_the_picture_is_there(self):
        self.assertIs((await self.last())["new_look"], False)
        await self.turn(reply("standing"))
        await self.during(reply("sitting"), 2, True)
        self.assertIs((await self.last())["new_look"], False)
        self.assertEqual((await self.last())["layer"], "full")

    async def test_the_same_look_is_not_flagged(self):
        await self.turn(reply("standing"))
        await self.during(reply("standing"), 2, False)

    async def test_a_new_outfit_or_place_is_flagged(self):
        await self.turn(reply("standing"))
        await self.during(reply("standing", outfit="blue coat"), 2, True)
        await self.during(reply("standing", outfit="blue coat", place="Kitchen"), 3, True)

    async def test_a_failure_takes_the_flag_away_and_keeps_the_old_picture(self):
        await self.turn(reply("standing"))
        old = (await self.last())["url"]
        self.comfy.fail_makes = [proxy.ComfyError(500, "boom")] * 8
        with self.assertLogs("proxy", level="WARNING"):
            await self.turn(reply("kneeling"), n=2)
        j = await self.last()
        self.assertEqual((j["new_look"], j["state"], j["url"]), (False, "failed", old))
