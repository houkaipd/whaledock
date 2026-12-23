"""Pure local rotation selection rules (no Qt, no filesystem)."""

from __future__ import annotations

import random
from typing import Callable, Iterable

from . import constants as C
from .database import Wallpaper


def _pick_random(pool: list[Wallpaper], current_id: str | None, rng: random.Random) -> Wallpaper | None:
    if not pool:
        return None
    choices = pool
    if len(pool) > 1 and current_id:
        without_current = [w for w in pool if w.id != current_id]
        if without_current:
            choices = without_current
    return rng.choice(choices)


def pick_next(
    wallpapers: Iterable[Wallpaper],
    mode: str,
    current_id: str | None,
    rng: random.Random | None = None,
) -> Wallpaper | None:
    """Choose the next local wallpaper.

    `fresh` prefers never-shown wallpapers; callers normally perform a new
    fetch in fresh mode, but this makes an offline / fetch-off fallback useful.
    """
    items = list(wallpapers)
    if not items:
        return None
    rng = rng or random.Random()
    by_id = {w.id: w for w in items}
    current = by_id.get(current_id or "")
    mode = mode or "random"

    if mode == "fresh":
        unseen = [w for w in items if w.last_shown_at is None and w.id != current_id]
        if unseen:
            # Newest unseen first: matches "追新".
            return max(unseen, key=lambda w: (w.added_at, w.id))
        mode = "random"

    if mode == "random":
        return _pick_random(items, current_id, rng)

    if mode == "sequential":
        ordered = sorted(items, key=lambda w: (w.added_at, w.id))
        ids = [w.id for w in ordered]
        if current_id in ids:
            return ordered[(ids.index(current_id) + 1) % len(ordered)]
        return ordered[0]

    if mode == "category":
        by_category: dict[str, list[Wallpaper]] = {cat: [] for cat in C.CATEGORIES}
        for w in items:
            if w.category in by_category:
                by_category[w.category].append(w)
        current_category = current.category if current and current.category in by_category else None
        start = 0
        if current_category is not None:
            start = (list(C.CATEGORIES).index(current_category) + 1) % len(C.CATEGORIES)
        for offset in range(len(C.CATEGORIES)):
            category = C.CATEGORIES[(start + offset) % len(C.CATEGORIES)]
            pool = by_category.get(category) or []
            if not pool:
                continue
            # Least recently shown first (never-shown win), then oldest added.
            pool.sort(
                key=lambda w: (
                    w.last_shown_at is not None,
                    w.last_shown_at or 0.0,
                    w.added_at,
                    w.id,
                )
            )
            non_current = [w for w in pool if w.id != current_id]
            return non_current[0] if non_current else pool[0]
        return None

    if mode in {"favorites_random", "favorites_sequential"}:
        favorites = sorted((w for w in items if w.favorite), key=lambda w: (w.added_at, w.id))
        if not favorites:
            return None
        if mode == "favorites_random":
            return _pick_random(favorites, current_id, rng)
        ids = [w.id for w in favorites]
        if current_id in ids:
            return favorites[(ids.index(current_id) + 1) % len(favorites)]
        return favorites[0]

    # Unknown mode: stay safe with random.
    return _pick_random(items, current_id, rng)
