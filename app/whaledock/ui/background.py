"""Ambient app backgrounds: painted presets and blurred repository wallpapers."""

from __future__ import annotations

import logging
import random
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QWidget

from .. import constants as C
from . import icons
from . import theme as theme_mod
from .theme import TEXT

log = logging.getLogger(__name__)
_GRAIN: QPixmap | None = None


def _grain_pixmap() -> QPixmap:
    """Fine frosted-glass grain, tiled behind custom panels."""
    global _GRAIN
    if _GRAIN is None:
        rng = random.Random(20261217)
        image = QImage(96, 96, QImage.Format.Format_ARGB32)
        for y in range(96):
            for x in range(96):
                if rng.random() < 0.5:
                    image.setPixelColor(x, y, QColor(255, 255, 255, rng.randint(4, 11)))
                else:
                    image.setPixelColor(x, y, QColor(0, 0, 0, rng.randint(5, 14)))
        _GRAIN = QPixmap.fromImage(image)
    return _GRAIN

_PRESET_SPECS: dict[str, dict] = {
    "midnight": {
        "base": ("#0c1b23", "#0a1118", "#070b0f"),
        "glows": (
            (0.14, 0.12, 0.92, "#22a69d", 136),
            (0.9, 0.24, 0.84, "#446ba6", 98),
            (0.58, 0.98, 0.92, "#124655", 80),
        ),
    },
    "aurora": {
        "base": ("#081217", "#0c1622", "#070a12"),
        "glows": (
            (0.22, 0.24, 0.82, "#1bbfae", 108),
            (0.78, 0.16, 0.82, "#7854d6", 98),
            (0.88, 0.82, 0.76, "#2a76b8", 78),
        ),
    },
    "ember": {
        "base": ("#151013", "#181015", "#09090b"),
        "glows": (
            (0.12, 0.22, 0.86, "#d58548", 104),
            (0.86, 0.62, 0.82, "#a44251", 88),
            (0.58, 0.0, 0.78, "#7f4679", 74),
        ),
    },
    "forest": {
        "base": ("#0a1210", "#0d1611", "#070b09"),
        "glows": (
            (0.18, 0.28, 0.86, "#3f9764", 102),
            (0.86, 0.2, 0.78, "#b39751", 68),
            (0.72, 0.9, 0.82, "#1e6068", 74),
        ),
    },
    "rose": {
        "base": ("#150e14", "#1a1019", "#09090d"),
        "glows": (
            (0.85, 0.22, 0.84, "#ba4e78", 98),
            (0.16, 0.22, 0.82, "#6e438b", 82),
            (0.72, 0.88, 0.82, "#b36f55", 64),
        ),
    },
    "mono": {
        "base": ("#10151a", "#0a0e12", "#07090c"),
        "glows": (
            (0.2, 0.22, 0.86, "#4b5a6a", 62),
            (0.82, 0.8, 0.82, "#303b47", 52),
        ),
    },
}


def paint_preset(painter: QPainter, rect: QRectF, preset: str) -> None:
    spec = _PRESET_SPECS.get(preset) or _PRESET_SPECS["midnight"]
    base = QLinearGradient(rect.topLeft(), rect.bottomRight())
    base.setColorAt(0.0, QColor(spec["base"][0]))
    base.setColorAt(0.52, QColor(spec["base"][1]))
    base.setColorAt(1.0, QColor(spec["base"][2]))
    painter.fillRect(rect, base)
    max_dim = max(rect.width(), rect.height())
    for cx, cy, radius_fraction, color_hex, alpha in spec["glows"]:
        color = QColor(color_hex)
        color.setAlpha(alpha)
        transparent = QColor(color_hex)
        transparent.setAlpha(0)
        center = QPointF(rect.x() + rect.width() * cx, rect.y() + rect.height() * cy)
        glow = QRadialGradient(center, max_dim * radius_fraction)
        glow.setColorAt(0.0, color)
        glow.setColorAt(0.48, transparent)
        glow.setColorAt(1.0, transparent)
        painter.fillRect(rect, glow)
    # Gentle bottom vignette keeps the sidebar and page edges grounded.
    vignette = QLinearGradient(0, rect.height() * 0.55, 0, rect.height())
    vignette.setColorAt(0.0, QColor(0, 0, 0, 0))
    vignette.setColorAt(1.0, QColor(0, 0, 0, 72))
    painter.fillRect(rect, vignette)


