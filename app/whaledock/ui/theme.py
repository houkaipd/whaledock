"""Colour palette, application stylesheet and small UI helpers."""

from __future__ import annotations

import re

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QWidget

BG = "#0a0f13"
SIDEBAR = "#0c1217"
SURFACE = "#10181e"
CARD = "#131d24"
CARD_2 = "#17242c"
INPUT = "#0d151b"
BORDER = "#1e2d36"
BORDER_2 = "#2a3d48"
TEXT = "#eef5f7"
TEXT_SOFT = "#c7d4d9"
MUTED = "#98a9b1"
MUTED_2 = "#748690"
ACCENT = "#35cbbf"
ACCENT_BRIGHT = "#5ce3d6"
ACCENT_DIM = "#1a4a4b"
ACCENT_SOFT = "#123234"
ON_ACCENT = "#061415"
GREEN = "#6bd18e"
GREEN_DIM = "#1d3b2a"
GOLD = "#d1b458"
GOLD_DIM = "#3d3520"
RED = "#e2757a"
RED_DIM = "#41252a"
BLUE = "#72aee8"

# User-selectable accent palettes. The stylesheet is generated from these at
# runtime, so changing the accent immediately recolours every button, link,
# selection, focus ring and progress bar.
ACCENT_PALETTES = {
    "teal": {
        "label": "青绿",
        "accent": "#35cbbf",
        "accent_bright": "#5ce3d6",
        "accent_soft": "#123234",
        "accent_dim": "#1a4a4b",
        "on_accent": "#061415",
    },
    "blue": {
        "label": "海蓝",
        "accent": "#63b9f2",
        "accent_bright": "#93d5ff",
        "accent_soft": "#122a3b",
        "accent_dim": "#1b4560",
        "on_accent": "#06141f",
    },
    "violet": {
        "label": "紫罗兰",
        "accent": "#a98bfa",
        "accent_bright": "#c9b4ff",
        "accent_soft": "#261f3d",
        "accent_dim": "#403263",
        "on_accent": "#120c23",
    },
    "rose": {
        "label": "玫红",
        "accent": "#f07ba5",
        "accent_bright": "#ffa8c7",
        "accent_soft": "#381d2b",
        "accent_dim": "#592d41",
        "on_accent": "#230a14",
    },
    "amber": {
        "label": "琥珀",
        "accent": "#e9ae5d",
        "accent_bright": "#ffd08c",
        "accent_soft": "#372a17",
        "accent_dim": "#59431f",
        "on_accent": "#201405",
    },
    "graphite": {
        "label": "石墨灰",
        "accent": "#c3d0d8",
        "accent_bright": "#eff6fa",
        "accent_soft": "#242f37",
        "accent_dim": "#3c4a55",
        "on_accent": "#0a1116",
    },
}

GLASS_MODES = (
    ("neutral", "中性石墨", "玻璃保持中性石墨灰，不染主题色，最干净"),
    ("theme", "跟随主题色", "玻璃底色带一点当前强调色"),
    ("background", "跟随背景取色", "从当前背景的平均主色里取一点颜色"),
)
GLASS_MODE_LABELS = {key: label for key, label, _ in GLASS_MODES}
GLASS_MODE_DESCRIPTIONS = {key: desc for key, _, desc in GLASS_MODES}

_theme_state: dict[str, object] = {
    "accent": "teal",
    "glass": "neutral",
    "bg_rgb": (38, 56, 60),
}
_NEUTRAL_GLASS = (39, 46, 55)
_OLD_ACCENT = ACCENT_PALETTES["teal"]


def _clamp255(value: float) -> int:
    return max(0, min(255, int(round(value))))


