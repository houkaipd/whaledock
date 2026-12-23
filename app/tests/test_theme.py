from __future__ import annotations

import pytest

from whaledock import constants as C
from whaledock.ui import theme


@pytest.fixture(autouse=True)
def restore_theme():
    old_accent = theme.accent_key()
    old_glass = theme.glass_mode()
    old_bg = theme._theme_state["bg_rgb"]
    yield
    theme.configure_theme(old_accent, old_glass)
    theme.set_background_rgb(old_bg)
    theme._STYLESHEET_CACHE.clear()


def test_accent_palettes_cover_constant_keys():
    assert set(theme.ACCENT_PALETTES) == set(C.THEME_ACCENT_KEYS)
    assert set(theme.GLASS_MODE_LABELS) == set(C.GLASS_MODE_KEYS)


def test_configure_theme_changes_and_validates():
    assert theme.configure_theme("blue", "theme") is True
    assert theme.accent_key() == "blue" and theme.glass_mode() == "theme"
    assert theme.accent() == theme.ACCENT_PALETTES["blue"]["accent"]
    assert theme.configure_theme("blue", "theme") is False
    assert theme.configure_theme("not-a-color", "nope") is False
    assert theme.accent_key() == "blue" and theme.glass_mode() == "theme"


def test_stylesheet_recolours_for_accent():
    theme.configure_theme("blue", "neutral")
    sheet = theme.build_stylesheet()
    assert theme.ACCENT_PALETTES["blue"]["accent"] in sheet
    assert theme.ACCENT_PALETTES["teal"]["accent"] not in sheet
    theme.configure_theme("rose", "neutral")
    sheet = theme.build_stylesheet()
    assert theme.ACCENT_PALETTES["rose"]["accent"] in sheet
    assert theme.ACCENT_PALETTES["blue"]["accent"] not in sheet


def test_glass_modes_and_background_sampling():
    theme.configure_theme("amber", "neutral")
    neutral = theme.glass_base_rgb()
    assert neutral == theme._NEUTRAL_GLASS
    theme.configure_theme("amber", "theme")
    themed = theme.glass_base_rgb()
    assert themed != neutral
    assert max(themed) <= 62
    theme.set_background_rgb((150, 80, 60))
    theme.configure_theme("amber", "background")
    sampled = theme.glass_base_rgb()
    assert sampled != neutral and sampled != themed
    assert sampled[0] > sampled[2]  # warm background -> warmer glass
    assert max(sampled) <= 62


def test_glass_stylesheet_changes_with_mode():
    theme.configure_theme("blue", "neutral")
    neutral = theme.build_stylesheet()
    theme.configure_theme("blue", "theme")
    themed = theme.build_stylesheet()
    assert neutral != themed


def test_tooltip_follows_accent_and_glass():
    def tooltip_block(sheet: str) -> str:
        index = sheet.rfind("QToolTip {")
        return sheet[index:]

    theme.configure_theme("blue", "neutral")
    blue = tooltip_block(theme.build_stylesheet())
    assert "rgba(147, 213, 255" in blue
    theme.configure_theme("rose", "neutral")
    rose = tooltip_block(theme.build_stylesheet())
    assert blue != rose
    theme.configure_theme("blue", "theme")
    themed_glass = tooltip_block(theme.build_stylesheet())
    assert themed_glass != blue
