"""Persistent, validated settings for WhaleDock."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import constants as C


class ConfigError(ValueError):
    """Raised when a settings value is not usable."""


def normalize_tag(tag: str) -> str:
    """Normalize one tag name without changing its internal spaces."""
    return " ".join(str(tag or "").strip().split()).lower()


def normalize_tags(tags: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags or []:
        tag = normalize_tag(raw)
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


@dataclass
class Config:
    version: int = 1
    categories: list[str] = field(default_factory=lambda: ["general", "anime"])
    purity: list[str] = field(default_factory=lambda: ["sfw", "sketchy"])
    min_resolution: str = "2560x1440"
    ratio: str = "16x9"
    color: str = ""
    sorting: str = "hot"
    order: str = "desc"
    top_range: str = "1M"
    prefer_4k: bool = True
    include_tags: list[str] = field(default_factory=lambda: list(C.DEFAULT_INCLUDE_TAGS))
    exclude_tags: list[str] = field(default_factory=list)
    tag_match: str = "any"
    tag_filter_override: bool = True
    tag_min_resolution: str = "1920x1080"
    tag_ratio: str = ""
    tag_prefer_4k: bool = True
    tag_prefer_landscape: bool = True
    fallback_latest: bool = True
    fetch_interval_min: int = 10
    rotate_interval_min: int = 10
    auto_fetch: bool = True
    auto_rotate: bool = True
    rotation_mode: str = "fresh"
    repo_dir: str = ""
    max_normal: int = 50
    launch_at_login: bool = False
    background_mode: str = "preset"
    background_preset: str = "midnight"
    background_wallpaper_id: str = ""
    background_dim: int = 60
    background_blur: int = 24
    wallpaper_fit: str = "auto"
    theme_accent: str = "teal"
    glass_mode: str = "neutral"
    interval_locked: bool = False

    def __post_init__(self) -> None:
        if not self.repo_dir:
            self.repo_dir = str(C.default_repo_dir())
        self.normalize()

    def normalize(self) -> None:
        """Coerce JSON-ish data into valid settings; raise ConfigError on bad values."""
        self.version = 1
        self.categories = _unique_in(self.categories, C.CATEGORIES, "categories")
        self.purity = _unique_in(self.purity, C.PURITIES, "purity")
        if not self.categories:
            raise ConfigError("至少保留一个图片分类。")
        if not self.purity:
            raise ConfigError("至少保留一个内容尺度。")

        valid_res = {v for v, _ in C.RESOLUTION_OPTIONS}
        if self.min_resolution not in valid_res:
            self.min_resolution = "2560x1440"
        if self.tag_min_resolution not in valid_res:
            self.tag_min_resolution = "1920x1080"
        valid_ratios = {v for v, _ in C.RATIO_OPTIONS}
        if self.ratio not in valid_ratios:
            self.ratio = "16x9"
        if self.tag_ratio not in valid_ratios:
            self.tag_ratio = ""
        valid_colors = {v for v, _ in C.COLOR_OPTIONS}
        if str(self.color or "").lower() not in valid_colors:
            self.color = ""
        else:
            self.color = str(self.color).lower()
        valid_sorts = {v for v, _ in C.SORT_OPTIONS}
        if self.sorting not in valid_sorts:
            self.sorting = "hot"
        if self.order not in {"asc", "desc"}:
            self.order = "desc"
        valid_ranges = {v for v, _ in C.TOP_RANGE_OPTIONS}
        if self.top_range not in valid_ranges:
            self.top_range = "1M"
        self.prefer_4k = bool(self.prefer_4k)

        self.include_tags = normalize_tags(self.include_tags)
        self.exclude_tags = normalize_tags(self.exclude_tags)
        # A tag cannot be both required and excluded.
        excluded = set(self.exclude_tags)
        self.include_tags = [t for t in self.include_tags if t not in excluded]
        if self.tag_match not in {"any", "all"}:
            self.tag_match = "any"
        self.tag_filter_override = bool(self.tag_filter_override)
        self.tag_prefer_4k = bool(self.tag_prefer_4k)
        self.tag_prefer_landscape = bool(self.tag_prefer_landscape)
        self.fallback_latest = bool(self.fallback_latest)

        self.fetch_interval_min = _int_in(self.fetch_interval_min, 1, 1440, 10)
        self.rotate_interval_min = _int_in(self.rotate_interval_min, 1, 1440, 10)
        self.auto_fetch = bool(self.auto_fetch)
        self.auto_rotate = bool(self.auto_rotate)
        if self.rotation_mode not in C.ROTATION_MODE_LABELS:
            self.rotation_mode = "fresh"
        self.max_normal = _int_in(self.max_normal, 1, 2000, 50)
        self.repo_dir = str(Path(os.path.expandvars(os.path.expanduser(str(self.repo_dir or "").strip()))))
        if not self.repo_dir:
            raise ConfigError("仓库目录不能为空。")
        self.launch_at_login = bool(self.launch_at_login)
        if self.background_mode not in {"preset", "wallpaper", "current"}:
            self.background_mode = "preset"
        if self.background_preset not in C.BACKGROUND_PRESET_IDS:
            self.background_preset = "midnight"
        self.background_wallpaper_id = str(self.background_wallpaper_id or "").strip()
        if self.background_mode == "wallpaper" and not self.background_wallpaper_id:
            self.background_mode = "preset"
        if self.background_dim not in range(
            C.BACKGROUND_DIM_RANGE[0], C.BACKGROUND_DIM_RANGE[1] + 1
        ):
            self.background_dim = 60
        if self.background_blur not in range(
            C.BACKGROUND_BLUR_RANGE[0], C.BACKGROUND_BLUR_RANGE[1] + 1
        ):
            self.background_blur = 24
        if self.wallpaper_fit not in C.WALLPAPER_FIT_LABELS:
            self.wallpaper_fit = "auto"
        if self.theme_accent not in C.THEME_ACCENT_KEYS:
            self.theme_accent = "teal"
        if self.glass_mode not in C.GLASS_MODE_KEYS:
            self.glass_mode = "neutral"
        self.interval_locked = bool(self.interval_locked)
        if self.interval_locked:
            self.rotate_interval_min = self.fetch_interval_min

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "Config":
        allowed = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in allowed}
        cfg = cls(**clean)
        cfg.normalize()
        return cfg

    def copy(self) -> "Config":
        return Config.from_mapping(copy.deepcopy(self.to_dict()))

    def summary_parts(self) -> list[str]:
        cats = [C.CATEGORY_LABELS[c] for c in C.CATEGORIES if c in self.categories]
        purs = [C.PURITY_LABELS[p] for p in C.PURITIES if p in self.purity]
        parts = [" + ".join(cats), " + ".join(purs)]
        if self.min_resolution:
            parts.append("≥" + self.min_resolution.replace("x", "×"))
        if self.ratio:
            parts.append(self.ratio.replace("x", ":"))
        return parts

    def active_repo(self) -> Path:
        return Path(self.repo_dir).expanduser()


def _unique_in(values: Any, allowed: tuple[str, ...], label: str) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        raise ConfigError(f"{label} 格式不对。")
    allowed_set = set(allowed)
    out: list[str] = []
    for value in values:
        value = str(value)
        if value not in allowed_set:
            raise ConfigError(f"{label} 中有不认识的值：{value}")
        if value not in out:
            out.append(value)
    return out


def _int_in(value: Any, lo: int, hi: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, number))


def config_path(directory: Path | None = None) -> Path:
    return (directory or C.data_dir()) / "config.json"


def load_config(directory: Path | None = None) -> Config:
    path = config_path(directory)
    raw: dict[str, Any] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # A broken config must not prevent the app from starting.
            raw = {}
    merged = dict(C.DEFAULT_CONFIG)
    merged["repo_dir"] = str(C.default_repo_dir())
    if isinstance(raw, dict):
        merged.update({k: v for k, v in raw.items() if k in C.DEFAULT_CONFIG})
    try:
        return Config.from_mapping(merged)
    except ConfigError:
        merged = dict(C.DEFAULT_CONFIG)
        merged["repo_dir"] = str(C.default_repo_dir())
        return Config.from_mapping(merged)


def save_config(config: Config, directory: Path | None = None) -> Path:
    directory = directory or C.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = config_path(directory)
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2)
    # Atomic replace so a crash cannot leave half-written settings.
    fd, tmp_name = tempfile.mkstemp(prefix="config-", suffix=".tmp", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
    return path