def _hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    return tuple(_clamp255(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def configure_theme(accent_key: str | None = None, glass_mode: str | None = None) -> bool:
    """Update the active theme tokens; returns True if anything changed."""
    changed = False
    if accent_key is not None and accent_key in ACCENT_PALETTES:
        if _theme_state["accent"] != accent_key:
            _theme_state["accent"] = accent_key
            changed = True
    if glass_mode is not None and glass_mode in GLASS_MODE_LABELS:
        if _theme_state["glass"] != glass_mode:
            _theme_state["glass"] = glass_mode
            changed = True
    return changed


def set_background_rgb(rgb: tuple[int, int, int] | None) -> bool:
    """Record the background's average colour for '跟随背景取色' glass."""
    if not rgb:
        return False
    clean = tuple(_clamp255(int(c)) for c in rgb[:3])
    if clean == _theme_state["bg_rgb"]:
        return False
    _theme_state["bg_rgb"] = clean
    return True


def accent_key() -> str:
    return str(_theme_state["accent"])


def glass_mode() -> str:
    return str(_theme_state["glass"])


def accent_palette() -> dict[str, str]:
    return dict(ACCENT_PALETTES[accent_key()])


def accent() -> str:
    return accent_palette()["accent"]


def accent_bright() -> str:
    return accent_palette()["accent_bright"]


def accent_soft() -> str:
    return accent_palette()["accent_soft"]


def accent_dim() -> str:
    return accent_palette()["accent_dim"]


def on_accent() -> str:
    return accent_palette()["on_accent"]


def accent_rgb() -> tuple[int, int, int]:
    return _hex_rgb(accent())


def accent_bright_rgb() -> tuple[int, int, int]:
    return _hex_rgb(accent_bright())


def accent_pressed() -> str:
    return _rgb_hex(_mix_rgb(accent_rgb(), (0, 0, 0), 0.12))


def glass_base_rgb() -> tuple[int, int, int]:
    mode = glass_mode()
    if mode == "theme":
        base = _mix_rgb(_NEUTRAL_GLASS, accent_rgb(), 0.34)
    elif mode == "background":
        base = _mix_rgb(_NEUTRAL_GLASS, _theme_state["bg_rgb"], 0.46)  # type: ignore[arg-type]
    else:
        base = _NEUTRAL_GLASS
    # Keep the glass dark enough for light text even with bright/warm accents.
    peak = max(base)
    if peak > 62:
        scale = 62.0 / peak
        base = tuple(int(c * scale) for c in base)  # type: ignore[assignment]
    return base


def glass_shades() -> dict[str, tuple[int, int, int]]:
    """Ramped glass colours derived from the neutral base + tint source."""
    base = glass_base_rgb()
    hi = tuple(min(255, int(c * 1.52 + 14)) for c in base)
    mid = tuple(min(255, int(c * 1.06 + 3)) for c in base)
    lo = tuple(min(255, int(c * 0.82)) for c in base)
    deep = tuple(min(255, int(c * 0.59)) for c in base)
    edge = _mix_rgb(base, (222, 237, 246), 0.68)
    return {
        "hi": hi,  # type: ignore[dict-item]
        "mid": mid,  # type: ignore[dict-item]
        "lo": lo,  # type: ignore[dict-item]
        "deep": deep,  # type: ignore[dict-item]
        "edge": edge,
    }


def _tooltip_background() -> str:
    """Solid glass-tinted tooltip background (follows accent/glass settings)."""
    shades = glass_shades()
    return _rgb_hex(_mix_rgb(shades["deep"], _hex_rgb(BG), 0.30))


FONT_FAMILY = '"Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif'


def _apply_palette(app: QApplication) -> None:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(INPUT))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(CARD))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(_tooltip_background()))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(CARD))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(accent()))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(on_accent()))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED_2))
    pal.setColor(QPalette.ColorRole.Link, QColor(accent()))
    app.setPalette(pal)


def apply_theme(
    app: QApplication,
    *,
    accent_choice: str | None = None,
    glass_choice: str | None = None,
) -> None:
    if accent_choice is not None or glass_choice is not None:
        configure_theme(accent_choice, glass_choice)
    app.setStyle("Fusion")
    font = QFont("Microsoft YaHei UI", 10)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    app.setFont(font)
    _apply_palette(app)
    app.setStyleSheet(build_stylesheet())


