import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lore


def entry(keys, content="hello", **fields):
    raw = {"keys": keys if isinstance(keys, list) else ([keys] if keys is not None else []), "content": content}
    raw.update(fields)
    return raw


def activate(book, texts, count=None, log=None, *, char="Rin", user="Kai", budget_chars=10000, rng=None):
    if count is None:
        count = len(texts)
    if rng is None:
        rng = lambda: 0.0
    return lore.activate(book, texts, count, log, char=char, user=user, budget_chars=budget_chars, rng=rng)


class LoreTests(unittest.TestCase):
    def test_key_in_last_two_messages_fires(self):
        book = {"entries": [entry("dragon")]}
        result = activate(book, ["middle", "The dragon appears", "now"])
        self.assertEqual(result.used, ["0"])
        self.assertEqual(result.fired, ["0"])

    def test_key_older_than_scan_depth_does_not_fire(self):
        book = {"entries": [entry("dragon")]}
        result = activate(book, ["dragon", "middle", "now"])
        self.assertEqual(result.used, [])
        self.assertEqual(result.fired, [])

    def test_entry_scan_depth_overrides_book(self):
        book = {"scan_depth": 1, "entries": [entry("dragon", extensions={"scan_depth": 2})]}
        self.assertEqual(activate(book, ["old", "dragon", "now"]).used, ["0"])

    def test_disabled_never_fires(self):
        book = {"entries": [entry("dragon", enabled=False)]}
        self.assertEqual(activate(book, ["dragon"]).used, [])

    def test_constant_always_fires(self):
        book = {"entries": [entry(["absent"], constant=True)]}
        result = activate(book, ["nothing here"])
        self.assertEqual(result.used, ["0"])
        self.assertEqual(result.fired, ["0"])

    def test_whole_word_default(self):
        book = {"entries": [entry("Ann")]}
        self.assertEqual(activate(book, ["Annual report"]).used, [])
        self.assertEqual(activate(book, ["Ann, wait"]).used, ["0"])

    def test_key_with_space_is_substring(self):
        book = {"entries": [entry("red dragon")]}
        self.assertEqual(activate(book, ["a red dragonfly"]).used, ["0"])

    def test_case_sensitive_entry(self):
        book = {"entries": [entry("Dragon", case_sensitive=True)]}
        self.assertEqual(activate(book, ["dragon"]).used, [])
        self.assertEqual(activate(book, ["Dragon"]).used, ["0"])

    def test_regex_key_slash_form(self):
        book = {"entries": [entry("/dra(g|k)on/i")]}
        self.assertEqual(activate(book, ["DRAKON"]).used, ["0"])

    def test_use_regex_entry(self):
        book = {"entries": [entry("Ann", use_regex=True)]}
        self.assertEqual(activate(book, ["Annual report"]).used, [])
        self.assertEqual(activate(book, ["Ann, wait"]).used, ["0"])
        book = {"entries": [entry("/ann/i", use_regex=True)]}
        self.assertEqual(activate(book, ["ANN"]).used, ["0"])

    def test_invalid_regex_no_match(self):
        book = {"entries": [entry("/([/")]}
        self.assertEqual(activate(book, ["anything"]).used, [])

    def test_literal_special_chars(self):
        book = {"entries": [entry("Dr. Mira (Ret.)")]}
        self.assertEqual(activate(book, ["I met Dr. Mira (Ret.) today"]).used, ["0"])
        self.assertEqual(activate(book, ["Dr Mira Ret"]).used, [])

    def test_unicode_whole_word(self):
        book = {"entries": [entry("Zoë")]}
        self.assertEqual(activate(book, ["zoë's room"]).used, ["0"])

    def test_macros_in_keys_and_content(self):
        book = {"entries": [entry("{{CHAR}}'s sword", content="{{USER}} owns it")]}
        result = activate(book, ["rin's sword"], char="Rin", user="Kai")
        self.assertEqual(result.used, ["0"])
        self.assertEqual(result.after, ["Kai owns it"])

    def test_decorator_lines_stripped(self):
        book = {"entries": [entry("x", content="@@depth 2\n@@foo\nHello")]}
        self.assertEqual(activate(book, ["x"]).after, ["Hello"])

    def test_selective_logic_and_any(self):
        book = {"entries": [entry("alpha", selective=True, secondary_keys=["b1", "b2"], extensions={"selectiveLogic": 0})]}
        self.assertEqual(activate(book, ["alpha b1"]).used, ["0"])
        self.assertEqual(activate(book, ["alpha b1 b2"]).used, ["0"])
        self.assertEqual(activate(book, ["alpha"]).used, [])

    def test_selective_logic_not_all(self):
        book = {"entries": [entry("alpha", selective=True, secondary_keys=["b1", "b2"], extensions={"selectiveLogic": 1})]}
        self.assertEqual(activate(book, ["alpha b1"]).used, ["0"])
        self.assertEqual(activate(book, ["alpha b1 b2"]).used, [])

    def test_selective_logic_not_any(self):
        book = {"entries": [entry("alpha", selective=True, secondary_keys=["b1", "b2"], extensions={"selectiveLogic": 2})]}
        self.assertEqual(activate(book, ["alpha"]).used, ["0"])
        self.assertEqual(activate(book, ["alpha b2"]).used, [])

    def test_selective_logic_and_all(self):
        book = {"entries": [entry("alpha", selective=True, secondary_keys=["b1", "b2"], extensions={"selectiveLogic": 3})]}
        self.assertEqual(activate(book, ["alpha b1 b2"]).used, ["0"])
        self.assertEqual(activate(book, ["alpha b1"]).used, [])

    def test_secondary_ignored_when_not_selective(self):
        book = {"entries": [entry("alpha", secondary_keys=["beta"])]}
        self.assertEqual(activate(book, ["alpha"]).used, ["0"])

    def test_recursion_fires_linked_entry(self):
        book = {"entries": [entry("a", content="b"), entry("b", content="c")]}
        result = activate(book, ["a"])
        self.assertEqual(result.used, ["0", "1"])
        self.assertEqual(result.fired, ["0", "1"])

    def test_recursion_limit_3_steps(self):
        book = {"entries": [entry("a", content="b"), entry("b", content="c"), entry("c", content="d"), entry("d", content="e"), entry("e", content="f")]}
        result = activate(book, ["a"])
        self.assertEqual(result.used, ["0", "1", "2", "3"])
        self.assertEqual(result.fired, ["0", "1", "2", "3"])

    def test_recursion_off_by_book(self):
        book = {"recursive_scanning": False, "entries": [entry("a", content="b"), entry("b", content="c")]}
        result = activate(book, ["a"])
        self.assertEqual(result.used, ["0"])
        self.assertEqual(result.fired, ["0"])

    def test_exclude_recursion(self):
        book = {"entries": [entry("a", content="b"), entry("b", content="c", extensions={"exclude_recursion": True})]}
        self.assertEqual(activate(book, ["a"]).used, ["0"])

    def test_prevent_recursion(self):
        book = {"entries": [entry("a", content="b", extensions={"prevent_recursion": True}), entry("b", content="c")]}
        self.assertEqual(activate(book, ["a"]).used, ["0"])

    def test_sticky_keeps_entry(self):
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "sticky", "extensions": {"sticky": 2}}]}
        log = {"4": ["e1"]}
        self.assertEqual(activate(book, ["nothing"], count=6, log=log).used, ["e1"])
        self.assertEqual(activate(book, ["nothing"], count=8, log=log).used, [])

    def test_sticky_not_refreshed_and_not_logged(self):
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "sticky", "extensions": {"sticky": 2}}]}
        result = activate(book, ["dragon"], count=6, log={"4": ["e1"]})
        self.assertEqual(result.used, ["e1"])
        self.assertEqual(result.fired, [])

    def test_cooldown_after_sticky(self):
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "sticky", "extensions": {"sticky": 2, "cooldown": 2}}]}
        log = {"4": ["e1"]}
        self.assertEqual(activate(book, ["dragon"], count=8, log=log).used, [])
        self.assertEqual(activate(book, ["dragon"], count=10, log=log).used, ["e1"])

    def test_cooldown_without_sticky(self):
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "cool", "extensions": {"cooldown": 2}}]}
        log = {"4": ["e1"]}
        self.assertEqual(activate(book, ["dragon"], count=6, log=log).used, [])
        self.assertEqual(activate(book, ["dragon"], count=7, log=log).used, ["e1"])

    def test_delay_absolute_count(self):
        book = {"entries": [entry("dragon", extensions={"delay": 5})]}
        self.assertEqual(activate(book, ["dragon"], count=4).used, [])
        self.assertEqual(activate(book, ["dragon"], count=5).used, ["0"])

    def test_log_index_at_or_above_count_ignored(self):
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "sticky", "extensions": {"sticky": 5}}]}
        self.assertEqual(activate(book, ["nothing"], count=6, log={"6": ["e1"]}).used, [])

    def test_probability_roll_with_fake_rng(self):
        book = {"entries": [entry("dragon", extensions={"probability": 50})]}
        self.assertEqual(activate(book, ["dragon"], rng=lambda: 0.4).used, ["0"])
        self.assertEqual(activate(book, ["dragon"], rng=lambda: 0.6).used, [])

    def test_sticky_skips_roll(self):
        def boom():
            raise AssertionError("rng should not be called")
        book = {"entries": [{"id": "e1", "keys": ["dragon"], "content": "sticky", "extensions": {"sticky": 2, "probability": 0}}]}
        self.assertEqual(activate(book, ["nothing"], count=6, log={"4": ["e1"]}, rng=boom).used, ["e1"])

    def test_constant_rolls(self):
        book = {"entries": [entry("dragon", constant=True, extensions={"probability": 10})]}
        self.assertEqual(activate(book, ["dragon"], rng=lambda: 0.9).used, [])

    def test_budget_order_and_stop(self):
        book = {"entries": [
            {"id": "A", "keys": ["go"], "content": "a" * 10, "insertion_order": 10},
            {"id": "B", "keys": ["go"], "content": "b" * 20, "insertion_order": 5},
            {"id": "C", "keys": ["go"], "content": "c", "insertion_order": 1},
        ]}
        result = activate(book, ["go"], budget_chars=12)
        self.assertEqual(result.used, ["A"])
        self.assertEqual(result.fired, ["A"])
        self.assertEqual(result.left_out, 2)

    def test_book_token_budget_lowers_cap(self):
        book = {"token_budget": 2, "entries": [
            {"id": "A", "keys": ["go"], "content": "a" * 8, "insertion_order": 10},
            {"id": "B", "keys": ["go"], "content": "b", "insertion_order": 1},
        ]}
        result = activate(book, ["go"], budget_chars=100)
        self.assertEqual(result.used, ["A"])
        self.assertEqual(result.left_out, 1)

    def test_placement_before_after_sorted_by_order(self):
        book = {"entries": [
            {"id": "b2", "keys": ["go"], "content": "B2", "insertion_order": 5, "extensions": {"position": 0}},
            {"id": "b1", "keys": ["go"], "content": "B1", "insertion_order": 1, "extensions": {"position": 0}},
            {"id": "a2", "keys": ["go"], "content": "A2", "insertion_order": 10, "extensions": {"position": 1}},
            {"id": "a1", "keys": ["go"], "content": "A1", "insertion_order": 1, "extensions": {"position": 1}},
        ]}
        result = activate(book, ["go"])
        self.assertEqual(result.before, ["B1", "B2"])
        self.assertEqual(result.after, ["A1", "A2"])
        self.assertEqual(result.used, ["b2", "b1", "a2", "a1"])

    def test_depth_buckets(self):
        book = {"entries": [
            {"id": "d2b", "keys": [], "content": "D2 later", "constant": True, "insertion_order": 5, "extensions": {"position": 4, "depth": 2, "role": 0}},
            {"id": "d2a", "keys": [], "content": "D2 first", "constant": True, "insertion_order": 1, "extensions": {"position": 4, "depth": 2, "role": 0}},
            {"id": "d0u", "keys": [], "content": "D0 user", "constant": True, "insertion_order": 1, "extensions": {"position": 4, "depth": 0, "role": 1}},
        ]}
        self.assertEqual(activate(book, ["go"]).depth, [(2, "system", "D2 first\nD2 later"), (0, "user", "D0 user")])

    def test_fired_vs_used(self):
        book = {"entries": [
            {"id": "s", "keys": ["stickykey"], "content": "sticky", "extensions": {"sticky": 2}},
            {"id": "k", "keys": ["dragon"], "content": "keyword"},
        ]}
        result = activate(book, ["dragon"], count=6, log={"4": ["s"]})
        self.assertEqual(result.used, ["s", "k"])
        self.assertEqual(result.fired, ["k"])

    def test_bad_types_never_raise(self):
        books = [None, "x", {"entries": "x"}, {"entries": [5]}, {"entries": [{"keys": "abc", "content": "x", "extensions": {"sticky": "2", "probability": "50"}}]}]
        empty = lore.ActiveLore([], [], [], [], [], 0)
        for book in books:
            lore.book_view(book)
            self.assertEqual(lore.activate(book, ["abc"], 1, "junk", char="c", user="u", budget_chars=100), empty)
        self.assertEqual(lore.view(5, 0)["keys"], [])
        self.assertEqual(lore.record("junk", 1, []), {})
        view = lore.view({"keys": "abc", "content": "x", "extensions": {"sticky": "2", "probability": "50"}}, 0)
        self.assertEqual(view["keys"], [])
        self.assertEqual(view["sticky"], 0)
        self.assertEqual(view["probability"], 100)

    def test_record_drops_future_and_trims(self):
        log = {"2": ["a"], "8": ["b"], "x": ["c"]}
        original = copy.deepcopy(log)
        self.assertEqual(lore.record(log, 6, ["d"]), {"2": ["a"], "6": ["d"]})
        self.assertEqual(log, original)
        big = {str(i): [str(i)] for i in range(250)}
        big_original = copy.deepcopy(big)
        trimmed = lore.record(big, 300, [])
        self.assertEqual(len(trimmed), 200)
        self.assertEqual(set(trimmed), {str(i) for i in range(50, 250)})
        self.assertEqual(big, big_original)

    def test_view_defaults_and_ids(self):
        self.assertEqual(lore.view({}, 3)["id"], "3")
        self.assertEqual(lore.view({"id": 7}, 0)["id"], "7")
        self.assertEqual(lore.view({"id": True}, 0)["id"], "0")

    def test_apply_edit_keeps_unknown_fields(self):
        book = {"entries": [{"id": 0, "keys": ["a"], "content": "old", "custom": {"x": 1}, "extensions": {"foo": "bar", "unknownExt": 9}}]}
        result = lore.apply_edit(book, {"entries": [{"id": 0, "content": "new"}]})
        raw = result["entries"][0]
        self.assertEqual(raw["content"], "new")
        self.assertEqual(raw["custom"], {"x": 1})
        self.assertEqual(raw["extensions"]["foo"], "bar")
        self.assertEqual(raw["extensions"]["unknownExt"], 9)
        self.assertEqual(book["entries"][0]["content"], "old")

    def test_apply_edit_untouched_after_position_kept(self):
        book = {"entries": [{"id": "e", "keys": ["a"], "content": "old", "extensions": {"position": 2}}]}
        result = lore.apply_edit(book, {"entries": [{"id": "e", "position": "after"}]})
        self.assertEqual(result["entries"][0]["extensions"]["position"], 2)

    def test_apply_edit_new_and_deleted_entries_and_ids(self):
        book = {"entries": [
            {"id": 0, "keys": ["a"], "content": "old0"},
            {"id": 1, "keys": ["b"], "content": "old1"},
        ]}
        result = lore.apply_edit(book, {"entries": [
            {"id": "missing", "keys": ["n"], "content": "new"},
            {"id": 0, "content": "changed0"},
        ]})
        self.assertEqual([raw["content"] for raw in result["entries"]], ["new", "changed0"])
        self.assertEqual([raw["id"] for raw in result["entries"]], [2, 0])
        self.assertEqual([raw["content"] for raw in book["entries"]], ["old0", "old1"])

    def test_apply_edit_creates_book(self):
        edit = {"entries": [{"keys": ["x"], "content": "hi"}], "scan_depth": 3, "recursive": False}
        result = lore.apply_edit(None, edit)
        self.assertEqual(result["scan_depth"], 3)
        self.assertIs(result["recursive_scanning"], False)
        self.assertEqual(result["extensions"], {})
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["id"], 0)
        self.assertEqual(result["entries"][0]["content"], "hi")
        self.assertEqual(edit, {"entries": [{"keys": ["x"], "content": "hi"}], "scan_depth": 3, "recursive": False})

    def test_apply_edit_bad_body_raises(self):
        for edit in [None, "x", {}, {"entries": "x"}, {"entries": [5]}]:
            with self.assertRaises(lore.LoreError):
                lore.apply_edit({}, edit)

    def test_view_normalizes_fields(self):
        raw = {
            "id": 7,
            "name": "Name",
            "keys": ["a", 1, "b"],
            "content": "hi",
            "insertion_order": 5.5,
            "use_regex": True,
            "case_sensitive": "x",
            "extensions": {
                "position": 4, "depth": 2, "role": 2, "sticky": 3, "cooldown": 1,
                "delay": 2, "probability": 150, "useProbability": False,
                "case_sensitive": True, "match_whole_words": False, "selectiveLogic": 3,
                "scan_depth": 0, "exclude_recursion": True, "prevent_recursion": True,
            },
        }
        view = lore.view(raw, 0)
        self.assertEqual(view["id"], "7")
        self.assertEqual(view["label"], "Name")
        self.assertEqual(view["keys"], ["a", "b"])
        self.assertEqual(view["order"], 5.5)
        self.assertEqual(view["position"], "depth")
        self.assertEqual(view["role"], "assistant")
        self.assertEqual(view["sticky"], 3)
        self.assertEqual(view["cooldown"], 1)
        self.assertEqual(view["delay"], 2)
        self.assertEqual(view["probability"], 100)
        self.assertIs(view["use_probability"], False)
        self.assertIs(view["case_sensitive"], True)
        self.assertIs(view["whole_words"], False)
        self.assertIs(view["regex"], True)
        self.assertEqual(view["logic"], 3)
        self.assertEqual(view["scan_depth"], 0)
        self.assertIs(view["exclude_recursion"], True)
        self.assertIs(view["prevent_recursion"], True)

    def test_book_view_defaults_and_skips_bad_entries(self):
        self.assertEqual(lore.book_view(None), {"scan_depth": 2, "recursive": True, "token_budget": None, "entries": []})
        book = {"scan_depth": 0, "recursive_scanning": False, "token_budget": 0, "entries": [5, {"keys": ["x"]}]}
        result = lore.book_view(book)
        self.assertEqual(result["scan_depth"], 0)
        self.assertIs(result["recursive"], False)
        self.assertIsNone(result["token_budget"])
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["id"], "1")

    def test_apply_edit_writes_editor_fields(self):
        book = {"entries": [{"id": "e", "keys": ["old"], "content": "old", "extensions": {"custom": 1}}]}
        edit = {"entries": [{
            "id": "e", "keys": ["new", "k"], "secondary_keys": ["sec"], "logic": 2,
            "label": "Lbl", "content": "New", "enabled": False, "constant": True,
            "order": 7, "position": "depth", "depth": 2, "role": "user",
            "sticky": 3, "cooldown": 4, "delay": 5, "probability": 40,
            "case_sensitive": True, "whole_words": False,
            "exclude_recursion": True, "prevent_recursion": True,
        }]}
        result = lore.apply_edit(book, edit)
        raw = result["entries"][0]
        view = lore.view(raw, 0)
        self.assertEqual(raw["id"], "e")
        self.assertEqual(view["id"], "e")
        self.assertEqual(view["keys"], ["new", "k"])
        self.assertEqual(view["secondary_keys"], ["sec"])
        self.assertIs(raw["selective"], True)
        self.assertEqual(view["logic"], 2)
        self.assertEqual(view["label"], "Lbl")
        self.assertEqual(view["content"], "New")
        self.assertIs(view["enabled"], False)
        self.assertIs(view["constant"], True)
        self.assertEqual(view["order"], 7)
        self.assertEqual(view["position"], "depth")
        self.assertEqual(raw["position"], "after_char")
        self.assertEqual(raw["extensions"]["position"], 4)
        self.assertEqual(view["depth"], 2)
        self.assertEqual(view["role"], "user")
        self.assertEqual(view["sticky"], 3)
        self.assertEqual(view["cooldown"], 4)
        self.assertEqual(view["delay"], 5)
        self.assertEqual(view["probability"], 40)
        self.assertIs(raw["case_sensitive"], True)
        self.assertIs(raw["extensions"]["case_sensitive"], True)
        self.assertIs(view["whole_words"], False)
        self.assertIs(view["exclude_recursion"], True)
        self.assertIs(view["prevent_recursion"], True)
        self.assertEqual(raw["extensions"]["custom"], 1)

    def test_apply_edit_secondary_clears_selective(self):
        book = {"entries": [{"id": 0, "keys": ["a"], "secondary_keys": ["x"], "selective": True, "content": "c"}]}
        result = lore.apply_edit(book, {"entries": [{"id": 0, "secondary_keys": []}]})
        self.assertEqual(result["entries"][0]["secondary_keys"], [])
        self.assertIs(result["entries"][0]["selective"], False)

    def test_apply_edit_use_probability(self):
        book = {"entries": [{"id": 0, "keys": ["dragon"], "content": "x", "extensions": {"useProbability": False}}]}
        result = lore.apply_edit(book, {"entries": [{"id": 0, "probability": 10, "use_probability": True}]})
        raw = result["entries"][0]
        self.assertEqual(raw["extensions"]["probability"], 10)
        self.assertIs(raw["extensions"]["useProbability"], True)
        self.assertEqual(activate({"entries": [raw]}, ["dragon"], rng=lambda: 0.99).used, [])

    def test_apply_edit_default_book_fields_not_written(self):
        result = lore.apply_edit({"entries": [], "extensions": {}}, {"entries": [], "scan_depth": 2, "recursive": True})
        self.assertNotIn("scan_depth", result)
        self.assertNotIn("recursive_scanning", result)

    def test_apply_edit_nonfinite_order(self):
        book = {"entries": [{"id": 0, "keys": ["a"], "content": "c", "insertion_order": 0}]}
        result = lore.apply_edit(book, {"entries": [{"id": 0, "order": float("nan")}]})
        self.assertEqual(result["entries"][0]["insertion_order"], 0)
        json.dumps(result, allow_nan=False)
        self.assertEqual(lore.view({"insertion_order": float("inf")}, 0)["order"], 0)

    def test_fallback_ids_unique_across_book(self):
        book = {"entries": [
            {"id": 1, "keys": ["a"], "content": "one", "custom": 1},
            {"keys": ["b"], "content": "two", "custom": 2},
        ]}
        self.assertEqual([e["id"] for e in lore.book_view(book)["entries"]], ["1", "#1"])
        active = activate({"entries": [{**book["entries"][0], "constant": True}, {**book["entries"][1], "constant": True}]}, ["x"])
        self.assertEqual(active.used, ["1", "#1"])
        result = lore.apply_edit(book, {"entries": [{"id": "1"}, {"id": "#1"}]})
        self.assertEqual([raw["custom"] for raw in result["entries"]], [1, 2])

    def test_recursion_uses_sticky_content(self):
        book = {"entries": [
            {"id": "s", "keys": ["never"], "content": "magicword", "extensions": {"sticky": 2}},
            {"id": "k", "keys": ["magicword"], "content": "found"},
        ]}
        result = activate(book, ["nothing"], count=6, log={"4": ["s"]})
        self.assertEqual(result.used, ["s", "k"])
        self.assertEqual(result.fired, ["k"])

if __name__ == "__main__":
    unittest.main()
