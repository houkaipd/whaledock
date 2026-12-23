from __future__ import annotations

from copy import deepcopy

from whaledock.config import Config
from whaledock import constants as C
from whaledock.sourcing import (
    CandidateFinder,
    build_search_groups,
    build_search_params,
    candidate_priority,
    detail_passes_tag_rules,
    effective_filter,
    matches_basic_filter,
    search_discovery,
)


TAG_MAP = {"black pantyhose": 53281, "pantyhose": 1070}
TEST_TAGS = ["black pantyhose", "pantyhose"]


def cfg(**overrides):
    return Config.from_mapping({**C.DEFAULT_CONFIG, "include_tags": list(TEST_TAGS), **overrides})


def item(wid, w=3840, h=2160, category="general", purity="sfw"):
    return {
        "id": wid,
        "url": f"https://wallhaven.cc/w/{wid}",
        "short_url": f"https://whvn.cc/{wid}",
        "category": category,
        "purity": purity,
        "dimension_x": w,
        "dimension_y": h,
        "resolution": f"{w}x{h}",
        "file_size": 1000,
        "file_type": "image/jpeg",
        "path": f"https://w.wallhaven.cc/full/xx/wallhaven-{wid}.jpg",
        "colors": [],
        "views": 1,
        "favorites": 2,
        "created_at": "2026-01-01 00:00:00",
        "thumbs": {"large": f"https://th.wallhaven.cc/lg/xx/{wid}.jpg"},
    }


def make_page(items, last_page=1, page=1):
    return {
        "data": items,
        "meta": {"current_page": page, "last_page": last_page, "per_page": 24, "total": len(items)},
    }


def detail(wid, names):
    return {
        "id": wid,
        "tags": [{"id": i + 1, "name": n} for i, n in enumerate(names)],
        "uploader": {"username": "tester"},
        "views": 10,
        "favorites": 2,
    }


class FakeClient:
    def __init__(self, search_map=None, details=None):
        self.search_map = search_map or {}
        self.details = details or {}
        self.search_calls = []
        self.detail_calls = []

    def search(self, params, page=1, seed=None):
        self.search_calls.append(dict(params, page=page))
        key = (params.get("q", ""), page, params.get("sorting"), params.get("order"))
        result = self.search_map.get(key)
        if result is None:
            result = self.search_map.get((params.get("q", ""), page))
        if result is None:
            return make_page([], last_page=1, page=page)
        if isinstance(result, list):
            return make_page(result, last_page=1, page=page)
        return deepcopy(result)

    def wallpaper(self, wid):
        self.detail_calls.append(wid)
        if wid not in self.details:
            raise AssertionError(f"unexpected detail call {wid}")
        return deepcopy(self.details[wid])


def test_effective_filter_two_modes():
    main = effective_filter(cfg(include_tags=[]))
    assert main.using_tag_filter is False
    assert main.min_resolution == "2560x1440"
    assert main.ratio == "16x9"
    assert main.prefer_landscape is False

    tag = effective_filter(cfg())
    assert tag.using_tag_filter is True
    assert tag.min_resolution == "1920x1080"
    assert tag.ratio == ""
    assert tag.prefer_landscape is True
    assert tag.prefer_4k is True
    # Categories/purity/sorting are inherited from the main filter.
    assert tag.categories == ("general", "anime")
    assert tag.purity == ("sfw", "sketchy")
    assert tag.sorting == "hot"

    overridden = effective_filter(cfg(tag_filter_override=False))
    assert overridden.using_tag_filter is False
    assert overridden.min_resolution == "2560x1440"
    assert overridden.ratio == "16x9"


def test_group_building_for_any_uses_exact_tag_ids():
    groups = build_search_groups(cfg(), TAG_MAP)
    assert [g.q for g in groups] == ["id:53281", "id:1070"]
    assert [g.include_tags for g in groups] == [["black pantyhose"], ["pantyhose"]]
    assert all(not g.requires_detail for g in groups)