def refresh_stylesheet(app: QApplication | None = None) -> None:
    """Re-apply the generated stylesheet after a theme/glass change."""
    target = app if app is not None else QApplication.instance()
    if target is None:
        return
    _apply_palette(target)  # type: ignore[arg-type]
    target.setStyleSheet(build_stylesheet())


STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    color: {TEXT};
    font-family: {FONT_FAMILY};
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background: {BG};
}}
QWidget#appRoot {{
    background: transparent;
}}
QWidget#sidebar {{
    background: transparent;
    border: none;
}}
QToolTip {{
    background: {CARD_2};
    color: {TEXT};
    border: 1px solid {BORDER_2};
    border-radius: 6px;
    padding: 6px 8px;
}}
QLabel {{
    background: transparent;
}}
QLabel#pageTitle {{
    font-size: 27px;
    font-weight: 700;
    color: #f3f8fa;
}}
QLabel#pageSubtitle {{
    font-size: 13px;
    color: #a6b7bf;
}}
QLabel#sectionTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#cardTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#muted {{
    color: {MUTED};
}}
QLabel#mutedSmall {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#accentText {{
    color: {ACCENT};
}}
QLabel#heroTitle {{
    font-size: 25px;
    font-weight: 700;
    color: #f7fbfc;
}}
QLabel#heroMeta {{
    font-size: 13px;
    color: #b8c6cc;
}}
QLabel#countdown {{
    font-size: 32px;
    font-weight: 700;
    color: {ACCENT_BRIGHT};
    letter-spacing: 1px;
}}
QLabel#emptyTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#emptyBody {{
    font-size: 13px;
    color: {MUTED};
}}
QLabel#brandName {{
    font-size: 22px;
    font-weight: 700;
    color: #f7fbfc;
    letter-spacing: 1px;
}}
QLabel#brandSub {{
    font-size: 11px;
    color: #93a5ae;
    letter-spacing: 0.4px;
}}
QLabel#consoleTitle {{
    font-size: 16px;
    font-weight: 700;
    color: #f6fbfc;
}}
QLabel#fieldLabel {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#tagChip {{
    background: {CARD_2};
    color: {TEXT_SOFT};
    border-radius: 8px;
    padding: 5px 9px;
    font-size: 12px;
}}
QFrame#card {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(62, 92, 104, 0.36),
        stop:0.07 rgba(28, 48, 58, 0.54),
        stop:0.55 rgba(16, 29, 37, 0.58),
        stop:1 rgba(10, 20, 27, 0.67));
    border: 1px solid rgba(190, 230, 237, 0.16);
    border-top: 1px solid rgba(255, 255, 255, 0.27);
    border-radius: 18px;
}}
QFrame#cardSoft {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(64, 91, 103, 0.30),
        stop:0.12 rgba(22, 40, 49, 0.46),
        stop:1 rgba(10, 20, 27, 0.57));
    border: 1px solid rgba(190, 230, 237, 0.13);
    border-top: 1px solid rgba(255, 255, 255, 0.20);
    border-radius: 14px;
}}
QFrame#consoleCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0.35,
        stop:0 rgba(38, 78, 81, 0.72),
        stop:0.38 rgba(22, 45, 54, 0.56),
        stop:0.72 rgba(16, 32, 41, 0.54),
        stop:1 rgba(34, 43, 62, 0.63));
    border: 1px solid rgba(128, 225, 218, 0.32);
    border-top: 1px solid rgba(232, 255, 252, 0.36);
    border-radius: 18px;
}}
QFrame#vDivider {{
    background: rgba(190, 235, 239, 0.16);
    border: none;
}}
QFrame#heroCard {{
    background: rgba(17, 28, 35, 0.70);
    border: 1px solid rgba(190, 230, 237, 0.20);
    border-radius: 20px;
}}
QFrame#statCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(64, 93, 105, 0.34),
        stop:0.12 rgba(26, 46, 56, 0.50),
        stop:1 rgba(11, 23, 30, 0.61));
    border: 1px solid rgba(190, 230, 237, 0.14);
    border-top: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 16px;
}}
QFrame#sidebarStatus {{
    background: rgba(14, 27, 34, 0.54);
    border: 1px solid rgba(190, 230, 237, 0.13);
    border-radius: 13px;
}}
QFrame#toast {{
    background: rgba(29, 48, 57, 0.97);
    border: 1px solid rgba(128, 173, 185, 0.60);
    border-radius: 11px;
}}
QFrame#toast[level="success"] {{
    background: #17352c;
    border: 1px solid #2c6652;
}}
QFrame#toast[level="error"] {{
    background: #3c2327;
    border: 1px solid #6a3940;
}}
QFrame#wallCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(64, 92, 104, 0.34),
        stop:0.08 rgba(25, 43, 53, 0.47),
        stop:1 rgba(11, 22, 29, 0.61));
    border: 1px solid rgba(190, 230, 237, 0.14);
    border-top: 1px solid rgba(255, 255, 255, 0.23);
    border-radius: 16px;
}}
QFrame#wallCard:hover {{
    border: 1px solid rgba(150, 215, 222, 0.46);
    border-top: 1px solid rgba(255, 255, 255, 0.34);
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(66, 95, 106, 0.52),
        stop:0.10 rgba(27, 47, 56, 0.68),
        stop:1 rgba(14, 27, 34, 0.80));
}}
QFrame#wallCard[selected="true"] {{
    border: 1px solid rgba(92, 227, 214, 0.86);
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(37, 82, 80, 0.64),
        stop:0.25 rgba(20, 53, 54, 0.68),
        stop:1 rgba(12, 30, 35, 0.78));
}}
QFrame#detailPanel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(64, 92, 104, 0.32),
        stop:0.06 rgba(26, 45, 55, 0.56),
        stop:1 rgba(10, 21, 28, 0.68));
    border: 1px solid rgba(190, 230, 237, 0.19);
    border-top: 1px solid rgba(255, 255, 255, 0.28);
    border-radius: 18px;
}}
QFrame#modeCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(52, 78, 89, 0.30),
        stop:0.15 rgba(22, 38, 47, 0.42),
        stop:1 rgba(10, 20, 27, 0.54));
    border: 1px solid rgba(190, 230, 237, 0.12);
    border-radius: 13px;
}}
QFrame#modeCard:hover {{
    border: 1px solid rgba(150, 215, 222, 0.38);
    background: rgba(24, 42, 51, 0.68);
}}
QFrame#modeCard[selected="true"] {{
    border: 1px solid rgba(92, 227, 214, 0.82);
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(29, 74, 72, 0.72),
        stop:1 rgba(15, 40, 42, 0.72));
}}

