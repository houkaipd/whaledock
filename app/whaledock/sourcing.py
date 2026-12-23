"""Search planning, candidate ranking and tag-exact candidate selection.

Wallhaven's API has one important quirk:

* `q=id:<tag_id>` is the only exact way to search a complete tag, especially
  multi-word tags like "black pantyhose".
* A single request can contain only one `id:` query. "Any tag" therefore means
  several requests whose results get merged; "all tags" is a phrase query
  followed by exact tag verification using wallpaper details.

This module keeps those rules out of the network client and UI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Iterable

from . import constants as C
from .config import Config, normalize_tag
from .api import ApiResponseError, WallhavenClient


@dataclass(frozen=True)
class EffectiveFilter:
    categories: tuple[str, ...]
    purity: tuple[str, ...]
    min_resolution: str
    ratio: str
    color: str
    sorting: str
    order: str
    top_range: str
    prefer_4k: bool
    prefer_landscape: bool
    using_tag_filter: bool

    @property
    def min_width(self) -> int:
        return int(self.min_resolution.split("x", 1)[0])

    @property
    def min_height(self) -> int:
        return int(self.min_resolution.split("x", 1)[1])


@dataclass
class SearchGroup:
    label: str
    q: str
    include_tags: list[str]
    requires_detail: bool = False


@dataclass
class CandidateChoice:
    item: dict[str, Any]
    detail: dict[str, Any] | None
    fallback_used: bool
    group_label: str
    q: str


@dataclass
class DiscoveryResult:
    items: list[dict[str, Any]]
    page: int
    has_more: bool
    group_labels: list[str]
    using_tag_filter: bool
    qs: list[str]


def effective_filter(config: Config) -> EffectiveFilter:
    """Pick the main filter or the relaxed tag-specific override."""
    tags_active = bool(config.include_tags)
    using_tag_filter = tags_active and config.tag_filter_override
    if using_tag_filter:
        return EffectiveFilter(
            categories=tuple(config.categories),
            purity=tuple(config.purity),
            min_resolution=config.tag_min_resolution,
            ratio=config.tag_ratio,
            color=config.color,
            sorting=config.sorting,
            order=config.order,
            top_range=config.top_range,
            prefer_4k=config.tag_prefer_4k,
            prefer_landscape=config.tag_prefer_landscape,
            using_tag_filter=True,
        )
    return EffectiveFilter(
        categories=tuple(config.categories),
        purity=tuple(config.purity),
        min_resolution=config.min_resolution,
        ratio=config.ratio,
        color=config.color,
        sorting=config.sorting,
        order=config.order,
        top_range=config.top_range,
        prefer_4k=config.prefer_4k,
        prefer_landscape=False,
        using_tag_filter=False,
    )


def build_search_groups(config: Config, tag_map: dict[str, int]) -> list[SearchGroup]:
    """Turn include/exclude tags into one or more Wallhaven queries.

    `tag_map` maps lower-case tag names to their Wallhaven tag id. Tags added
    from a wallpaper's detail page are learned automatically. A manually typed
    unknown tag falls back to a phrase query that is verified against details
    before download.
    """
    includes = [normalize_tag(t) for t in config.include_tags]
    excludes = [normalize_tag(t) for t in config.exclude_tags]
    groups: list[SearchGroup] = []
    if includes:
        if config.tag_match == "all" and len(includes) > 1:
            phrase_q = " ".join(_phrase_include(t) for t in includes)
            groups.append(
                SearchGroup(
                    label=" + ".join(includes),
                    q=phrase_q,
                    include_tags=list(includes),
                    requires_detail=True,
                )
            )
        else:
            for tag in includes:
                tag_id = tag_map.get(tag)
                if tag_id is not None:
                    groups.append(
                        SearchGroup(
                            label=tag,
                            q=f"id:{tag_id}",
                            include_tags=[tag],
                            requires_detail=False,
                        )
                    )
                else:
                    groups.append(
                        SearchGroup(
                            label=tag,
                            q=_phrase_include(tag),
                            include_tags=[tag],
                            requires_detail=True,
                        )
                    )
    else:
        # No positive tags: an un-tagged hot feed. Exclude-only gets a coarse
        # server-side minus filter; auto-fetch additionally verifies details.
        q = " ".join(_phrase_exclude(t) for t in excludes)
        groups.append(SearchGroup(label="全部", q=q, include_tags=[], requires_detail=False))
    return groups


def _phrase_include(tag: str) -> str:
    tag = tag.replace('"', " ").strip()
    return f'+"{tag}"'


def _phrase_exclude(tag: str) -> str:
    tag = tag.replace('"', " ").strip()
    return f'-"{tag}"'


def _bitmask(values: Iterable[str], order: tuple[str, ...]) -> str:
    chosen = set(values)
    return "".join("1" if key in chosen else "0" for key in order)


def build_search_params(
    eff: EffectiveFilter,
    *,
    sorting: str | None = None,
    order: str | None = None,
    top_range: str | None = None,
) -> dict[str, str]:
    sort = sorting or eff.sorting
    params: dict[str, str] = {
        "categories": _bitmask(eff.categories, C.CATEGORIES),
        "purity": _bitmask(eff.purity, C.PURITIES),
        "atleast": eff.min_resolution,
        "sorting": sort,
        "order": order or eff.order,
    }
    if eff.ratio:
        params["ratios"] = eff.ratio
    if eff.color:
        params["colors"] = eff.color
    if sort == "toplist":
        params["topRange"] = top_range or eff.top_range
    return params


def _parse_resolution(value: str) -> tuple[int, int]:
    match = re.search(r"(\d+)\s*[x×]\s*(\d+)", str(value or ""))
    if not match:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def _parse_ratio(value: str) -> float | None:
    if not value:
        return None
    match = re.fullmatch(r"\s*(\d+)\s*[x:]\s*(\d+)\s*", value)
    if not match:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    return a / b if b else None


def matches_basic_filter(item: dict[str, Any], eff: EffectiveFilter) -> bool:
    """Client-side sanity check mirroring the API filters (can't check color)."""
    if str(item.get("category") or "") not in eff.categories:
        return False
    if str(item.get("purity") or "") not in eff.purity:
        return False
    try:
        width = int(item.get("dimension_x") or 0)
        height = int(item.get("dimension_y") or 0)
    except (TypeError, ValueError):
        return False
    if width < eff.min_width or height < eff.min_height:
        return False
    wanted = _parse_ratio(eff.ratio)
    if wanted is not None:
        if height <= 0 or abs((width / height) - wanted) > 0.035 * wanted:
            return False
    return True


def candidate_priority(item: dict[str, Any], eff: EffectiveFilter) -> tuple[int, int]:
    """Smaller is better: preferred orientation, then 4K, preserving API order."""
    try:
        width = int(item.get("dimension_x") or 0)
        height = int(item.get("dimension_y") or 0)
    except (TypeError, ValueError):
        return (1, 1)
    orientation_penalty = 0
    if eff.prefer_landscape and width < height:
        orientation_penalty = 1
    quality_penalty = 0
    if eff.prefer_4k and not (width >= 3840 and height >= 2160):
        quality_penalty = 1
    return orientation_penalty, quality_penalty


def _interleave(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Round-robin across tag queries so one tag cannot starve another."""
    out: list[dict[str, Any]] = []
    max_len = max((len(g) for g in groups), default=0)
    for index in range(max_len):
        for group in groups:
            if index < len(group):
                out.append(group[index])
    return out


def _detail_tag_names(detail: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for tag in detail.get("tags") or []:
        if isinstance(tag, dict) and tag.get("name"):
            names.add(normalize_tag(str(tag["name"])))
    return names


def detail_passes_tag_rules(
    detail: dict[str, Any], config: Config, group: SearchGroup
) -> bool:
    names = _detail_tag_names(detail)
    if group.include_tags:
        if config.tag_match == "all":
            if any(normalize_tag(t) not in names for t in config.include_tags):
                return False
        else:
            if not any(normalize_tag(t) in names for t in group.include_tags):
                return False
    for excluded in config.exclude_tags:
        if normalize_tag(excluded) in names:
            return False
    return True


class CandidateFinder:
    """Find one unseen candidate that satisfies the active fetch rules."""

    def __init__(
        self,
        client: WallhavenClient,
        config: Config,
        tag_map: dict[str, int],
        seen_ids: set[str],
        *,
        max_scan_pages: int = 14,
        max_detail_checks: int = 16,
        min_unseen_per_group: int = 6,
    ):
        self.client = client
        self.config = config
        self.tag_map = tag_map
        self.seen_ids = seen_ids
        self.max_scan_pages = max_scan_pages
        self.max_detail_checks = max_detail_checks
        self.min_unseen_per_group = min_unseen_per_group

    def find(self) -> CandidateChoice | None:
        eff = effective_filter(self.config)
        groups = build_search_groups(self.config, self.tag_map)
        primary = self._attempt(eff, groups)
        if primary is not None:
            return primary

        # Hot / toplist pools are limited (the default "hot" pool has only a
        # few hundred items). If it has been exhausted, continue with newest
        # uploads so a 10-minute scheduler never silently dies.
        if self.config.fallback_latest and not (eff.sorting == "date_added" and eff.order == "desc"):
            fallback_eff = replace(eff, sorting="date_added", order="desc")
            fallback = self._attempt(fallback_eff, groups)
            if fallback is not None:
                fallback.fallback_used = True
                return fallback
        return None

    def _attempt(self, eff: EffectiveFilter, groups: list[SearchGroup]) -> CandidateChoice | None:
        gathered = self._gather(eff, groups)
        if not gathered:
            return None
        ranked: list[dict[str, Any]] = []
        for item in _interleave(gathered):
            child = dict(item)
            # Keep the exact candidate order, then stably prefer orientation/4K.
            ranked.append(child)
        ranked.sort(key=lambda it: candidate_priority(it, eff))

        detail_checks = 0
        for item in ranked:
            wallpaper_id = str(item.get("id") or "")
            if not wallpaper_id or wallpaper_id in self.seen_ids:
                continue
            if not matches_basic_filter(item, eff):
                continue
            group = groups[int(item.get("_group_index", 0))]
            need_detail = group.requires_detail or bool(self.config.exclude_tags)
            detail: dict[str, Any] | None = None
            if need_detail:
                if detail_checks >= self.max_detail_checks:
                    break
                try:
                    detail = self.client.wallpaper(wallpaper_id)
                except ApiResponseError as exc:
                    if exc.status == 404:
                        continue
                    raise
                detail_checks += 1
                if not detail_passes_tag_rules(detail, self.config, group):
                    continue
            return CandidateChoice(
                item=item,
                detail=detail,
                fallback_used=False,
                group_label=group.label,
                q=group.q,
            )
        return None

    def _gather(self, eff: EffectiveFilter, groups: list[SearchGroup]) -> list[list[dict[str, Any]]]:
        params = build_search_params(eff)
        collected: list[list[dict[str, Any]]] = []
        for group_index, group in enumerate(groups):
            group_items: list[dict[str, Any]] = []
            page = 1
            while page <= self.max_scan_pages:
                req = dict(params)
                if group.q:
                    req["q"] = group.q
                payload = self.client.search(req, page=page)
                data = payload.get("data") or []
                meta = payload.get("meta") or {}
                for rank, item in enumerate(data):
                    wallpaper_id = str(item.get("id") or "")
                    if not wallpaper_id or wallpaper_id in self.seen_ids:
                        continue
                    if not matches_basic_filter(item, eff):
                        continue
                    child = dict(item)
                    child["_group_index"] = group_index
                    child["_rank"] = rank
                    group_items.append(child)
                try:
                    last_page = int(meta.get("last_page") or 1)
                except (TypeError, ValueError):
                    last_page = 1
                if len(group_items) >= self.min_unseen_per_group:
                    break
                if page >= last_page or not data or page >= self.max_scan_pages:
                    break
                page += 1
            collected.append(group_items)
        return collected


def search_discovery(
    client: WallhavenClient,
    config: Config,
    tag_map: dict[str, int],
    page: int = 1,
) -> DiscoveryResult:
    """Raw candidates for the Discover gallery (does not download/rotate)."""
    eff = effective_filter(config)
    groups = build_search_groups(config, tag_map)
    per_group: list[list[dict[str, Any]]] = []
    has_more = False
    for group_index, group in enumerate(groups):
        req = build_search_params(eff)
        if group.q:
            req["q"] = group.q
        payload = client.search(req, page=page)
        data = payload.get("data") or []
        meta = payload.get("meta") or {}
        try:
            last_page = int(meta.get("last_page") or 1)
        except (TypeError, ValueError):
            last_page = 1
        if page < last_page:
            has_more = True
        group_items: list[dict[str, Any]] = []
        for rank, item in enumerate(data):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            child = dict(item)
            child["_group_index"] = group_index
            child["_group_label"] = group.label
            child["_rank"] = rank
            group_items.append(child)
        per_group.append(group_items)

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in _interleave(per_group):
        wid = str(item.get("id"))
        if wid in seen:
            continue
        seen.add(wid)
        merged.append(item)
    return DiscoveryResult(
        items=merged,
        page=page,
        has_more=has_more,
        group_labels=[g.label for g in groups],
        using_tag_filter=eff.using_tag_filter,
        qs=[g.q for g in groups],
    )


def group_preview_text(config: Config, tag_map: dict[str, int]) -> str:
    """Short, UI-friendly description of what the active tag queries mean."""
    groups = build_search_groups(config, tag_map)
    if not config.include_tags:
        if config.exclude_tags:
            return "无包含标签 · 排除：" + "、".join(config.exclude_tags)
        return "不启用标签（仅按筛选器抓取）"
    if config.tag_match == "all":
        return "必须同时包含：" + " + ".join(config.include_tags)
    return "任一匹配：" + " / ".join(config.include_tags)

