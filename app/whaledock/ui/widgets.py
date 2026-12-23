"""Shared widgets and drawing helpers for the WhaleDock interface."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QSizePolicy,
    QSizePolicy as QSP,
    QSpinBox,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
    QWidgetItem,
)

from .. import constants as C
from . import icons
from . import theme as theme_mod
from .theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BLUE,
    BORDER,
    BORDER_2,
    CARD,
    CARD_2,
    GOLD,
    GREEN,
    MUTED,
    MUTED_2,
    RED,
    TEXT,
    TEXT_SOFT,
    repolish,
)


# --------------------------------------------------------------------- layout helpers
def clear_layout(layout: QLayout | None) -> None:
    """Remove and delete every child widget/layout from a layout."""
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            clear_layout(child)
            child.deleteLater()
        else:
            spacer = item.spacerItem()
            if spacer is not None:
                continue


class FlowLayout(QLayout):
    """Responsive wrapping grid (based on Qt's FlowLayout example)."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 14):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            if next_x - self._spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._spacing
                next_x = x + hint.width() + self._spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


# --------------------------------------------------------------------- painting helpers
class CoverImage(QWidget):
    """Paints an image cover-cropped into a rounded rectangle."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        radius: int = 12,
        placeholder_icon: str = "image",
        bottom_gradient: bool = False,
        fit: str = "cover",
    ):
        super().__init__(parent)
        self._radius = radius
        self._placeholder_icon = placeholder_icon
        self._pm: QPixmap | None = None
        self._bottom_gradient = bottom_gradient
        self._fit = fit if fit in {"cover", "contain"} else "cover"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(60)

    def set_path(self, path: Path | str | None) -> bool:
        if not path:
            self.clear()
            return False
        pm = QPixmap(str(path))
        if pm.isNull():
            self.clear()
            return False
        self._pm = pm
        self.update()
        return True

    def set_pixmap(self, pm: QPixmap | None) -> None:
        self._pm = pm if pm is not None and not pm.isNull() else None
        self.update()

    def clear(self) -> None:
        self._pm = None
        self.update()

    def has_image(self) -> bool:
        return self._pm is not None

    @staticmethod
    def _cover_source(pm: QPixmap, target_ratio: float) -> QRect:
        pw, ph = pm.width(), pm.height()
        image_ratio = pw / max(1, ph)
        if image_ratio > target_ratio:
            src_w = int(ph * target_ratio)
            return QRect((pw - src_w) // 2, 0, src_w, ph)
        src_h = int(pw / target_ratio)
        return QRect(0, (ph - src_h) // 2, pw, src_h)

    def _paint_cover(self, painter: QPainter, rect: QRectF, pm: QPixmap) -> None:
        painter.drawPixmap(
            rect.toRect(),
            pm,
            self._cover_source(pm, rect.width() / max(1.0, rect.height())),
        )

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)
        if self._pm is not None and not self._pm.isNull():
            if self._fit == "contain":
                # Full-frame preview: never crop the wallpaper. Fill the spare
                # area with a heavily blurred/darkened copy of the same image.
                small = self._pm.scaled(
                    max(24, self.width() // 16),
                    max(24, self.height() // 16),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._paint_cover(painter, rect, small)
                painter.fillRect(rect, QColor(5, 9, 13, 168))
                pw, ph = self._pm.width(), self._pm.height()
                scale = min(rect.width() / max(1, pw), rect.height() / max(1, ph))
                draw_w, draw_h = pw * scale, ph * scale
                target = QRectF(
                    rect.x() + (rect.width() - draw_w) / 2,
                    rect.y() + (rect.height() - draw_h) / 2,
                    draw_w,
                    draw_h,
                )
                painter.drawPixmap(target.toRect(), self._pm, self._pm.rect())
            else:
                self._paint_cover(painter, rect, self._pm)
        else:
            painter.fillPath(path, QColor("#0f181e"))
            # Soft central circle behind the icon.
            center = rect.center()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#17252d"))
            painter.drawEllipse(center, 32, 32)
            icons.icon(self._placeholder_icon, MUTED_2, 30).paint(
                painter, QRect(int(center.x() - 15), int(center.y() - 15), 30, 30)
            )
        if self._bottom_gradient and self._pm is not None:
            grad = QLinearGradient(0, rect.height() * 0.35, 0, rect.height())
            grad.setColorAt(0.0, QColor(5, 10, 13, 0))
            grad.setColorAt(0.55, QColor(5, 10, 13, 125))
            grad.setColorAt(1.0, QColor(5, 10, 13, 225))
            painter.fillRect(rect, grad)
        # Subtle glass edge so previews sit on the frosted surfaces cleanly.
        painter.setPen(QPen(QColor(255, 255, 255, 38), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()


class Switch(QAbstractButton):
    """Compact pill toggle switch."""

    def __init__(self, parent: QWidget | None = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggled.connect(lambda _: self.update())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(42, 24)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.42)
        track = QRectF(1, 2, 40, 20)
        checked = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme_mod.accent() if checked else "#263843"))
        p.drawRoundedRect(track, 10, 10)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme_mod.accent_bright()), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-1, -1, 1, 1), 11, 11)
        knob_x = 23 if checked else 4
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f5fbfb" if checked else "#a8b6bd"))
        p.drawEllipse(QRectF(knob_x, 5, 14, 14))
        p.end()


class ComboBox(QComboBox):
    """Dark combo with a self-painted chevron and wheel-scroll protection."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMaxVisibleItems(14)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        icons.icon("chevron-down", MUTED, 15).paint(
            p, QRect(self.width() - 27, (self.height() - 15) // 2, 15, 15)
        )
        p.end()

    def wheelEvent(self, event: QEvent) -> None:  # noqa: N802
        event.ignore()


class Stepper(QFrame):
    """Number input with crisp, visible minus/plus controls."""

    valueChanged = Signal(int)

    def __init__(
        self,
        minimum: int = 1,
        maximum: int = 1440,
        value: int = 10,
        suffix: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("stepper")
        self.setFixedHeight(38)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(0)
        self._minus = QPushButton("−")
        self._plus = QPushButton("+")
        for button in (self._minus, self._plus):
            button.setObjectName("stepBtn")
            button.setFixedSize(26, 30)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(350)
            button.setAutoRepeatInterval(70)
        self._minus.clicked.connect(self._step_down)
        self._plus.clicked.connect(self._step_up)
        self.spin = QSpinBox()
        self.spin.setRange(int(minimum), int(maximum))
        self.spin.setValue(int(value))
        self.spin.setSuffix(suffix)
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.spin.setMinimumWidth(54)
        self.spin.setStyleSheet("background: transparent; border: none; padding: 4px 2px;")
        self.spin.valueChanged.connect(self.valueChanged.emit)
        self.spin.installEventFilter(self)
        row.addWidget(self._minus)
        row.addWidget(self.spin, 1)
        row.addWidget(self._plus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusProxy(self.spin)

    def value(self) -> int:
        return int(self.spin.value())

    def setValue(self, value: int) -> None:  # noqa: N802
        self.spin.setValue(int(value))

    def _step_down(self) -> None:
        self.spin.stepDown()

    def _step_up(self) -> None:
        self.spin.stepUp()

    def wheelEvent(self, event: QEvent) -> None:  # noqa: N802
        event.ignore()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.spin and event.type() == QEvent.Type.Wheel:
            return True
        return super().eventFilter(obj, event)


class NavButton(QPushButton):
    def __init__(self, icon_name: str, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._icon_name = icon_name
        self.setObjectName("navButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(19, 19))
        self.toggled.connect(self._sync_icon)
        self._sync_icon(False)

    def _sync_icon(self, checked: bool) -> None:
        color = theme_mod.accent_bright() if checked else MUTED
        self.setIcon(icons.icon(self._icon_name, color, 19))

    def refresh_theme(self) -> None:
        self._sync_icon(self.isChecked())


class TagButton(QPushButton):
    """Clickable tag chip; state can visualise include / exclude in fetch rules."""

    def __init__(self, tag: str, parent: QWidget | None = None):
        super().__init__(tag, parent)
        self.tag = tag
        self._state = ""
        self.setObjectName("tagAction")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击：加入抓取 / 排除 / 只看这个标签")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_state(self, state: str) -> None:
        state = state if state in {"include", "exclude"} else ""
        if state != self._state:
            self._state = state
            self.setProperty("state", state)
            repolish(self)

    def state(self) -> str:
        return self._state


def make_icon_button(
    icon_name: str,
    tooltip: str,
    *,
    color: str = MUTED,
    icon_size: int = 17,
    object_name: str = "plainIconButton",
    size: int = 30,
) -> QPushButton:
    button = QPushButton()
    button.setObjectName(object_name)
    button.setFixedSize(size, size)
    button.setIconSize(QSize(icon_size, icon_size))
    button.setIcon(icons.icon(icon_name, color, icon_size))
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return button


def set_button_variant(button: QPushButton, variant: str) -> None:
    button.setProperty("variant", variant)
    repolish(button)


def make_badge(text: str, kind: str = "neutral") -> QLabel:
    label = QLabel(text)
    label.setObjectName("badge")
    label.setProperty(
        "kind",
        kind if kind in {"neutral", "accent", "green", "gold", "red", "blue", "dark"} else "neutral",
    )
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return label


def category_badge(category: str) -> QLabel:
    return make_badge(C.CATEGORY_LABELS.get(category, category), "dark")


def purity_badge(purity: str) -> QLabel:
    kind = {"sfw": "green", "sketchy": "gold", "nsfw": "red", "local": "blue"}.get(
        purity, "neutral"
    )
    return make_badge(C.PURITY_LABELS.get(purity, purity), kind)


def clip_text(text: str, limit: int = 28) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def make_page_header(title: str, subtitle: str, right: QWidget | None = None) -> QWidget:
    container = QWidget()
    row = QHBoxLayout(container)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(16)
    left = QVBoxLayout()
    left.setSpacing(4)
    title_label = QLabel(title)
    title_label.setObjectName("pageTitle")
    sub_label = QLabel(subtitle)
    sub_label.setObjectName("pageSubtitle")
    sub_label.setWordWrap(True)
    left.addWidget(title_label)
    left.addWidget(sub_label)
    row.addLayout(left, 1)
    if right is not None:
        row.addWidget(right, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
    return container


def make_divider() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {BORDER}; border: none;")
    return line


def hspacer() -> QSpacerItem:
    return QSpacerItem(8, 8, QSP.Policy.Expanding, QSP.Policy.Minimum)


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        body: str,
        button_text: str | None = None,
        *,
        variant: str = "primary",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._icon_name = icon_name
        self.button: QPushButton | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 32, 24, 32)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_holder = QLabel()
        icon_holder.setObjectName("emptyIcon")
        icon_holder.setFixedSize(72, 72)
        icon_holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_holder.setPixmap(icons.pixmap(icon_name, theme_mod.accent(), 34))
        self._icon_holder = icon_holder
        layout.addWidget(icon_holder, 0, Qt.AlignmentFlag.AlignHCenter)
        title_label = QLabel(title)
        title_label.setObjectName("emptyTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        body_label = QLabel(body)
        body_label.setObjectName("emptyBody")
        body_label.setWordWrap(True)
        body_label.setMaximumWidth(430)
        body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(body_label, 0, Qt.AlignmentFlag.AlignHCenter)
        if button_text:
            self.button = QPushButton(button_text)
            self.button.setProperty("variant", variant)
            self.button.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addSpacing(6)
            layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)

    def refresh_theme(self) -> None:
        self._icon_holder.setPixmap(icons.pixmap(self._icon_name, theme_mod.accent(), 34))


class RoundIconButton(QAbstractButton):
    """Self-painted circular icon button; guarantees pixel-perfect centering."""

    def __init__(
        self,
        icon_name: str = "heart",
        *,
        diameter: int = 34,
        icon_size: int = 18,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._icon_name = icon_name
        self._diameter = diameter
        self._icon_size = icon_size
        self._filled = False
        self._hover = False
        self.setFixedSize(diameter, diameter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_icon_name(self, name: str) -> None:
        if name != self._icon_name:
            self._icon_name = name
            self.update()

    def set_filled(self, filled: bool) -> None:
        if self._filled != bool(filled):
            self._filled = bool(filled)
            self.update()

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
        radius = rect.width() / 2.0
        if self._hover:
            painter.setBrush(QColor(56, 28, 34, 242))
            painter.setPen(QPen(QColor("#92525b"), 1.1))
        else:
            painter.setBrush(QColor(8, 14, 18, 214))
            painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
        painter.drawRoundedRect(rect, radius, radius)
        if self._icon_name == "heart":
            icon = icons.heart_icon(self._filled, self._icon_size)
        else:
            icon = icons.icon(
                self._icon_name,
                theme_mod.accent_bright() if self._hover else "#eef5f7",
                self._icon_size,
            )
        size = self._icon_size
        x = (self.width() - size) // 2
        y = (self.height() - size) // 2
        icon.paint(painter, QRect(x, y, size, size), Qt.AlignmentFlag.AlignCenter)
        painter.end()


class WallpaperCard(QFrame):
    """Fixed-width card used by the local library and Discover gallery."""

    clicked = Signal(str)
    favorite_clicked = Signal(str)
    double_clicked = Signal(str)

    CARD_WIDTH = 370
    COVER_HEIGHT = 214

    def __init__(
        self,
        *,
        wallpaper_id: str,
        title: str,
        resolution: str,
        category: str,
        purity: str,
        favorite: bool,
        selected: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.wallpaper_id = wallpaper_id
        self._favorite = bool(favorite)
        self._selected = bool(selected)
        self.setObjectName("wallCard")
        self.setProperty("selected", "true" if selected else "false")
        self.setFixedWidth(self.CARD_WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("单击查看详情，双击直接设为壁纸")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 12)
        outer.setSpacing(8)
        self._cover = CoverImage(self, radius=13, placeholder_icon="image")
        self._cover.setFixedHeight(self.COVER_HEIGHT)
        outer.addWidget(self._cover)

        self._badge = category_badge(category)
        self._badge.setParent(self)
        self._badge.adjustSize()
        self._badge.move(20, 20)
        self._badge.raise_()

        self._heart = RoundIconButton("heart", diameter=34, icon_size=18, parent=self)
        self._heart.clicked.connect(lambda: self._on_heart())
        self._heart.setParent(self)
        self._heart.raise_()
        self._sync_heart()

        self._title_label = QLabel(self._elide_title(title))
        self._title_label.setTextFormat(Qt.TextFormat.PlainText)
        self._title_label.setStyleSheet(
            f"color: {TEXT}; font-size: 15px; font-weight: 600; background: transparent;"
        )
        self._title_label.setToolTip(title)
        outer.addWidget(self._title_label)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(5)
        resolution_label = QLabel(resolution.replace("x", " × "))
        resolution_label.setTextFormat(Qt.TextFormat.PlainText)
        resolution_label.setStyleSheet(f"color: {MUTED}; font-size: 12px; background: transparent;")
        meta_row.addWidget(resolution_label)
        meta_row.addStretch(1)
        purity_label = QLabel(C.PURITY_LABELS.get(purity, purity))
        purity_label.setStyleSheet(
            f"color: {_purity_color(purity)}; font-size: 12px; font-weight: 600; background: transparent;"
        )
        meta_row.addWidget(purity_label)
        outer.addLayout(meta_row)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def _purity_color(self) -> str:
        return MUTED

    def _sync_heart(self) -> None:
        self._heart.set_filled(self._favorite)
        self._heart.setToolTip("取消收藏" if self._favorite else "收藏")

    def set_favorite(self, favorite: bool) -> None:
        if self._favorite == bool(favorite):
            return
        self._favorite = bool(favorite)
        self._sync_heart()

    def set_selected(self, selected: bool) -> None:
        if self._selected == bool(selected):
            return
        self._selected = bool(selected)
        self.setProperty("selected", "true" if self._selected else "false")
        repolish(self)

    def set_image_path(self, path: Path | str | None) -> None:
        self._cover.set_path(path)

    def set_image_pixmap(self, pm: QPixmap | None) -> None:
        self._cover.set_pixmap(pm)

    def set_title(self, title: str) -> None:
        self._title_label.setText(self._elide_title(title))
        self._title_label.setToolTip(title)

    def _elide_title(self, title: str) -> str:
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.DemiBold)
        return QFontMetrics(font).elidedText(
            " ".join(str(title).split()),
            Qt.TextElideMode.ElideRight,
            self.CARD_WIDTH - 24,
        )

    def _on_heart(self) -> None:
        self.favorite_clicked.emit(self.wallpaper_id)

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._badge.adjustSize()
        self._heart.move(self.width() - 10 - 34 - 8, 18)
        self._heart.raise_()
        self._badge.move(20, 20)
        self._badge.raise_()

    def mouseReleaseEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.wallpaper_id)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.wallpaper_id)
        super().mouseDoubleClickEvent(event)


def _purity_color(purity: str) -> str:
    return {"sfw": GREEN, "sketchy": GOLD, "nsfw": RED, "local": BLUE}.get(purity, MUTED)


class CountdownChip(QWidget):
    """Tiny reusable 'auto rotating / paused' status chip for sidebars/headers."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("countdownChip")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(6)
        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 9px; background: transparent;")
        self._label = QLabel("自动轮播 · 运行中")
        self._label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 11px; background: transparent;")
        row.addWidget(self._dot)
        row.addWidget(self._label)

    def set_state(self, running: bool, text: str | None = None) -> None:
        if text is not None:
            self._label.setText(text)
        self._dot.setStyleSheet(
            f"color: {theme_mod.accent() if running else GOLD}; font-size: 9px; background: transparent;"
        )