QPushButton {{
    border: none;
    background: transparent;
    color: {TEXT_SOFT};
    padding: 7px 11px;
    border-radius: 8px;
    text-align: left;
    font-size: 13px;
}}
QPushButton:hover {{
    background: rgba(255, 255, 255, 0.07);
    color: {TEXT};
}}
QPushButton:pressed {{
    background: rgba(255, 255, 255, 0.11);
}}
QPushButton:disabled {{
    color: {MUTED_2};
    background: transparent;
}}
QPushButton[variant="primary"] {{
    background: {ACCENT};
    color: {ON_ACCENT};
    font-weight: 700;
    padding: 10px 18px;
    border-radius: 10px;
    text-align: center;
}}
QPushButton[variant="primary"]:hover {{
    background: {ACCENT_BRIGHT};
    color: {ON_ACCENT};
}}
QPushButton[variant="primary"]:pressed {{
    background: #27b4a9;
}}
QPushButton[variant="primary"]:disabled {{
    background: rgba(78, 207, 196, 0.20);
    border: 1px solid rgba(92, 227, 214, 0.62);
    color: #d3f5f1;
}}
QPushButton[variant="secondary"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(66, 94, 107, 0.45),
        stop:0.2 rgba(27, 45, 54, 0.60),
        stop:1 rgba(15, 28, 35, 0.68));
    border: 1px solid rgba(190, 230, 237, 0.19);
    color: {TEXT};
    padding: 9px 14px;
    border-radius: 10px;
    text-align: center;
}}
QPushButton[variant="secondary"]:hover {{
    background: rgba(47, 76, 88, 0.72);
    border-color: rgba(140, 215, 220, 0.52);
}}
QPushButton[variant="secondary"]:disabled {{
    color: {MUTED_2};
    border-color: rgba(190, 230, 237, 0.10);
    background: rgba(10, 19, 25, 0.40);
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid rgba(190, 230, 237, 0.08);
    color: {MUTED};
    padding: 7px 12px;
    text-align: center;
}}
QPushButton[variant="ghost"]:hover {{
    background: rgba(45, 72, 83, 0.46);
    border-color: rgba(190, 230, 237, 0.20);
    color: {TEXT};
}}
QPushButton[variant="danger"] {{
    background: rgba(74, 33, 40, 0.26);
    border: 1px solid rgba(226, 117, 122, 0.36);
    color: {RED};
    padding: 8px 14px;
    border-radius: 9px;
    text-align: center;
}}
QPushButton[variant="danger"]:hover {{
    background: rgba(92, 42, 49, 0.55);
    border-color: rgba(226, 117, 122, 0.60);
}}
QPushButton[variant="link"] {{
    color: {ACCENT};
    padding: 4px 3px;
    background: transparent;
    text-align: left;
}}
QPushButton[variant="link"]:hover {{
    color: {ACCENT_BRIGHT};
    background: transparent;
}}
QPushButton#navButton {{
    background: transparent;
    color: #b3c4cc;
    text-align: left;
    padding: 11px 14px;
    border-radius: 11px;
    font-size: 13.5px;
    font-weight: 500;
    border: 1px solid transparent;
}}
QPushButton#navButton:hover {{
    background: rgba(255, 255, 255, 0.055);
    border-color: rgba(205, 240, 244, 0.10);
    color: {TEXT};
}}
QPushButton#navButton:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(65, 209, 198, 0.27),
        stop:1 rgba(52, 203, 191, 0.11));
    color: {ACCENT_BRIGHT};
    border: 1px solid rgba(92, 227, 214, 0.36);
    font-weight: 700;
}}
QPushButton#iconButton {{
    background: rgba(9, 15, 19, 0.72);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 17px;
    padding: 0px;
}}
QPushButton#plainIconButton {{
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 0px;
}}
QPushButton#plainIconButton:hover {{
    background: rgba(255, 255, 255, 0.08);
}}
QPushButton#iconButton:hover {{
    background: rgba(17, 32, 38, 0.95);
    border-color: rgba(92, 227, 214, 0.52);
}}
QPushButton#heartOverlay {{
    background: rgba(9, 15, 19, 0.72);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 16px;
    padding: 0px;
}}
QPushButton#heartOverlay:hover {{
    background: rgba(48, 26, 31, 0.95);
    border-color: #77434b;
}}
QPushButton#tagAction {{
    background: rgba(27, 45, 54, 0.56);
    border: 1px solid rgba(190, 230, 237, 0.15);
    border-radius: 8px;
    padding: 4px 9px;
    font-size: 11.5px;
    color: {TEXT_SOFT};
    text-align: left;
}}
QPushButton#tagAction:hover {{
    background: rgba(42, 68, 80, 0.66);
    border-color: rgba(140, 215, 220, 0.38);
    color: {TEXT};
}}
QPushButton#tagAction[state="include"] {{
    background: rgba(35, 96, 92, 0.44);
    border-color: rgba(92, 227, 214, 0.46);
    color: {ACCENT_BRIGHT};
}}
QPushButton#tagAction[state="exclude"] {{
    background: rgba(91, 42, 49, 0.44);
    border-color: rgba(226, 117, 122, 0.42);
    color: #f0a3a8;
    text-decoration: line-through;
}}
QPushButton[variant="filter"] {{
    border: 1px solid rgba(190, 230, 237, 0.13);
    background: rgba(9, 18, 24, 0.28);
    color: {MUTED};
    border-radius: 16px;
    padding: 6px 13px;
    text-align: center;
    font-size: 12px;
}}
QPushButton[variant="filter"]:hover {{
    color: {TEXT};
    border-color: rgba(140, 215, 220, 0.36);
    background: rgba(34, 57, 68, 0.48);
}}
QPushButton[variant="filter"]:checked {{
    background: rgba(49, 144, 138, 0.30);
    color: {ACCENT_BRIGHT};
    border-color: rgba(92, 227, 214, 0.46);
    font-weight: 600;
}}
QPushButton[variant="category"] {{
    background: rgba(13, 24, 30, 0.46);
    border: 1px solid rgba(190, 230, 237, 0.18);
    color: {MUTED};
    border-radius: 9px;
    padding: 8px 16px;
    text-align: center;
    font-weight: 500;
}}
QPushButton[variant="category"]:hover {{
    color: {TEXT};
    background: rgba(46, 72, 84, 0.54);
}}
QPushButton[variant="category"]:checked {{
    background: #d7e0e3;
    color: #0a1419;
    border-color: #d7e0e3;
    font-weight: 700;
}}
QPushButton[variant="sfw"] {{
    background: {GREEN_DIM};
    border: 1px solid #2e5a3c;
    color: #a9e4bd;
    border-radius: 9px;
    padding: 8px 14px;
    text-align: center;
    font-weight: 600;
}}
QPushButton[variant="sfw"]:!checked {{
    background: rgba(13, 24, 30, 0.46);
    border-color: rgba(190, 230, 237, 0.16);
    color: {MUTED};
    font-weight: 500;
}}
QPushButton[variant="sketchy"] {{
    background: {GOLD_DIM};
    border: 1px solid #6d5c2d;
    color: #ecd58d;
    border-radius: 9px;
    padding: 8px 14px;
    text-align: center;
    font-weight: 600;
}}
QPushButton[variant="sketchy"]:!checked {{
    background: rgba(13, 24, 30, 0.46);
    border-color: rgba(190, 230, 237, 0.16);
    color: {MUTED};
    font-weight: 500;
}}
QPushButton[variant="nsfw"] {{
    background: {RED_DIM};
    border: 1px solid #6f3b42;
    color: #f0a5aa;
    border-radius: 9px;
    padding: 8px 14px;
    text-align: center;
    font-weight: 600;
}}
QPushButton[variant="nsfw"]:!checked {{
    background: rgba(13, 24, 30, 0.46);
    border-color: rgba(190, 230, 237, 0.16);
    color: {MUTED};
    font-weight: 500;
}}
QPushButton#miniChip {{
    background: rgba(27, 45, 54, 0.54);
    border: 1px solid rgba(190, 230, 237, 0.15);
    border-radius: 8px;
    padding: 5px 8px;
    color: {TEXT_SOFT};
    font-size: 11.5px;
    text-align: center;
}}
QPushButton#miniChip:hover {{
    border-color: {BORDER_2};
    color: {TEXT};
}}

