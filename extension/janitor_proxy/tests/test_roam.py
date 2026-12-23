"""Free roam areas: pure-Python places, links, repair, painter order, chat cap."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import roam


def raw_places(*places, name="Area", entrance=None):
    raw = {"name": name, "places": list(places)}
    if entrance is not None:
        raw["entrance"] = entrance
    return raw


class TestRoam(unittest.TestCase):
    def test_links_made_two_way(self):
        raw = raw_places(
            {"id": "a", "name": "A", "links": {"north": "b"}},
            {"id": "b", "name": "B"},
            {"id": "c", "name": "C"},
            entrance="a",
        )
        area = roam.repair_area("ar", raw, {})
        a = area["places"]["ar.a"]
        b = area["places"]["ar.b"]
        self.assertEqual(a["links"]["north"], "ar.b")
        self.assertEqual(b["links"]["south"], "ar.a")

    def test_conflicting_link_first_wins(self):
        raw = raw_places(
            {"id": "a", "name": "A", "links": {"north": "b"}},
            {"id": "b", "name": "B"},
            {"id": "c", "name": "C", "links": {"north": "b"}},
            entrance="a",
        )
        area = roam.repair_area("ar", raw, {})
        b = area["places"]["ar.b"]
        c = area["places"]["ar.c"]
        self.assertEqual(b["links"]["south"], "ar.a")
        self.assertNotEqual(c["links"].get("north"), "ar.b")

    def test_link_by_name_and_bad_links_dropped(self):
        raw = raw_places(
            {"id": "a", "name": "Hall", "links": {
                "north": "Kitchen",
                "sideways": "b",
                "east": "ghost",
                "west": "Hall",
            }},
            {"id": "b", "name": "Kitchen"},
            {"id": "c", "name": "Cellar"},
            entrance="a",
        )
        area = roam.repair_area("ar", raw, {})
        a = area["places"]["ar.hall"]
        b = area["places"]["ar.kitchen"]
        self.assertEqual(a["links"]["north"], "ar.kitchen")
        self.assertEqual(b["links"]["south"], "ar.hall")
        self.assertNotIn("sideways", a["links"])
        self.assertNotEqual(a["links"].get("east"), "ghost")
        self.assertNotIn("west", a["links"])

    def test_unreachable_place_linked_or_dropped(self):
        raw = raw_places(
            {"id": "e", "name": "Entry"},
            {"id": "a", "name": "Alone"},
            {"id": "b", "name": "Boxed", "links": {
                "north": "c", "east": "d", "south": "f", "west": "g"}},
            {"id": "c", "name": "C"},
            {"id": "d", "name": "D"},
            {"id": "f", "name": "F"},
            {"id": "g", "name": "G"},
            entrance="e",
        )
        area = roam.repair_area("ar", raw, {})
        places = area["places"]
        self.assertNotIn("ar.boxed", places)
        self.assertIn("ar.alone", places)
        self.assertEqual(len(places), 6)
        self.assertEqual(area["entrance"], "ar.entry")

    def test_number_ids_are_read(self):
        raw = {"places": [{"id": 1, "name": "A", "links": {"north": 2}}, {"id": 2, "name": "B"},
                          {"id": 3, "name": "C", "links": {"west": 2}}], "entrance": 3}
        area = roam.repair_area("ar", raw, {})
        self.assertEqual(area["places"]["ar.a"]["links"]["north"], "ar.b")
        self.assertEqual(area["places"]["ar.c"]["links"]["west"], "ar.b")
        self.assertEqual(area["entrance"], "ar.c")

    def test_cap_8_per_area(self):
        places = [{"id": f"p{i}", "name": f"P{i}"} for i in range(12)]
        area = roam.repair_area("ar", raw_places(*places, entrance="p0"), {})
        self.assertEqual(len(area["places"]), 8)

    def test_duplicate_names_and_ids_dropped(self):
        raw = raw_places(
            {"id": "a", "name": "Hall"},
            {"id": "a", "name": "Kitchen"},
            {"id": "b", "name": "Hall"},
            {"id": "c", "name": "hall"},
            {"id": "d", "name": "Garden"},
            {"id": "e", "name": "Bath"},
            entrance="a",
        )
        area = roam.repair_area("ar", raw, {})
        names = sorted(p["name"] for p in area["places"].values())
        self.assertEqual(names, ["Bath", "Garden", "Hall"])
        self.assertEqual(len(area["places"]), 3)

    def test_garbage_answer_gives_default_house(self):
        area = roam.write_area("ar", "context", {}, lambda prompt: "not json")
        self.assertEqual(len(area["places"]), 6)
        self.assertEqual(area["entrance"], "ar.hall")
        self.assertTrue(area["places"]["ar.hall"]["out"])
        self.assertFalse(area["places"]["ar.garden"]["out"])

    def test_ask_error_gives_default_house(self):
        def boom(prompt):
            raise RuntimeError("nope")
        with self.assertLogs("roam", level="WARNING") as logs:
            area = roam.write_area("ar", "context", {}, boom)
        self.assertTrue(any("layout unusable: default house" in line for line in logs.output), logs.output)
        self.assertEqual(len(area["places"]), 6)
        self.assertEqual(area["name"], "House")
        self.assertTrue(area["places"]["ar.hall"]["out"])

    def test_json_in_code_fence_is_read(self):
        answer = '```json\n{"name":"Cave","entrance":"a","places":[{"id":"a","name":"A"},{"id":"b","name":"B"},{"id":"c","name":"C"}]}\n```'
        area = roam.write_area("ar", "context", {}, lambda prompt: answer)
        self.assertEqual(area["name"], "Cave")
        self.assertEqual(len(area["places"]), 3)

    def test_known_place_keeps_name_and_picture(self):
        known = {
            roam.place_key("kitchen"): {"name": "Kitchen", "picture": "ready"},
            roam.place_key("bathroom"): {"name": "Bathroom", "picture": "bogus"},
        }
        raw = raw_places(
            {"id": "a", "name": "Kitchen"},
            {"id": "b", "name": "Bathroom"},
            {"id": "c", "name": "Garden"},
            entrance="a",
        )
        area = roam.repair_area("ar", raw, known)
        self.assertEqual(area["places"]["ar.kitchen"]["name"], "Kitchen")
        self.assertEqual(area["places"]["ar.kitchen"]["picture"], "ready")
        self.assertEqual(area["places"]["ar.bathroom"]["picture"], "none")
        house = roam.repair_area("ar", {}, known)
        self.assertEqual(house["places"]["ar.kitchen"]["picture"], "ready")

    def test_default_house_is_valid(self):
        area = roam.default_house("h")
        self.assertEqual(area["name"], "House")
        self.assertEqual(len(area["places"]), 6)
        places = area["places"]
        outs = [pid for pid, p in places.items() if p["out"]]
        self.assertEqual(outs, [area["entrance"]])
        self.assertEqual(area["entrance"], "h.hall")
        for pid, p in places.items():
            for d, target in p["links"].items():
                self.assertIn(d, roam.DIRS)
                self.assertIn(target, places)
                self.assertEqual(places[target]["links"].get(roam.OPPOSITE[d]), pid)
        seen = set()
        stack = [area["entrance"]]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(places[cur]["links"].values())
        self.assertEqual(seen, set(places))

    def test_travel_only_along_link(self):
        area = roam.default_house("h")
        self.assertEqual(roam.travel(area, "h.hall", "north"), "h.living-room")
        with self.assertRaises(ValueError):
            roam.travel(area, "h.hall", "down")
        with self.assertRaises(ValueError):
            roam.travel(area, "nope", "north")

    def test_painter_order_neighbours_first(self):
        area = roam.default_house("h")
        order = roam.painter_order({"h": area}, "h.hall", [])
        self.assertEqual(order, [
            "h.hall", "h.living-room", "h.kitchen",
            "h.bathroom", "h.bedroom", "h.garden",
        ])

    def test_painter_skips_ready_queued_failed(self):
        area = roam.default_house("h")
        area["places"]["h.living-room"]["picture"] = "ready"
        area["places"]["h.kitchen"]["picture"] = "queued"
        area["places"]["h.bedroom"]["picture"] = "failed"
        order = roam.painter_order({"h": area}, "h.hall", [])
        self.assertEqual(order, ["h.hall", "h.bathroom", "h.garden"])

    def test_explore_needs_here_plus_3(self):
        area = roam.default_house("h")
        area["places"]["h.hall"]["picture"] = "ready"
        area["places"]["h.kitchen"]["picture"] = "ready"
        area["places"]["h.bedroom"]["picture"] = "ready"
        self.assertFalse(roam.explore_ready(area, "h.hall"))
        area["places"]["h.garden"]["picture"] = "ready"
        self.assertTrue(roam.explore_ready(area, "h.hall"))
        self.assertFalse(roam.explore_ready(area, "nope"))

    def test_chat_cap_40(self):
        state = {}
        for i in range(5):
            aid = f"a{i}"
            area = {"id": aid, "name": aid, "entrance": f"{aid}.p0",
                    "places": {f"{aid}.p{j}": {"id": f"{aid}.p{j}"} for j in range(8)}}
            self.assertTrue(roam.add_area(state, area))
        extra = {"id": "extra", "name": "extra", "entrance": "extra.p0",
                 "places": {"extra.p0": {"id": "extra.p0"}}}
        self.assertFalse(roam.add_area(state, extra))
        self.assertEqual(len(state["areas"]), 5)
        replace = {"id": "a0", "name": "a0", "entrance": "a0.p0",
                   "places": {f"a0.p{j}": {"id": f"a0.p{j}"} for j in range(8)}}
        self.assertTrue(roam.add_area(state, replace))
        self.assertEqual(len(state["areas"]), 5)


    def test_part_of_day(self):
        self.assertEqual(roam.part_of_day("late night"), "night")
        self.assertEqual(roam.part_of_day("late at night"), "night")
        self.assertNotEqual(roam.part_of_day("late afternoon"), "night")
        self.assertNotEqual(roam.part_of_day("Late morning"), "night")
        self.assertEqual(roam.part_of_day("Evening"), "evening")
        self.assertEqual(roam.part_of_day("dawn"), "morning")
        self.assertEqual(roam.part_of_day("noon"), "day")
        self.assertEqual(roam.part_of_day(""), "day")
        self.assertEqual(roam.part_of_day(None), "day")

    def test_night_people_at_home(self):
        area = roam.default_house("a1")
        out = roam.who_is_where(["Mira", "Aya"], area, None, "night", [])
        self.assertEqual(set(out.values()), {"a1.bedroom"})

    def test_stays_put_within_part_of_day(self):
        area = roam.default_house("a1")
        people = ["Mira", "Aya", "Kai", "Leo", "Nia", "Rin"]
        a = roam.who_is_where(people, area, None, "morning", [])
        b = roam.who_is_where(people, area, None, "morning", [])
        self.assertEqual(a, b)
        c = roam.who_is_where(people, area, None, "afternoon", [])
        self.assertNotEqual(a, c)
        for pid in a.values():
            self.assertIn(pid, area["places"])

    def test_scene_people_with_you(self):
        area = roam.default_house("a1")
        out = roam.who_is_where(["Mira", "mira"], area, "a1.kitchen", "day", ["Mira"])
        self.assertEqual(out["Mira"], "a1.kitchen")
        self.assertNotIn("mira", out)
        out = roam.who_is_where([], area, None, "day", ["Mira"])
        self.assertEqual(out["Mira"], area["entrance"])

    def test_bang_chance_one_in_three(self):
        rng = random.Random(7)
        hits = sum(1 for _ in range(3000) if roam.pick_bang(["Mira", "Aya"], rng))
        rate = hits / 3000
        self.assertTrue(0.28 <= rate <= 0.39)
        self.assertIsNone(roam.pick_bang([], rng))

    def test_bang_line_cleaned(self):
        self.assertEqual(
            roam.bang_line("Mira", "Kitchen", lambda p: '{"line": "  \\"Oh, you found me!\\"\\nmore"}'),
            "Oh, you found me!",
        )
        self.assertEqual(roam.bang_line("Mira", "Kitchen", lambda p: "not json"), "")

        def boom(prompt):
            raise RuntimeError("nope")
        self.assertEqual(roam.bang_line("Mira", "Kitchen", boom), "")
        long = " ".join(["word"] * 100)
        answer = '{"line": "' + long + '"}'
        self.assertLessEqual(len(roam.bang_line("Mira", "Kitchen", lambda p: answer)), 160)
        with self.assertLogs("roam", level="WARNING") as logs:
            self.assertEqual(roam.bang_line("Mira", "Kitchen", lambda p: "not json"), "")
        self.assertTrue(any("bang_line: no JSON" in line for line in logs.output), logs.output)
        with self.assertLogs("roam", level="WARNING") as logs:
            self.assertEqual(roam.bang_line("Mira", "Kitchen", boom), "")
        self.assertTrue(any("RuntimeError" in line for line in logs.output), logs.output)


def _layout(*edges, entrance="a"):
    names = sorted({n for e in edges for n in (e[0], e[2])})
    places = [{"id": n, "name": n.upper(), "links": {}} for n in names]
    for src, direction, dst in edges:
        next(p for p in places if p["id"] == src)["links"][direction] = dst
    return json.dumps({"name": "House", "entrance": entrance, "places": places})


CHAIN4 = _layout(("a", "north", "b"), ("b", "north", "c"), ("c", "north", "d"))
HUB6 = _layout(("a", "north", "b"), ("a", "east", "c"), ("a", "west", "d"),
               ("b", "north", "e"), ("c", "up", "f"))


class TestLayoutQuality(unittest.TestCase):
    def test_prompt_asks_for_setting_sized_branching_layout(self):
        seen = []
        roam.write_area("ar", "Card: Rin lives in a house", {}, lambda p: seen.append(p) or HUB6)
        text = seen[0].lower()
        self.assertIn("house", text)
        self.assertIn("hub", text)
        self.assertIn("not a straight line", text)
        self.assertNotIn("rules: 3-8 places", text)

    def test_chain_is_retried_once_and_better_answer_kept(self):
        answers = iter([CHAIN4, HUB6])
        calls = []
        def ask(p):
            calls.append(p)
            return next(answers)
        area = roam.write_area("ar", "house", {}, ask)
        self.assertEqual(len(calls), 2)
        self.assertIn("straight line", calls[1].lower())
        self.assertEqual(len(area["places"]), 6)

    def test_too_small_is_retried_once(self):
        small = _layout(("a", "north", "b"), ("a", "east", "c"))
        calls = []
        area = roam.write_area("ar", "house", {}, lambda p: calls.append(p) or (small if len(calls) == 1 else HUB6))
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(area["places"]), 6)

    def test_good_layout_is_not_retried(self):
        calls = []
        roam.write_area("ar", "house", {}, lambda p: calls.append(p) or HUB6)
        self.assertEqual(len(calls), 1)

    def test_retry_never_goes_past_one(self):
        calls = []
        area = roam.write_area("ar", "house", {}, lambda p: calls.append(p) or CHAIN4)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(area["places"]), 4)

    def test_failed_retry_keeps_first_layout(self):
        calls = []
        def ask(p):
            calls.append(p)
            if len(calls) == 2:
                raise RuntimeError("down")
            return CHAIN4
        area = roam.write_area("ar", "house", {}, ask)
        self.assertEqual(len(area["places"]), 4)

    def test_garbage_or_error_first_answer_is_not_retried(self):
        calls = []
        roam.write_area("ar", "house", {}, lambda p: calls.append(p) or "not json")
        self.assertEqual(len(calls), 1)


def _with_exits(exits, names=("A", "B", "C", "D")):
    places = [{"id": n.lower(), "name": n, "links": {"north": names[(i + 1) % len(names)].lower()}}
              for i, n in enumerate(names)]
    return {"name": "House", "entrance": "a", "places": places, "exits": exits}


def _area(aid, count=4, exits=None, name=None):
    places = {f"{aid}.p{j}": roam._make_place(f"{aid}.p{j}", f"{aid} p{j}") for j in range(count)}
    places[f"{aid}.p0"]["out"] = True
    area = {"id": aid, "name": name or aid.upper(), "places": places, "entrance": f"{aid}.p0"}
    if exits is not None:
        area["exits"] = exits
    return area


class TestExits(unittest.TestCase):
    def test_exits_read_from_layout_max_3_deduped(self):
        raw = _with_exits([" Street ", "street", "House", "Park", 5, "Shop", "Beach"])
        area = roam.repair_area("ar", raw, {})
        self.assertEqual([e["name"] for e in area["exits"]], ["Street", "Park", "Shop"])
        self.assertTrue(all(e["to"] is None for e in area["exits"]))

    def test_exits_default_outside_when_missing_or_garbage(self):
        outside = [{"name": "Outside", "to": None}]
        for exits in (None, [], "Street", [1, None, "  "], ["House"], {"a": 1}):
            raw = _with_exits(exits)
            if exits is None:
                del raw["exits"]
            self.assertEqual(roam.repair_area("ar", raw, {})["exits"], outside, exits)
        self.assertEqual(roam.repair_area("ar", "junk", {})["exits"], outside)

    def test_default_house_has_outside_exit(self):
        self.assertEqual(roam.default_house("h")["exits"], [{"name": "Outside", "to": None}])

    def test_repair_drops_places_taken_elsewhere(self):
        raw = _with_exits(["Park"], names=("Street", "Shop", "Bench", "Fountain", "Kiosk"))
        raw["entrance"] = "street"
        area = roam.repair_area("a2", raw, {}, taken={roam.place_key("  SHOP "), roam.place_key("Street")})
        names = [p["name"] for p in area["places"].values()]
        self.assertEqual(names, ["Bench", "Fountain", "Kiosk"])
        self.assertEqual(area["places"][area["entrance"]]["name"], "Bench")

    def test_repair_drops_taken_but_keeps_a_usable_area(self):
        raw = _with_exits([], names=("Street", "Shop", "Bench", "Fountain", "Kiosk"))
        raw["entrance"] = "street"
        area = roam.repair_area("a2", raw, {}, taken={"shop"})
        self.assertEqual([p["name"] for p in area["places"].values()], ["Street", "Bench", "Fountain", "Kiosk"])
        self.assertEqual(area["places"][area["entrance"]]["name"], "Street")

    def test_max_places_argument_caps_area(self):
        raw = _with_exits([], names=tuple("ABCDEFG"))
        self.assertEqual(len(roam.repair_area("ar", raw, {}, max_places=4)["places"]), 4)
        self.assertEqual(len(roam.repair_area("ar", raw, {})["places"]), 7)

    def test_prompt_mentions_max_places_and_exits(self):
        seen = []
        roam.write_area("ar", "ctx", {}, lambda p: seen.append(p) or HUB6, max_places=5)
        text = seen[0]
        self.assertIn("3-5", text)
        self.assertNotIn("3-8", text)
        self.assertIn("exits", text)
        self.assertIn("up to 3", text)
        seen.clear()
        roam.write_area("ar", "ctx", {}, lambda p: seen.append(p) or HUB6)
        self.assertIn("3-8", seen[0])

    def test_write_area_passes_taken(self):
        raw = json.loads(HUB6)
        area = roam.write_area("a2", "ctx", {}, lambda p: json.dumps(raw), taken={"c"})
        self.assertNotIn("C", [p["name"] for p in area["places"].values()])

    def test_ensure_exits_adds_default_to_old_area(self):
        old = _area("a1")
        roam.ensure_exits(old)
        self.assertEqual(old["exits"], [{"name": "Outside", "to": None}])
        kept = _area("a2", exits=[{"name": "Street", "to": "a3"}])
        roam.ensure_exits(kept)
        self.assertEqual(kept["exits"], [{"name": "Street", "to": "a3"}])
        bad = _area("a4", exits="x")
        roam.ensure_exits(bad)
        self.assertEqual(bad["exits"], [{"name": "Outside", "to": None}])

    def test_places_left_and_next_area_id(self):
        st = {"areas": {}}
        self.assertEqual(roam.places_left(st), 40)
        self.assertEqual(roam.next_area_id(st), "a1")
        st["areas"] = {"a1": _area("a1", 6), "a4": _area("a4", 5)}
        self.assertEqual(roam.places_left(st), 29)
        self.assertEqual(roam.next_area_id(st), "a5")
        self.assertEqual(roam.places_left({}), 40)
        self.assertEqual(roam.next_area_id({"areas": {"x": {}}}), "a1")

    def test_add_exit_area_links_both_ways(self):
        st = {"areas": {"a1": _area("a1", 6, exits=[{"name": "Street", "to": None}], name="House")}}
        new = _area("a2", 5, exits=[{"name": "Park", "to": None}], name="Main Street")
        self.assertTrue(roam.add_exit_area(st, "a1", 0, new))
        self.assertEqual(st["areas"]["a1"]["exits"], [{"name": "Main Street", "to": "a2"}])
        self.assertEqual(st["areas"]["a2"]["exits"],
                         [{"name": "House", "to": "a1"}, {"name": "Park", "to": None}])
        self.assertEqual(st["areas"]["a2"]["entrance"], "a2.p0")

    def test_add_exit_area_keeps_three_and_no_duplicate_back_link(self):
        st = {"areas": {"a1": _area("a1", 4, exits=[{"name": "Street", "to": None}], name="House")}}
        new = _area("a2", 4, exits=[{"name": "house", "to": None}, {"name": "B", "to": None},
                                    {"name": "C", "to": None}], name="Street")
        self.assertTrue(roam.add_exit_area(st, "a1", 0, new))
        self.assertEqual([e["name"] for e in st["areas"]["a2"]["exits"]], ["House", "B", "C"])
        new = _area("a3", 4, exits=[{"name": "X", "to": None}, {"name": "Y", "to": None},
                                    {"name": "Z", "to": None}], name="Park")
        st["areas"]["a2"]["exits"][1]["to"] = None
        self.assertTrue(roam.add_exit_area(st, "a2", 1, new))
        self.assertEqual([e["name"] for e in st["areas"]["a3"]["exits"]], ["Street", "X", "Y"])

    def test_add_exit_area_refused_over_40(self):
        st = {"areas": {"a1": _area("a1", 8, exits=[{"name": "Street", "to": None}])}}
        for i in range(2, 6):
            st["areas"][f"a{i}"] = _area(f"a{i}", 8, exits=[])
        before = json.loads(json.dumps(st))
        self.assertFalse(roam.add_exit_area(st, "a1", 0, _area("a6", 1)))
        self.assertEqual(st, before)
        st["areas"]["a5"]["places"].pop("a5.p7")
        self.assertFalse(roam.add_exit_area(st, "a1", 0, _area("a6", 2)))
        self.assertTrue(roam.add_exit_area(st, "a1", 0, _area("a6", 1)))

    def test_add_exit_area_bad_origin_or_index(self):
        st = {"areas": {"a1": _area("a1", 4, exits=[{"name": "Street", "to": None}])}}
        before = json.loads(json.dumps(st))
        self.assertFalse(roam.add_exit_area(st, "nope", 0, _area("a2")))
        self.assertFalse(roam.add_exit_area(st, "a1", 1, _area("a2")))
        self.assertFalse(roam.add_exit_area(st, "a1", -1, _area("a2")))
        self.assertEqual(st, before)

    def test_exit_state_each_value(self):
        a1 = _area("a1", 6, exits=[{"name": "Street", "to": None}])
        st = {"areas": {"a1": a1}}
        ex = a1["exits"][0]
        self.assertEqual(roam.exit_state(st, a1, ex, False, False), "new")
        self.assertEqual(roam.exit_state(st, a1, ex, True, False), "writing")
        self.assertEqual(roam.exit_state(st, a1, ex, False, True), "failed")
        full = {"areas": {"a1": a1, **{f"a{i}": _area(f"a{i}", 8) for i in range(2, 6)}}}
        self.assertEqual(roam.places_left(full), 40 - 6 - 32)
        self.assertEqual(roam.exit_state(full, a1, ex, False, False), "full")
        self.assertEqual(roam.exit_state(full, a1, ex, True, False), "writing")
        a2 = _area("a2", 4, exits=[{"name": "House", "to": "a1"}])
        a1["exits"][0]["to"] = "a2"
        st["areas"]["a2"] = a2
        self.assertEqual(roam.exit_state(st, a1, ex, False, False), "painting")
        a2["places"]["a2.p0"]["picture"] = "queued"
        self.assertEqual(roam.exit_state(st, a1, ex, False, False), "painting")
        a2["places"]["a2.p0"]["picture"] = "ready"
        self.assertEqual(roam.exit_state(st, a1, ex, False, False), "ready")
        ex["to"] = "gone"
        self.assertEqual(roam.exit_state(st, a1, ex, False, False), "new")

    def test_full_beats_stale_failed(self):
        a1 = _area("a1", 6, exits=[{"name": "Street", "to": None}])
        full = {"areas": {"a1": a1, **{f"a{i}": _area(f"a{i}", 8) for i in range(2, 6)}}}
        self.assertEqual(roam.exit_state(full, a1, a1["exits"][0], False, True), "full")

    def test_painter_order_first_goes_first_and_skips_painted(self):
        house = roam.default_house("h")
        other = _area("a2", 3)
        areas = {"h": house, "a2": other}
        self.assertEqual(roam.painter_order(areas, "h.hall", set(), "a2.p0")[:2], ["a2.p0", "h.hall"])
        other["places"]["a2.p0"]["picture"] = "ready"
        self.assertEqual(roam.painter_order(areas, "h.hall", set(), "a2.p0")[0], "h.hall")
        self.assertEqual(roam.painter_order(areas, "h.hall", set(), "nope")[0], "h.hall")
        self.assertEqual(roam.painter_order(areas, "h.hall", set())[0], "h.hall")


class TestWeakRetryLimits(unittest.TestCase):
    SMALL = json.dumps({"name": "Cave", "entrance": "a", "places": [
        {"id": "a", "name": "A", "links": {"north": "b"}}, {"id": "b", "name": "B", "links": {"north": "c"}},
        {"id": "c", "name": "C"}]})

    def test_no_retry_when_area_cannot_be_good(self):
        calls = []
        roam.write_area("ar", "ctx", {}, lambda p: calls.append(p) or self.SMALL, max_places=4)
        self.assertEqual(len(calls), 1)

    def test_small_town_asks_the_model_once(self):
        calls = []
        area = roam.write_town("a1", "ctx", ["A", "B", "C", "D"], {}, lambda p: calls.append(p) or self.SMALL)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(area["places"]), 4)


class TestWriteTown(unittest.TestCase):
    NAMES = ["Cafe", "Park", "Library", "Beach", "Shop"]

    def test_chain_ids_unique_for_non_latin_and_clashing_names(self):
        names = ["日本", "中文", "Cafe!", "Cafe?"]
        area = roam.write_town("a1", "ctx", names, {}, lambda prompt: "not json")
        self.assertEqual([p["name"] for p in area["places"].values()], names)
        self.assertEqual(len(area["places"]), 4)
        self.assertEqual(roam._walk(area["places"], area["entrance"]), set(area["places"]))

    def answer(self, *places, entrance="a"):
        text = json.dumps({"name": "Town", "entrance": entrance, "places": list(places)})
        return lambda prompt: text

    def names(self, area):
        return [p["name"] for p in area["places"].values()]

    def assert_two_way_and_reachable(self, area):
        places = area["places"]
        for pid, p in places.items():
            for d, t in p["links"].items():
                self.assertEqual(places[t]["links"].get(roam.OPPOSITE[d]), pid)
        self.assertEqual(roam._walk(places, area["entrance"]), set(places))

    def test_town_area_only_world_places(self):
        ask = self.answer(
            {"id": "a", "name": "Cafe", "links": {"east": "b", "south": "e"}},
            {"id": "b", "name": "Park", "links": {"east": "c"}},
            {"id": "c", "name": "Dragon Cave", "links": {"east": "d"}},
            {"id": "d", "name": "Library", "links": {}},
            {"id": "e", "name": "Beach", "links": {}})
        area = roam.write_town("a1", "ctx", self.NAMES, {}, ask)
        self.assertEqual(sorted(self.names(area)), sorted(self.NAMES))  # the missing Shop is added, the cave is gone
        self.assertEqual(area["exits"], [])
        self.assert_two_way_and_reachable(area)

    def test_town_area_chain_when_model_fails(self):
        area = roam.write_town("a1", "ctx", self.NAMES, {}, lambda prompt: "not json")
        self.assertEqual(self.names(area), self.NAMES)
        self.assertEqual(area["entrance"], "a1.cafe")
        self.assertTrue(area["places"]["a1.cafe"]["out"])
        self.assertEqual(area["places"]["a1.cafe"]["links"], {"east": "a1.park"})
        self.assertEqual(area["exits"], [])
        self.assert_two_way_and_reachable(area)

    def test_town_area_chain_when_model_raises(self):
        def boom(prompt):
            raise RuntimeError("down")
        area = roam.write_town("a1", "ctx", self.NAMES, {}, boom)
        self.assertEqual(self.names(area), self.NAMES)

    def test_town_area_caps_at_8(self):
        names = [f"Place {i}" for i in range(10)]
        area = roam.write_town("a1", "ctx", names, {}, lambda prompt: "not json")
        self.assertEqual(self.names(area), names[:8])

    def test_town_area_keeps_world_names_and_pictures(self):
        known = {roam.place_key("cafe"): {"name": "Cafe", "picture": "ready"}}
        ask = self.answer(
            {"id": "a", "name": " cafe ", "links": {"east": "b"}},
            {"id": "b", "name": "PARK", "links": {"east": "c"}},
            {"id": "c", "name": "Library", "links": {}})
        area = roam.write_town("a1", "ctx", ["Cafe", "Park", "Library"], known, ask)
        by_name = {p["name"]: p for p in area["places"].values()}
        self.assertEqual(sorted(by_name), ["Cafe", "Library", "Park"])
        self.assertEqual(by_name["Cafe"]["picture"], "ready")

    def test_town_area_small_world_is_a_chain(self):
        area = roam.write_town("a1", "ctx", ["Cafe", "Park"], {}, lambda prompt: "not json")
        self.assertEqual(self.names(area), ["Cafe", "Park"])
        self.assert_two_way_and_reachable(area)

    def test_town_area_blank_and_double_names_ignored(self):
        area = roam.write_town("a1", "ctx", ["Cafe", " ", "cafe", "Park", "Library", "Beach"], {}, lambda prompt: "not json")
        self.assertEqual(self.names(area), ["Cafe", "Park", "Library", "Beach"])


if __name__ == "__main__":
    unittest.main()
