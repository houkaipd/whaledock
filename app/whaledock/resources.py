"""Paths to bundled UI assets (works both from source and PyInstaller)."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

from .ui import icons


def asset_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / "assets"
        if candidate.is_dir():
            return candidate
        # PyInstaller's datas land either under _MEIPASS/assets or _MEIPASS/whaledock/assets.
        alt = Path(base) / "whaledock" / "assets"
        if alt.is_dir():
            return alt
    return Path(__file__).parent / "assets"


def app_icon_path() -> Path:
    return asset_dir() / "whaledock.ico"


def app_icon() -> QIcon:
    path = app_icon_path()
    if path.is_file():
        icon = QIcon(str(path))
        if not icon.isNull():
            return icon
    return icons.icon("sparkles", "#35cbbf", 32)


def app_logo_pixmap(size: int = 46) -> QPixmap:
    for name in ("whaledock.png", "whaledock-256.png"):
        path = asset_dir() / name
        if path.is_file():
            pm = QPixmap(str(path))
            if not pm.isNull():
                return pm.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
    return icons.pixmap("sparkles", "#35cbbf", size)