QLineEdit, QComboBox, QSpinBox {{
    background: rgba(7, 14, 19, 0.58);
    border: 1px solid rgba(190, 230, 237, 0.17);
    border-radius: 10px;
    padding: 8px 11px;
    color: {TEXT};
    selection-background-color: #236b68;
    selection-color: #ffffff;
    min-height: 18px;
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
    border-color: rgba(140, 215, 220, 0.40);
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    color: {MUTED_2};
    background: rgba(7, 14, 19, 0.36);
    border-color: rgba(190, 230, 237, 0.08);
}}
QLineEdit#searchInput {{
    padding-left: 34px;
    border-radius: 10px;
    background: rgba(7, 14, 19, 0.58);
}}
QComboBox {{
    padding-right: 30px;
}}
QComboBox::drop-down {{
    width: 0px;
    border: none;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
}}
QComboBox QAbstractItemView {{
    background: #101920;
    border: 1px solid {BORDER_2};
    border-radius: 8px;
    padding: 5px;
    selection-background-color: #1b4646;
    selection-color: #edfffc;
    outline: 0;
}}
QComboBox QAbstractItemView::item {{
    padding: 6px 10px;
    border-radius: 5px;
    min-height: 22px;
}}
QSpinBox {{
    padding-right: 24px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 22px;
    border-left: 1px solid {BORDER};
    background: {CARD_2};
}}
QSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 8px;
}}
QSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 8px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background: #22353f;
}}
QSpinBox::up-arrow {{
    width: 6px;
    height: 6px;
}}
QSpinBox::down-arrow {{
    width: 6px;
    height: 6px;
}}
QFrame#stepper {{
    background: rgba(7, 14, 19, 0.60);
    border: 1px solid rgba(190, 230, 237, 0.17);
    border-radius: 10px;
}}
QFrame#stepper QSpinBox {{
    background: transparent;
    border: none;
    padding: 3px 2px;
    min-height: 20px;
}}
QPushButton#stepBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 0px;
    color: {TEXT_SOFT};
    font-size: 17px;
    font-weight: 600;
    text-align: center;
}}
QPushButton#stepBtn:hover {{
    background: rgba(45, 72, 83, 0.54);
    color: {ACCENT_BRIGHT};
}}
QSplitter::handle {{
    background: transparent;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QWidget#scrollContent {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px 0 2px 2px;
}}
QScrollBar::handle:vertical {{
    background: #2a3b45;
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3a505d;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
    background: transparent;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: #2a3b45;
    border-radius: 3px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
    background: transparent;
}}
QMenu {{
    background: #111c22;
    color: {TEXT};
    border: 1px solid {BORDER_2};
    border-radius: 9px;
    padding: 6px;
}}
QMenu::item {{
    background: transparent;
    padding: 7px 24px 7px 12px;
    border-radius: 6px;
    color: {TEXT_SOFT};
}}
QMenu::item:selected {{
    background: #1b3d3e;
    color: {ACCENT_BRIGHT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 5px 8px;
}}
QMenu::indicator {{
    width: 14px;
    height: 14px;
}}
QProgressBar {{
    background: rgba(255, 255, 255, 0.11);
    border: none;
    border-radius: 2px;
    height: 4px;
    text-align: center;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 2px;
}}
"""

_RGBA_RE = re.compile(
    r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([0-9.]+)\s*\)"
)
_STYLESHEET_CACHE: dict[tuple[str, str, tuple[int, int, int]], str] = {}


def _accent_ramp(max_channel: int) -> tuple[int, int, int]:
    """Map a legacy accent shade's brightness onto the active palette ramp."""
    t = max(0.0, min(1.0, (max_channel - 40.0) / 180.0))
    soft = _hex_rgb(accent_soft())
    acc = accent_rgb()
    bright = accent_bright_rgb()
    if t < 0.55:
        return _mix_rgb(soft, acc, t / 0.55)
    return _mix_rgb(acc, bright, (t - 0.55) / 0.45)


def _glass_ramp(max_channel: int) -> tuple[int, int, int]:
    shades = glass_shades()
    t = max(0.0, min(1.0, (max_channel - 7.0) / 100.0))
    return _mix_rgb(shades["deep"], shades["hi"], t)


def _remap_legacy_rgba(match: re.Match[str]) -> str:
    """Recolour the legacy teal-tinted rgba colours in the base stylesheet.

    Accent shades follow the selected accent; glass surfaces follow the
    selected glass tint (neutral graphite / theme / sampled background).
    Semantic green/gold/red, pure whites and neutral grays stay untouched.
    """
    r, g, b = (int(match.group(i)) for i in (1, 2, 3))
    alpha = match.group(4)
    maxc = max(r, g, b)
    minc = min(r, g, b)
    sat = maxc - minc
    if not (g >= r and b >= r):
        return match.group(0)
    shades = glass_shades()
    if sat <= 12:
        if maxc <= 42:
            target = _glass_ramp(maxc)
        else:
            return match.group(0)
    elif maxc >= 150:
        target = shades["edge"] if sat <= 58 else _accent_ramp(maxc)
    elif b - g <= 5:
        target = _accent_ramp(maxc)
    else:
        target = _glass_ramp(maxc)
    return f"rgba({target[0]}, {target[1]}, {target[2]}, {alpha})"


def _extra_stylesheet() -> str:
    shades = glass_shades()
    a_rgb = ", ".join(str(c) for c in accent_rgb())
    ab_rgb = ", ".join(str(c) for c in accent_bright_rgb())
    mid = shades["mid"]
    deep = shades["deep"]
    return f"""
QLabel#badge {{
    border-radius: 7px;
    padding: 3px 7px;
    font-size: 10.5px;
    font-weight: 600;
}}
QLabel#badge[kind="neutral"] {{
    background: #1c232c;
    color: #bfc9d2;
    border: 1px solid #303d49;
}}
QLabel#badge[kind="accent"] {{
    background: rgba({a_rgb}, 0.20);
    color: {accent_bright()};
    border: 1px solid rgba({ab_rgb}, 0.46);
}}
QLabel#badge[kind="green"] {{
    background: #1a3627;
    color: #9de3b4;
    border: 1px solid #2e5e43;
}}
QLabel#badge[kind="gold"] {{
    background: #3a3220;
    color: #ecd48c;
    border: 1px solid #65562d;
}}
QLabel#badge[kind="red"] {{
    background: #3e252a;
    color: #f1a6ab;
    border: 1px solid #6b3b42;
}}
QLabel#badge[kind="blue"] {{
    background: #1c2d42;
    color: #a5cdf5;
    border: 1px solid #314c6b;
}}
QLabel#badge[kind="dark"] {{
    background: rgba({deep[0]}, {deep[1]}, {deep[2]}, 0.84);
    color: #e6f0f2;
    border: 1px solid rgba(255, 255, 255, 0.12);
}}
QLabel#emptyIcon {{
    background: rgba({a_rgb}, 0.12);
    border: 1px solid rgba({ab_rgb}, 0.34);
    border-radius: 36px;
}}
QWidget#countdownChip {{
    background: rgba({mid[0]}, {mid[1]}, {mid[2]}, 0.66);
    border: 1px solid rgba({a_rgb}, 0.36);
    border-radius: 13px;
}}
QToolTip {{
    background-color: {_tooltip_background()};
    color: #f4f9fb;
    border: 1px solid rgba({ab_rgb}, 0.56);
    border-radius: 9px;
    padding: 7px 10px;
    font-family: {FONT_FAMILY};
    font-size: 12px;
}}
"""


def build_stylesheet() -> str:
    key = (accent_key(), glass_mode(), tuple(_theme_state["bg_rgb"]))  # type: ignore[arg-type]
    cached = _STYLESHEET_CACHE.get(key)
    if cached is not None:
        return cached
    qss = STYLESHEET
    old = _OLD_ACCENT
    replacements = {
        old["accent"]: accent(),
        old["accent_bright"]: accent_bright(),
        old["accent_soft"]: accent_soft(),
        old["accent_dim"]: accent_dim(),
        old["on_accent"]: on_accent(),
        "#27b4a9": accent_pressed(),
        "#236b68": accent_dim(),
        "#1b4646": accent_dim(),
        "#1b3d3e": accent_dim(),
    }
    for before, after in replacements.items():
        qss = qss.replace(before, after)
    qss = _RGBA_RE.sub(_remap_legacy_rgba, qss)
    qss += _extra_stylesheet()
    _STYLESHEET_CACHE.clear()
    _STYLESHEET_CACHE[key] = qss
    return qss


def repolish(widget: QWidget) -> None:
    """Re-apply stylesheet after a dynamic property (selected, level, ...) changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def format_countdown(seconds: int | None, *, paused: bool = False) -> str:
    if seconds is None:
        return "已暂停" if paused else "--:--"
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        hours, rest = divmod(seconds, 3600)
        minutes, secs = divmod(rest, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    minutes, secs = divmod(seconds, 60)
    return f"{minutes:02d}:{secs:02d}"


def short_time(ts: float | None) -> str:
    if not ts:
        return "—"
    import datetime as _dt

    return _dt.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")


def hex_alpha(color: str, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c
