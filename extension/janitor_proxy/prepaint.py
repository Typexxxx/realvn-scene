"""Painting ahead: what a reply's "next place" / "next outfit" words are worth painting before it happens. No I/O."""
from typing import Callable

import roam
import state
from story import plain


def wanted(cur: dict | None, st: dict | None, room_ready: Callable[[str], bool],
           sprite_ready: Callable[[str], bool]) -> list[tuple[str, str]]:
    """Up to one ("room", place) and then one ("sprite", outfit). cur: the scene state, st: the reply's story items."""
    out: list[tuple[str, str]] = []
    place, outfit = (st or {}).get("next_place"), (st or {}).get("next_outfit")
    here = plain((cur or {}).get("place") or "")
    if place and not (here and (roam.place_key(plain(place)) == roam.place_key(here) or state.same_place(plain(place), here))) \
            and not room_ready(place):
        out.append(("room", place))
    if outfit and not sprite_ready(outfit):
        out.append(("sprite", outfit))
    return out
