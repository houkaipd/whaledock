"""Suggest fetch tags from the local library's tag frequency."""

from __future__ import annotations

from collections import Counter
from typing import Iterable

from .config import normalize_tag
from .database import Wallpaper


def recommend_tags(
    wallpapers: Iterable[Wallpaper],
    include_tags: Iterable[str] = (),
    exclude_tags: Iterable[str] = (),
    *,
    limit: int = 18,
) -> list[tuple[str, int]]:
    """Return (tag, wallpaper_count) pairs sorted by frequency, then name.

    Each wallpaper contributes at most one count per tag, so duplicate tag
    entries in metadata can't inflate a recommendation. Already included or
    excluded tags are omitted.
    """
    counts: Counter[str] = Counter()
    for wp in wallpapers:
        names = {normalize_tag(n) for n in wp.tag_names if normalize_tag(n)}
        for name in names:
            counts[name] += 1
    included = {normalize_tag(t) for t in include_tags}
    excluded = {normalize_tag(t) for t in exclude_tags}
    candidates = [
        (name, count)
        for name, count in counts.items()
        if name not in included and name not in excluded and count > 0
    ]
    candidates.sort(key=lambda pair: (-pair[1], pair[0]))
    return candidates[: max(0, limit)]

