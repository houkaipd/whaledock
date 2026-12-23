from __future__ import annotations

from whaledock.database import Wallpaper
from whaledock.recommendations import recommend_tags


def wp(wid, names):
    return Wallpaper(
        id=wid,
        filename=f"{wid}.jpg",
        category="anime",
        purity="sfw",
        resolution="3840x2160",
        width=3840,
        height=2160,
        tags=[{"name": n} for n in names],
    )


def test_recommend_tags_counts_once_per_wallpaper_and_sorts():
    items = [
        wp("a", ["anime", "pantyhose", "pantyhose"]),
        wp("b", ["anime", "black pantyhose"]),
        wp("c", ["anime", "landscape"]),
        wp("d", ["pantyhose", "landscape"]),
    ]
    recs = recommend_tags(items, limit=10)
    assert recs[0] == ("anime", 3)
    assert dict(recs)["pantyhose"] == 2
    assert dict(recs)["landscape"] == 2
    assert dict(recs)["black pantyhose"] == 1
    # Equal counts sort alphabetically by tag name.
    assert recs[1:3] == [("landscape", 2), ("pantyhose", 2)]
    assert recs[3] == ("black pantyhose", 1)


def test_recommend_tags_filters_active_and_limit():
    items = [wp("a", ["anime", "pantyhose", "dark"]), wp("b", ["anime", "dark", "sky"])]
    recs = recommend_tags(
        items,
        include_tags=["anime"],
        exclude_tags=["pantyhose"],
        limit=2,
    )
    assert [name for name, _ in recs] == ["dark", "sky"]
    assert all(count > 0 for _, count in recs)


def test_recommend_tags_empty_library():
    assert recommend_tags([], limit=10) == []
