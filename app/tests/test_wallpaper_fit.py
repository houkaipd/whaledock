from __future__ import annotations

import pytest

from whaledock.win_utils import WALLPAPER_STYLE_REGISTRY, resolve_wallpaper_fit

SCREEN = (2560, 1440)


@pytest.mark.parametrize(
    ("mode", "image", "expected"),
    [
        # Explicit manual modes always win.
        ("fit", (900, 1600), "fit"),
        ("center", (3840, 2160), "center"),
        ("tile", (3840, 2160), "tile"),
        # Auto never stretches or crops-to-fill.
        ("auto", (3840, 2160), "fit"),  # 16:9 matches the screen
        ("auto", (4000, 2480), "fit"),  # different ratio -> full image, bars
        ("auto", (1000, 1400), "center"),  # portrait that fits: original centered
        ("auto", (1200, 1600), "fit"),  # portrait taller than screen: fit, don't crop
        ("auto", (1440, 2560), "fit"),  # tall portrait: fit instead of cropping
        ("auto", (1920, 1080), "fit"),  # 1080p is exactly 3/4: fit rather than tile
        ("auto", (1600, 900), "tile"),  # clearly small landscape -> tile
        ("auto", (500, 500), "tile"),  # tiny square -> tile
        ("auto", None, "fit"),
    ],
)
def test_resolve_wallpaper_fit(mode, image, expected):
    assert resolve_wallpaper_fit(mode, image, SCREEN) == expected


def test_unknown_mode_falls_back_to_auto():
    assert resolve_wallpaper_fit("stretch", (3840, 2160), SCREEN) == "fit"
    assert resolve_wallpaper_fit("fill", (3840, 2160), SCREEN) == "fit"


def test_registry_values_cover_only_supported_modes():
    assert set(WALLPAPER_STYLE_REGISTRY) == {"fit", "center", "tile"}
    assert WALLPAPER_STYLE_REGISTRY["fit"] == ("6", "0")
    assert WALLPAPER_STYLE_REGISTRY["center"] == ("0", "0")
    assert WALLPAPER_STYLE_REGISTRY["tile"] == ("0", "1")
