from __future__ import annotations

import json

import pytest

from whaledock import constants as C
from whaledock.config import (
    Config,
    ConfigError,
    load_config,
    normalize_tag,
    normalize_tags,
    save_config,
)


def test_defaults_match_user_preferences(tmp_path):
    cfg = load_config(tmp_path)
    assert cfg.categories == ["general", "anime"]
    assert cfg.purity == ["sfw", "sketchy"]
    assert cfg.min_resolution == "2560x1440"
    assert cfg.ratio == "16x9"
    assert cfg.sorting == "hot"
    assert cfg.order == "desc"
    assert cfg.prefer_4k is True
    assert cfg.max_normal == 50
    assert cfg.fetch_interval_min == 10
    assert cfg.rotate_interval_min == 10
    assert cfg.rotation_mode == "fresh"
    assert cfg.include_tags == []
    assert cfg.tag_match == "any"
    assert cfg.tag_filter_override is True
    assert cfg.tag_min_resolution == "1920x1080"
    assert cfg.tag_ratio == ""
    assert cfg.tag_prefer_landscape is True
    assert cfg.fallback_latest is True
    assert cfg.background_mode == "preset"
    assert cfg.background_preset == "midnight"
    assert cfg.background_wallpaper_id == ""
    assert cfg.background_dim == 60
    assert cfg.background_blur == 24
    assert cfg.wallpaper_fit == "auto"
    assert cfg.theme_accent == "teal"
    assert cfg.glass_mode == "neutral"
    assert cfg.interval_locked is False


def test_save_load_roundtrip(tmp_path):
    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "repo_dir": str(tmp_path / "repo"),
            "categories": ["anime"],
            "purity": ["sfw"],
            "include_tags": ["Pantyhose", "  black   pantyhose ", "pantyhose"],
        }
    )
    save_config(cfg, tmp_path)
    raw = json.loads((tmp_path / "config.json").read_text("utf-8"))
    assert raw["include_tags"] == ["pantyhose", "black pantyhose"]
    loaded = load_config(tmp_path)
    assert loaded.categories == ["anime"]
    assert loaded.purity == ["sfw"]
    assert loaded.include_tags == ["pantyhose", "black pantyhose"]


def test_overlap_between_include_and_exclude_excludes_wins():
    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "include_tags": ["pantyhose", "black pantyhose"],
            "exclude_tags": ["Pantyhose"],
        }
    )
    assert cfg.include_tags == ["black pantyhose"]
    assert cfg.exclude_tags == ["pantyhose"]


def test_bad_config_raises_but_load_falls_back(tmp_path):
    with pytest.raises(ConfigError):
        Config.from_mapping({**C.DEFAULT_CONFIG, "categories": ["nope"]})
    (tmp_path / "config.json").write_text("{broken json", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.categories == ["general", "anime"]


def test_normalize_helpers():
    assert normalize_tag("  Black   Pantyhose  ") == "black pantyhose"
    assert normalize_tags(["A", "a", " ", "b"]) == ["a", "b"]


def test_invalid_values_are_sane_fallbacks():
    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "min_resolution": "999x1",
            "tag_min_resolution": "bad",
            "ratio": "nonsense",
            "tag_ratio": "bad",
            "sorting": "best",
            "rotation_mode": "unknown",
            "max_normal": 0,
            "fetch_interval_min": -5,
            "background_mode": "explode",
            "background_preset": "nope",
            "background_dim": 999,
            "background_blur": -3,
            "wallpaper_fit": "stretch",
            "theme_accent": "neon",
            "glass_mode": "lava",
        }
    )
    assert cfg.min_resolution == "2560x1440"
    assert cfg.tag_min_resolution == "1920x1080"
    assert cfg.ratio == "16x9"
    assert cfg.tag_ratio == ""
    assert cfg.sorting == "hot"
    assert cfg.rotation_mode == "fresh"
    assert cfg.max_normal >= 1
    assert cfg.fetch_interval_min >= 1
    assert cfg.background_mode == "preset"
    assert cfg.background_preset == "midnight"
    assert cfg.background_dim == 60
    assert cfg.background_blur == 24
    assert cfg.wallpaper_fit == "auto"
    assert cfg.theme_accent == "teal"
    assert cfg.glass_mode == "neutral"


def test_background_wallpaper_mode_requires_an_id():
    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "background_mode": "wallpaper",
            "background_wallpaper_id": "  ",
            "background_preset": "aurora",
        }
    )
    assert cfg.background_mode == "preset"
    assert cfg.background_preset == "aurora"

    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "background_mode": "wallpaper",
            "background_wallpaper_id": " abc123 ",
        }
    )
    assert cfg.background_mode == "wallpaper"
    assert cfg.background_wallpaper_id == "abc123"


def test_interval_lock_keeps_fetch_and_rotate_equal():
    cfg = Config.from_mapping(
        {
            **C.DEFAULT_CONFIG,
            "fetch_interval_min": 7,
            "rotate_interval_min": 15,
            "interval_locked": True,
        }
    )
    assert cfg.interval_locked is True
    assert cfg.fetch_interval_min == 7
    assert cfg.rotate_interval_min == 7