def _draw_cover(painter: QPainter, target: QRect, pm: QPixmap) -> None:
    pw, ph = pm.width(), pm.height()
    if pw <= 0 or ph <= 0:
        return
    target_ratio = target.width() / max(1, target.height())
    image_ratio = pw / max(1, ph)
    if image_ratio > target_ratio:
        src_w = int(ph * target_ratio)
        src = QRect((pw - src_w) // 2, 0, src_w, ph)
    else:
        src_h = int(pw / target_ratio)
        src = QRect(0, (ph - src_h) // 2, pw, src_h)
    painter.drawPixmap(target, pm, src)


def _load_blurred_pixmap(path: Path, blur_radius: float = 24) -> QPixmap | None:
    """Make a fuzzy 1600×1000 backdrop; dimming is applied while painting."""
    try:
        with Image.open(path) as source:
            # Let Pillow downsample JPEG while decoding; avoids decoding a
            # 12000px-wide wallpaper at full resolution just for a blur.
            try:
                source.draft("RGB", (1600, 1000))
            except Exception:
                pass
            image = ImageOps.exif_transpose(source).convert("RGB")
            image = ImageOps.fit(
                image,
                (1600, 1000),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            if blur_radius > 0:
                image = image.filter(ImageFilter.GaussianBlur(radius=float(blur_radius)))
            raw = image.tobytes("raw", "RGB")
            qimage = QImage(
                raw,
                image.width,
                image.height,
                image.width * 3,
                QImage.Format.Format_RGB888,
            ).copy()
            return QPixmap.fromImage(qimage)
    except Exception as exc:  # missing/corrupt image => fall back to preset
        log.warning("background image failed for %s: %s", path, exc)
        return None


class BackgroundRenderer:
    def __init__(self) -> None:
        self._preset = "midnight"
        self._image_path: Path | None = None
        self._image_pm: QPixmap | None = None
        self._dim = 60
        self._blur = 24
        self._cache_key: tuple[str, int, int, int] | None = None

    def set_sources(
        self,
        preset: str,
        image_path: Path | str | None,
        *,
        dim: int = 60,
        blur: int = 24,
    ) -> None:
        preset = preset if preset in _PRESET_SPECS else "midnight"
        path = Path(image_path) if image_path else None
        self._preset = preset
        self._image_path = path
        self._dim = max(C.BACKGROUND_DIM_RANGE[0], min(C.BACKGROUND_DIM_RANGE[1], int(dim)))
        self._blur = max(C.BACKGROUND_BLUR_RANGE[0], min(C.BACKGROUND_BLUR_RANGE[1], int(blur)))
        if path is None or not path.is_file():
            self._image_pm = None
            self._cache_key = None
            return
        try:
            stat = path.stat()
            key = (str(path), stat.st_mtime_ns, stat.st_size, self._blur)
        except OSError:
            key = (str(path), 0, 0, self._blur)
        if key != self._cache_key or self._image_pm is None:
            self._cache_key = key
            self._image_pm = _load_blurred_pixmap(path, self._blur)

    def paint(self, painter: QPainter, rect: QRect) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        target = QRect(rect)
        if self._image_pm is not None and not self._image_pm.isNull():
            _draw_cover(painter, target, self._image_pm)
            # User-tunable dimming; keep a light top/bottom scrim so headers and
            # captions stay readable even at the lowest dim setting.
            alpha = int(round(255 * self._dim / 100.0))
            painter.fillRect(target, QColor(5, 9, 13, alpha))
            top_alpha = max(50, int(alpha * 0.30))
            bottom_alpha = max(90, int(alpha * 0.86))
            mid_alpha = max(28, int(alpha * 0.34))
            shade = QLinearGradient(0, target.top(), 0, target.bottom())
            shade.setColorAt(0.0, QColor(5, 9, 13, top_alpha))
            shade.setColorAt(0.25, QColor(5, 9, 13, mid_alpha))
            shade.setColorAt(0.6, QColor(5, 9, 13, 0))
            shade.setColorAt(1.0, QColor(4, 7, 10, bottom_alpha))
            painter.fillRect(target, shade)
        else:
            paint_preset(painter, QRectF(rect), self._preset)
        painter.restore()

    def average_color(self) -> tuple[int, int, int]:
        """A rough average colour of the backdrop, used by '跟随背景取色'."""
        if self._image_pm is not None and not self._image_pm.isNull():
            tiny = self._image_pm.scaled(
                1,
                1,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ).toImage()
            color = tiny.pixelColor(0, 0)
            return color.red(), color.green(), color.blue()
        pm = QPixmap(24, 24)
        pm.fill(QColor("#070b0f"))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        paint_preset(painter, QRectF(0, 0, 24, 24), self._preset)
        painter.end()
        image = pm.toImage()
        total_r = total_g = total_b = count = 0
        for y in range(0, 24, 2):
            for x in range(0, 24, 2):
                color = image.pixelColor(x, y)
                total_r += color.red()
                total_g += color.green()
                total_b += color.blue()
                count += 1
        if count == 0:
            return (38, 46, 55)
        return total_r // count, total_g // count, total_b // count


class BackgroundRoot(QWidget):
    """Central widget that paints the ambient background behind all pages."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("appRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.renderer = BackgroundRenderer()
        self._frost_pm: QPixmap | None = None
        self._frost_key: tuple | None = None

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._frost_pm = None
        self._frost_key = None
        super().resizeEvent(event)

    def set_sources(
        self,
        preset: str,
        image_path: Path | str | None,
        *,
        dim: int = 60,
        blur: int = 24,
    ) -> None:
        self.renderer.set_sources(preset, image_path, dim=dim, blur=blur)
        self._frost_pm = None
        self._frost_key = None
        self.update()
        for panel in self.findChildren(FrostedFrame):
            panel.update()

    def frost_source(self) -> QPixmap:
        """Low-resolution copy of the backdrop for frosted panels to sample."""
        width = max(8, self.width() // 4)
        height = max(8, self.height() // 4)
        renderer = self.renderer
        key = (
            renderer._preset,
            str(renderer._image_path),
            renderer._cache_key,
            renderer._dim,
            renderer._blur,
            width,
            height,
        )
        if self._frost_pm is not None and self._frost_key == key:
            return self._frost_pm
        pm = QPixmap(width, height)
        pm.fill(QColor("#070b0f"))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        target = QRect(0, 0, width, height)
        if renderer._image_pm is not None and not renderer._image_pm.isNull():
            _draw_cover(painter, target, renderer._image_pm)
            # Keep the sampled backdrop in the same dark range as the page so
            # light/muted text stays readable on top of the frosted panels.
            alpha = int(round(255 * renderer._dim / 100.0 * 0.92))
            painter.fillRect(target, QColor(5, 9, 13, alpha))
        else:
            paint_preset(painter, QRectF(target), renderer._preset)
        painter.end()
        self._frost_pm = pm
        self._frost_key = key
        return pm

    def paint_frosted(
        self,
        painter: QPainter,
        widget: QWidget,
        path: QPainterPath,
        *,
        tint: float = 0.72,
        accent: float = 0.0,
    ) -> None:
        """Paint the real backdrop-blurred slice behind a frosted panel."""
        painter.save()
        painter.setClipPath(path)
        source = self.frost_source()
        top_left = widget.mapTo(self, QPoint(0, 0))
        sx = source.width() / max(1, self.width())
        sy = source.height() / max(1, self.height())
        src = QRectF(
            top_left.x() * sx,
            top_left.y() * sy,
            widget.width() * sx,
            widget.height() * sy,
        )
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(QRectF(widget.rect()), source, src)
        # A constant dark scrim protects text contrast on bright wallpapers;
        # the user-tunable background dim still shows through visibly.
        painter.fillRect(widget.rect(), QColor(5, 10, 14, 48))

        shades = theme_mod.glass_shades()
        alpha = int(round(255 * max(0.0, min(1.0, tint))))
        gradient = QLinearGradient(0, 0, 0, widget.height())
        gradient.setColorAt(0.0, QColor(*shades["hi"], min(255, alpha + 12)))
        gradient.setColorAt(0.42, QColor(*shades["mid"], alpha))
        gradient.setColorAt(1.0, QColor(*shades["lo"], min(255, alpha + 20)))
        painter.fillRect(widget.rect(), gradient)
        if accent > 0:
            a_rgb = theme_mod.accent_rgb()
            glow = QLinearGradient(0, 0, widget.width(), widget.height())
            glow.setColorAt(0.0, QColor(*a_rgb, int(255 * max(0.0, min(1.0, accent)))))
            glow.setColorAt(0.62, QColor(*a_rgb, 0))
            glow.setColorAt(1.0, QColor(*a_rgb, 0))
            painter.fillRect(widget.rect(), glow)
        painter.setOpacity(0.55)
        painter.drawTiledPixmap(widget.rect(), _grain_pixmap())
        painter.setOpacity(1.0)
        painter.restore()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#070b0f"))
        self.renderer.paint(painter, self.rect())
        painter.end()


def find_background_root(widget: QWidget) -> BackgroundRoot | None:
    current = widget.parentWidget()
    while current is not None:
        if isinstance(current, BackgroundRoot):
            return current
        current = current.parentWidget()
    return None


class FrostedFrame(QFrame):
    """A glass panel that samples and blurs the real backdrop behind it."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        radius: int = 18,
        tint: float = 0.72,
        accent: float = 0.0,
    ):
        super().__init__(parent)
        self._frost_radius = radius
        self._frost_tint = tint
        self._frost_accent = accent
        self.setObjectName("frostCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        if self._frost_radius > 0:
            path.addRoundedRect(rect, self._frost_radius, self._frost_radius)
        else:
            path.addRect(rect)
        root = find_background_root(self)
        if root is not None:
            root.paint_frosted(
                painter, self, path, tint=self._frost_tint, accent=self._frost_accent
            )
        else:
            shades = theme_mod.glass_shades()
            painter.fillPath(path, QColor(*shades["mid"], int(255 * self._frost_tint)))

        shades = theme_mod.glass_shades()
        rim = QLinearGradient(0, 0, 0, self.height())
        rim.setColorAt(0.0, QColor(255, 255, 255, 112))
        rim.setColorAt(0.35, QColor(*shades["edge"], 92))
        rim.setColorAt(1.0, QColor(*shades["edge"], 24))
        painter.setPen(QPen(QBrush(rim), 1.1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()


class AccentSwatch(QAbstractButton):
    """Clickable accent-colour pill for Settings."""

    def __init__(self, key: str, label: str, color: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self._label = label
        self._color = QColor(color)
        self._hover = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f"主题色：{label}")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        shades = theme_mod.glass_shades()
        wanted = QColor(self._color)
        if self.isChecked():
            fill = QColor(wanted)
            fill.setAlpha(46)
            border = QColor(wanted)
            border.setAlpha(235)
        elif self._hover:
            fill = QColor(*shades["mid"], 190)
            border = QColor(*shades["edge"], 130)
        else:
            fill = QColor(*shades["mid"], 130)
            border = QColor(*shades["edge"], 70)
        painter.setPen(QPen(border, 1.2 if self.isChecked() else 1.0))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 11, 11)
        # Accent dot.
        dot = QRectF(13, rect.center().y() - 7, 14, 14)
        painter.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        painter.setBrush(wanted)
        painter.drawEllipse(dot)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 225))
            painter.drawEllipse(QRectF(dot.center().x() - 2.5, dot.center().y() - 2.5, 5, 5))
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(TEXT if self.isChecked() else "#c7d4d9"))
        painter.drawText(
            QRectF(36, 0, rect.width() - 42, rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._label,
        )
        painter.end()


class PresetSwatch(QFrame):
    """Clickable thumbnail of a background preset, shared with Settings."""

    clicked = Signal(str)

    def __init__(self, preset: str, label: str, hint: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.preset = preset
        self._label = label
        self._hint = hint
        self._selected = False
        self._hover = False
        self.setObjectName("presetSwatch")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f"使用「{label}」预设背景")

    def set_selected(self, selected: bool) -> None:
        if self._selected != bool(selected):
            self._selected = bool(selected)
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit(self.preset)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        painter.setClipPath(path)
        paint_preset(painter, rect, self.preset)
        overlay = QLinearGradient(0, rect.height() * 0.35, 0, rect.height())
        overlay.setColorAt(0.0, QColor(5, 9, 13, 0))
        overlay.setColorAt(1.0, QColor(5, 9, 13, 176))
        painter.fillRect(rect, overlay)

        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(TEXT))
        painter.drawText(
            QRectF(13, rect.height() - 42, rect.width() - 48, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._label,
        )
        small = QFont("Microsoft YaHei UI")
        small.setPixelSize(11)
        painter.setFont(small)
        painter.setPen(QColor("#a9bcc4"))
        painter.drawText(
            QRectF(13, rect.height() - 23, rect.width() - 38, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._hint,
        )
        if self._selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(8, 17, 21, 225))
            painter.drawEllipse(QRectF(rect.right() - 34, 10, 24, 24))
            icons.icon("check", theme_mod.accent_bright(), 14).paint(
                painter, QRect(int(rect.right() - 29), 15, 14, 14)
            )
        painter.setClipping(False)
        if self._selected:
            pen = painter.pen()
            pen.setColor(QColor(theme_mod.accent_bright()))
            pen.setWidthF(2.2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 12, 12)
        elif self._hover:
            pen = painter.pen()
            pen.setColor(QColor(100, 145, 155))
            pen.setWidthF(1.4)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 12, 12)
        painter.end()