def test_unknown_tag_uses_phrase_and_requires_detail():
    groups = build_search_groups(cfg(include_tags=["new tag"], tag_match="any"), {})
    assert groups[0].q == '+"new tag"'
    assert groups[0].requires_detail is True


def test_all_mode_is_phrase_plus_detail_verification():
    groups = build_search_groups(cfg(tag_match="all"), TAG_MAP)
    assert len(groups) == 1
    assert groups[0].q == '+"black pantyhose" +"pantyhose"'
    assert groups[0].include_tags == ["black pantyhose", "pantyhose"]
    assert groups[0].requires_detail is True


def test_no_tags_is_one_unfiltered_group_and_exclude_only_adds_minus():
    groups = build_search_groups(cfg(include_tags=[]), TAG_MAP)
    assert len(groups) == 1 and groups[0].q == ""
    groups = build_search_groups(cfg(include_tags=[], exclude_tags=["text"]), TAG_MAP)
    assert groups[0].q == '-"text"'


def test_search_params_bitmasks_and_sorting():
    eff = effective_filter(cfg(include_tags=[]))
    params = build_search_params(eff)
    assert params["categories"] == "110"
    assert params["purity"] == "110"
    assert params["atleast"] == "2560x1440"
    assert params["ratios"] == "16x9"
    assert params["sorting"] == "hot"
    assert params["order"] == "desc"
    assert "topRange" not in params
    assert "colors" not in params
    top = build_search_params(
        effective_filter(cfg(include_tags=[], sorting="toplist", top_range="1M", color="cc0000"))
    )
    assert top["sorting"] == "toplist"
    assert top["topRange"] == "1M"
    assert top["colors"] == "cc0000"

    tag_eff = effective_filter(cfg())
    tag_params = build_search_params(tag_eff)
    assert tag_params["atleast"] == "1920x1080"
    assert "ratios" not in tag_params


def test_basic_filter_and_priority():
    eff = effective_filter(cfg())
    assert matches_basic_filter(item("a", 1920, 1080, category="anime"), eff)
    assert not matches_basic_filter(item("a", 1280, 720), eff)
    assert not matches_basic_filter(item("a", 1920, 1080, category="people"), eff)
    assert not matches_basic_filter(item("a", 1920, 1080, purity="nsfw"), eff)
    # portrait is acceptable in tag mode, but ranked below landscape.
    portrait = item("p", 2160, 3840)
    landscape = item("l", 1920, 1080)
    assert matches_basic_filter(portrait, eff)
    assert candidate_priority(landscape, eff) < candidate_priority(portrait, eff)
    hd = item("h", 1920, 1080)
    uhd = item("u", 3840, 2160)
    assert candidate_priority(uhd, eff) < candidate_priority(hd, eff)

    main = effective_filter(cfg(include_tags=[]))
    vertical = item("v", 3840, 6000)
    assert not matches_basic_filter(vertical, main)  # 16:9 ratio check


def test_candidate_finder_prefers_landscape_4k_and_interleaves_groups():
    tag_eff = effective_filter(cfg())
    p1 = item("p1", 2160, 3840)  # vertical 4K
    p2 = item("p2", 3840, 2160)  # landscape 4K
    p3 = item("p3", 1920, 1080)  # landscape HD
    p4 = item("p4", 4096, 2304)  # landscape 4K
    client = FakeClient(
        {
            ("id:53281", 1): [p1, p2],
            ("id:1070", 1): [p3, p4],
        }
    )
    choice = CandidateFinder(client, cfg(), TAG_MAP, set()).find()
    assert choice is not None
    assert choice.item["id"] == "p2"  # landscape 4K from the first group wins
    assert choice.fallback_used is False
    assert all(c["atleast"] == "1920x1080" for c in client.search_calls)

    skipped = CandidateFinder(client, cfg(), TAG_MAP, {"p2"}).find()
    assert skipped is not None and skipped.item["id"] == "p4"


