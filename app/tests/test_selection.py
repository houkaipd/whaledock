from __future__ import annotations

import random

from whaledock import constants as C
from whaledock.database import Wallpaper
from whaledock.selection import pick_next


def wp(wid, category="general", favorite=False, added=0.0, shown=None):
    return Wallpaper(
        id=wid,
        filename=f"{wid}.jpg",
        category=category,
        purity="sfw",
        resolution="3840x2160",
        width=3840,
        height=2160,
        added_at=added,
        last_shown_at=shown,
        favorite=favorite,
    )


def names(seq):
    return [w.id for w in seq]


def test_empty_returns_none():
    assert pick_next([], "random", None) is None


def test_fresh_prefers_newest_unseen_not_current():
    items = [wp("a", added=1), wp("b", added=2), wp("c", added=3), wp("d", added=4, shown=100)]
    picked = pick_next(items, "fresh", "a")
    assert picked is not None and picked.id == "c"
    # if all seen, falls back to random without choosing current when alternatives exist
    seen_all = [wp("a", shown=1), wp("b", shown=2), wp("c", shown=3)]
    for seed in range(20):
        got = pick_next(seen_all, "fresh", "a", random.Random(seed))
        assert got is not None and got.id in {"b", "c"}


def test_random_never_immediately_repeats_when_possible():
    items = [wp("a"), wp("b"), wp("c")]
    for seed in range(30):
        got = pick_next(items, "random", "a", random.Random(seed))
        assert got is not None and got.id in {"b", "c"}
    only = [wp("a")]
    got = pick_next(only, "random", "a", random.Random(2))
    assert got is not None and got.id == "a"


def test_sequential_wraps_and_starts_from_first_when_current_missing():
    items = [wp("a", added=3), wp("b", added=1), wp("c", added=2)]
    assert pick_next(items, "sequential", "b").id == "c"
    assert pick_next(items, "sequential", "a").id == "b"
    assert pick_next(items, "sequential", None).id == "b"


def test_category_rotates_in_site_order_and_skips_empty():
    items = [
        wp("g1", "general", added=1, shown=100),
        wp("g2", "general", added=2, shown=None),
        wp("a1", "anime", added=3, shown=50),
        wp("a2", "anime", added=4, shown=60),
    ]
    # current is general => next category with art is anime; least-recently shown is a1
    assert pick_next(items, "category", "g1").id == "a1"
    # current is anime => next is people (empty) then general => g2 never shown
    assert pick_next(items, "category", "a1").id == "g2"
    # from None start at general => least recently shown
    assert pick_next(items, "category", None).id == "g2"
    # only one category present: keeps cycling inside it
    only_anime = [w for w in items if w.category == "anime"]
    assert pick_next(only_anime, "category", "a1").id == "a2"


def test_favorites_only_modes():
    items = [wp("a", favorite=True, added=1), wp("b", favorite=False, added=2), wp("c", favorite=True, added=3)]
    assert pick_next(items, "favorites_sequential", "a").id == "c"
    assert pick_next(items, "favorites_sequential", "c").id == "a"
    assert pick_next(items, "favorites_sequential", "b").id == "a"
    for seed in range(20):
        got = pick_next(items, "favorites_random", "a", random.Random(seed))
        assert got is not None and got.id == "c"
    no_favorites = [wp("x"), wp("y")]
    assert pick_next(no_favorites, "favorites_random", None) is None
    assert pick_next(no_favorites, "favorites_sequential", None) is None