def test_fallback_latest_after_hot_is_exhausted():
    hot_empty = make_page([], last_page=1)
    latest = [item("newest", 3840, 2160)]
    # Default has two tag groups; both hot calls empty, both date_added calls return the same item.
    client = FakeClient(
        {
            ("id:53281", 1, "hot", "desc"): hot_empty,
            ("id:1070", 1, "hot", "desc"): hot_empty,
            ("id:53281", 1, "date_added", "desc"): latest,
            ("id:1070", 1, "date_added", "desc"): latest,
        }
    )
    choice = CandidateFinder(client, cfg(), TAG_MAP, set()).find()
    assert choice is not None
    assert choice.item["id"] == "newest"
    assert choice.fallback_used is True
    assert any(c["sorting"] == "date_added" for c in client.search_calls)


def test_all_mode_rejects_phrase_false_positive_using_detail():
    c = cfg(tag_match="all")
    p1 = item("p1", 3840, 2160)
    p2 = item("p2", 3840, 2160)
    details = {
        "p1": detail("p1", ["black hair", "pantyhose"]),
        "p2": detail("p2", ["black pantyhose", "pantyhose", "anime"]),
    }
    client = FakeClient({('+"black pantyhose" +"pantyhose"', 1): [p1, p2]}, details)
    choice = CandidateFinder(client, c, TAG_MAP, set()).find()
    assert choice is not None and choice.item["id"] == "p2"
    assert choice.detail is not None
    assert client.detail_calls == ["p1", "p2"]


def test_exclude_tags_are_verified_by_details():
    c = cfg(include_tags=["pantyhose"], exclude_tags=["black pantyhose"])
    p1 = item("p1", 3840, 2160)
    p2 = item("p2", 3840, 2160)
    details = {
        "p1": detail("p1", ["pantyhose", "black pantyhose"]),
        "p2": detail("p2", ["pantyhose"]),
    }
    client = FakeClient({("id:1070", 1): [p1, p2]}, details)
    choice = CandidateFinder(client, c, TAG_MAP, set()).find()
    assert choice is not None and choice.item["id"] == "p2"
    assert client.detail_calls == ["p1", "p2"]


def test_unknown_include_is_verified_by_detail_name():
    c = cfg(include_tags=["rare tag"])
    p1 = item("p1", 3840, 2160)
    p2 = item("p2", 3840, 2160)
    details = {"p1": detail("p1", ["rare tags"]), "p2": detail("p2", ["rare tag"])}
    client = FakeClient({('+"rare tag"', 1): [p1, p2]}, details)
    choice = CandidateFinder(client, c, {}, set()).find()
    assert choice is not None and choice.item["id"] == "p2"


def test_detail_tag_rules():
    group = build_search_groups(cfg(tag_match="all"), TAG_MAP)[0]
    d = detail("x", ["black pantyhose", "pantyhose"])
    assert detail_passes_tag_rules(d, cfg(tag_match="all"), group)
    assert not detail_passes_tag_rules(detail("y", ["pantyhose"]), cfg(tag_match="all"), group)
    group_any = build_search_groups(cfg(tag_match="any"), TAG_MAP)[0]
    assert detail_passes_tag_rules(detail("z", ["black pantyhose"]), cfg(), group_any)
    assert not detail_passes_tag_rules(detail("z", ["pantyhose", "text"]), cfg(exclude_tags=["text"]), group_any)


def test_discovery_merges_groups_and_dedupes():
    a = item("a", 1920, 1080)
    b = item("b", 1920, 1080)
    c = item("c", 1920, 1080)
    client = FakeClient(
        {
            ("id:53281", 1): [a, c],
            ("id:1070", 1): [b, c],
        }
    )
    result = search_discovery(client, cfg(), TAG_MAP, page=1)
    assert [x["id"] for x in result.items] == ["a", "b", "c"]
    assert result.has_more is False
    assert result.using_tag_filter is True
    assert result.qs == ["id:53281", "id:1070"]
