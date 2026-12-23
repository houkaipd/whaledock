"""Always-on-bottom desktop bubble for quick wallpaper actions."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import win_utils
from ..resources import app_logo_pixmap
from ..service import AppService
from . import icons
from . import theme as theme_mod

log = logging.getLogger(__name__)


def _rounded_pixmap(source: QPixmap, size: int, radius: float) -> QPixmap:
    """Center-crop *source* into a rounded square for the bubble thumbnail."""
    if source.isNull():
        return source
    scale = 2
    canvas = size * scale
    result = QPixmap(canvas, canvas)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, canvas, canvas), radius * scale, radius * scale)
    painter.setClipPath(clip)
    scaled = source.scaled(
        canvas,
        canvas,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - canvas) // 2)
    y = max(0, (scaled.height() - canvas) // 2)
    painter.drawPixmap(-x, -y, scaled)
    painter.end()
    result.setDevicePixelRatio(scale)
    return result


class DesktopBubble(QWidget):
    """A small desktop-layer pill: favorite, next wallpaper, or dislike.

    It is a non-activating tool window normally placed at the bottom of the
    z-order, so application windows cover it. While Show Desktop raises the
    desktop WorkerW over everything, it temporarily becomes topmost; as soon
    as that WorkerW hides again it returns to the bottom. Position and
    visibility live in ``bubble_ui.json`` next to the WhaleDock database.
    """

    def __init__(self, service: AppService):
        super().__init__(None)
        self.service = service
        self._preferred_visible = True
        self._saved_pos: tuple[int, int] | None = None
        self._state_path = Path(service.data_dir) / "bubble_ui.json"
        self._read_ui_state()
        self._drag_offset: QPoint | None = None
        self._thumb_id = ""
        self._logo = _rounded_pixmap(app_logo_pixmap(72), 38, 12)
        self._shutting_down = False
        self._restoring = False
        self._above_desktop = False
        self._desktop_cover = 0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("WhaleDock 桌面气泡")
        self.setCursor(Qt.CursorShape.SizeAllCursor)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(0)

        self._frame = QFrame(self)
        self._frame.setObjectName("deskBubbleFrame")
        outer.addWidget(self._frame)
        shadow = QGraphicsDropShadowEffect(self._frame)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 150))
        self._frame.setGraphicsEffect(shadow)

        lay = QHBoxLayout(self._frame)
        lay.setContentsMargins(9, 8, 9, 8)
        lay.setSpacing(6)

        self._thumb = QLabel(self._frame)
        self._thumb.setFixedSize(38, 38)
        self._thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumb.setPixmap(self._logo)
        self._thumb.setToolTip("鲸坞桌面气泡 · 拖动可移动")
        lay.addWidget(self._thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        self._fav = self._make_button("bubbleAction", "收藏", 68)
        self._fav.clicked.connect(self._on_favorite)
        self._next = self._make_button("bubbleAction", "换一张", 78)
        self._next.clicked.connect(self._on_next)
        self._dislike = self._make_button("bubbleDanger", "不喜欢", 84)
        self._dislike.clicked.connect(self._on_dislike)
        lay.addWidget(self._fav)
        lay.addWidget(self._next)
        lay.addWidget(self._dislike)

        self._apply_style()
        self.service.current_changed.connect(self.refresh)
        self.service.library_changed.connect(self.refresh)
        self.service.busy_changed.connect(self._on_busy)
        self.service.config_changed.connect(self.refresh_theme)
        self.refresh()
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

        # Windows' "Show desktop" sliver / Win+D minimizes or hides ordinary
        # windows, including this tool window. Keep a light watchdog so the
        # bubble returns to the desktop layer while the user is viewing the
        # desktop. It stays hidden when the user explicitly toggles it off.
        self._peek_guard = QTimer(self)
        # Poll faster so the brief WorkerW-over-bubble moment at Show Desktop
        # is at most about one frame. The check is just one WindowFromPoint +
        # visibility query and is skipped entirely when the bubble is hidden.
        self._peek_guard.setInterval(30)
        self._peek_guard.timeout.connect(self._guard_desktop_peek_safe)
        self._peek_guard.start()

    def _make_button(self, object_name: str, text: str, width: int) -> QPushButton:
        button = QPushButton(text, self._frame)
        button.setObjectName(object_name)
        button.setFixedSize(width, 34)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setIconSize(QSize(14, 14))
        return button

    def _apply_style(self) -> None:
        accent = theme_mod.accent_bright()
        self._frame.setStyleSheet(
            f"""
            QFrame#deskBubbleFrame {{
                background-color: rgba(12, 19, 25, 0.96);
                border: 1px solid rgba(92, 227, 214, 0.34);
                border-radius: 23px;
            }}
            QLabel {{
                background: #10181e;
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 12px;
                padding: 0px;
            }}
            QPushButton#bubbleAction, QPushButton#bubbleDanger {{
                background-color: rgba(255, 255, 255, 0.055);
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 12px;
                color: #e9f2f5;
                padding: 0px 7px;
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#bubbleAction:hover {{
                background-color: rgba(255, 255, 255, 0.12);
                border-color: {accent};
            }}
            QPushButton#bubbleAction:pressed {{
                background-color: rgba(53, 203, 191, 0.24);
            }}
            QPushButton#bubbleDanger {{
                color: #f2a6aa;
            }}
            QPushButton#bubbleDanger:hover {{
                background-color: rgba(226, 117, 122, 0.20);
                border-color: rgba(226, 117, 122, 0.68);
                color: #ffd6d8;
            }}
            QPushButton#bubbleDanger:pressed {{
                background-color: rgba(226, 117, 122, 0.30);
            }}
            QPushButton:disabled {{
                color: rgba(233, 242, 245, 0.34);
                background-color: rgba(255, 255, 255, 0.025);
                border-color: rgba(255, 255, 255, 0.04);
            }}
            """
        )
        self._fav.setIcon(icons.heart_icon(False, 14))
        self._next.setIcon(icons.icon("next", "#dbe7ea", 14))
        self._dislike.setIcon(icons.icon("thumb-down", "#f2a6aa", 14))
        self.refresh()

    def refresh_theme(self, *_args) -> None:
        # MainWindow also listens to config_changed to configure the global
        # palette; run after that slot so the accent picked up is the new one.
        QTimer.singleShot(0, self._apply_style)

    # ------------------------------------------------------------------ actions
    def _on_favorite(self) -> None:
        current = self.service.current
        if current is None or self.service.busy:
            return
        self.service.toggle_favorite(current.id)
        self.refresh()

    def _on_next(self) -> None:
        self.service.manual_next()

    def _on_dislike(self) -> None:
        self.service.dislike_current()
        self.refresh()

    def _on_busy(self, *_args) -> None:
        self.refresh()

    def refresh(self, *_args) -> None:
        if not hasattr(self, "_fav"):
            return
        svc = self.service
        current = svc.current
        busy = bool(svc.busy)
        has_current = current is not None
        favorite = bool(has_current and current.favorite)
        self._fav.setEnabled(has_current and not busy)
        self._fav.setText("已收藏" if favorite else "收藏")
        self._fav.setIcon(icons.heart_icon(favorite, 14))
        self._fav.setToolTip("取消收藏当前壁纸" if favorite else "收藏当前壁纸（不占普通库上限）")
        self._next.setEnabled(not busy)
        self._next.setToolTip("换下一张（按当前轮播规则）")
        self._dislike.setEnabled(has_current and not busy)
        self._dislike.setToolTip("换下一张，并把当前这张从图库和磁盘删除；Wallhaven 图不会自动再抓回")

        thumb_key = current.id if current is not None else "__logo__"
        if thumb_key != self._thumb_id:
            self._set_thumbnail(current)
            self._thumb_id = thumb_key
        if current is not None:
            self._thumb.setToolTip(f"当前壁纸：{current.title}\n按住气泡空白处可拖动；普通窗口会盖住我")
            self.setToolTip(f"鲸坞桌面气泡 · 当前：{current.title}")
        else:
            self._thumb.setToolTip("鲸坞桌面气泡 · 目前没有当前壁纸，拖我可移动")
            self.setToolTip("鲸坞桌面气泡 · 目前没有当前壁纸")

    def _set_thumbnail(self, current) -> None:
        pixmap = QPixmap()
        if current is not None:
            try:
                thumb = self.service.repo.thumbnail_path(current.id)
                if not thumb.is_file():
                    generated = self.service.repo.ensure_thumbnail(current)
                    if generated is not None:
                        thumb = Path(generated)
                if thumb.is_file():
                    pixmap = QPixmap(str(thumb))
                if pixmap.isNull():
                    original = self.service.repo.path_for(current)
                    if original.is_file():
                        pixmap = QPixmap(str(original))
            except Exception:
                log.exception("could not load bubble thumbnail")
        if pixmap.isNull():
            pixmap = app_logo_pixmap(76)
        self._thumb.setPixmap(_rounded_pixmap(pixmap, 38, 12))

    # ----------------------------------------------------------- position/state
    def _read_ui_state(self) -> None:
        try:
            raw = json.loads(self._state_path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        if isinstance(raw.get("visible"), bool):
            self._preferred_visible = raw["visible"]
        pos = raw.get("pos")
        if isinstance(pos, list) and len(pos) == 2 and all(isinstance(v, (int, float)) for v in pos):
            self._saved_pos = (int(pos[0]), int(pos[1]))

    def _save_ui_state(self) -> None:
        data = {"visible": bool(self._preferred_visible), "pos": [int(self.x()), int(self.y())]}
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            os.replace(tmp, self._state_path)
        except OSError:
            log.exception("could not save bubble position")

    @property
    def preferred_visible(self) -> bool:
        return self._preferred_visible

    def set_bubble_visible(self, visible: bool) -> None:
        self._preferred_visible = bool(visible)
        if self._preferred_visible:
            self._place_if_needed()
            self.show()
            self._restack()
        else:
            if os.name == "nt":
                win_utils.set_window_topmost(int(self.winId()), False)
            self._above_desktop = False
            self._desktop_cover = 0
            self.hide()
        self._save_ui_state()

    def apply_saved_visibility(self) -> None:
        if self._preferred_visible:
            self.set_bubble_visible(True)

    def _default_pos(self) -> QPoint:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return QPoint(80, 80)
        area = screen.availableGeometry()
        return QPoint(area.right() - self.width() - 26, area.bottom() - self.height() - 26)

    def _pos_on_a_screen(self, x: int, y: int) -> bool:
        rect = QRect(QPoint(x, y), self.size())
        for screen in QGuiApplication.screens():
            area = screen.availableGeometry()
            # Require a meaningful part of the bubble to be on screen.
            overlap = area.intersected(rect)
            if overlap.width() >= 100 and overlap.height() >= 40:
                return True
        return False

    def _place_if_needed(self) -> None:
        self.adjustSize()
        self.setFixedSize(self.sizeHint())
        if self._saved_pos is not None and self._pos_on_a_screen(*self._saved_pos):
            self.move(*self._saved_pos)
        else:
            self.move(self._default_pos())

    def _restack(self) -> None:
        if not self.isVisible():
            return
        try:
            self.lower()
        except Exception:
            pass
        try:
            if os.name == "nt":
                if self._above_desktop and self._desktop_cover and win_utils.is_window_visible(self._desktop_cover):
                    if not win_utils.is_window_topmost(int(self.winId())):
                        win_utils.set_window_topmost(int(self.winId()), True)
                    return
                self._above_desktop = False
                self._desktop_cover = 0
                win_utils.set_window_topmost(int(self.winId()), False)
                win_utils.send_window_to_bottom(int(self.winId()))
                self._check_desktop_cover()
        except Exception:
            log.debug("could not lower bubble natively", exc_info=True)

    # --------------------------------------------------------------- window events
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._restack)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._preferred_visible and not self._shutting_down:
            QTimer.singleShot(0, self._restore_after_desktop_peek)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self._preferred_visible
            and not self._shutting_down
            and self.isMinimized()
        ):
            QTimer.singleShot(0, self._restore_after_desktop_peek)

    def _guard_desktop_peek_safe(self) -> None:
        try:
            self._guard_desktop_peek()
        except Exception:
            log.exception("bubble desktop peek guard failed")

    def _guard_desktop_peek(self) -> None:
        if self._shutting_down or not self._preferred_visible or self._restoring:
            return
        if self.isMinimized() or not self.isVisible():
            self._restore_after_desktop_peek()
            return
        self._check_desktop_cover()

    def _check_desktop_cover(self) -> None:
        """Handle Windows Show Desktop raising a visible WorkerW above us.

        ToggleDesktop on current Windows builds does not minimize our tool
        window; it raises the desktop WorkerW above all non-topmost windows.
        Detect that by asking which root window owns the pixel at our center.
        If it is the desktop, temporarily raise the bubble above it; as soon as
        that WorkerW is hidden again (another app opened / Show Desktop
        toggled back), return the bubble to the bottom of the normal z-order.
        """
        if (
            os.name != "nt"
            or self._shutting_down
            or self._restoring
            or not self._preferred_visible
            or not self.isVisible()
        ):
            return
        hwnd = int(self.winId())
        foreground = win_utils.foreground_root_window()
        foreground_class = win_utils.window_class_name(foreground) if foreground else ""
        # Do not trust _above_desktop alone: if the user opens an app directly
        # from Show Desktop, the foreground changes to that app even though a
        # WorkerW may still be visible below it. In that case the bubble must
        # stop being topmost immediately, or it would float above all apps.
        if foreground and foreground != hwnd and foreground_class not in {
            "WorkerW",
            "Progman",
            "Shell_TrayWnd",
            "Shell_SecondaryTrayWnd",
        }:
            if win_utils.is_window_topmost(hwnd) or self._above_desktop:
                self._above_desktop = False
                self._desktop_cover = 0
                win_utils.set_window_topmost(hwnd, False)
                win_utils.send_window_to_bottom(hwnd)
            return

        if self._above_desktop and self._desktop_cover and win_utils.is_window_visible(self._desktop_cover):
            if not win_utils.is_window_topmost(hwnd):
                win_utils.set_window_topmost(hwnd, True)
            return
        center = self.mapToGlobal(self.rect().center())
        cover = win_utils.desktop_window_at(center.x(), center.y())
        if cover:
            if win_utils.set_window_topmost(hwnd, True):
                self._desktop_cover = cover
                self._above_desktop = True
        elif self._above_desktop:
            self._above_desktop = False
            self._desktop_cover = 0
            win_utils.set_window_topmost(hwnd, False)
            win_utils.send_window_to_bottom(hwnd)

    def _restore_after_desktop_peek(self) -> None:
        if self._shutting_down or not self._preferred_visible or self._restoring:
            return
        if not self.isMinimized() and self.isVisible():
            return
        self._restoring = True
        try:
            if self.isMinimized():
                self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            if not self.isVisible():
                self.show()
            self._restack()
        finally:
            self._restoring = False

    def prepare_quit(self) -> None:
        """Stop auto-restoring before MainWindow hides the bubble on exit."""
        self._shutting_down = True
        if os.name == "nt":
            win_utils.set_window_topmost(int(self.winId()), False)
        try:
            self._peek_guard.stop()
        except Exception:
            pass
        self.hide()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and bool(event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            self._place_if_needed_on_release()
            self._save_ui_state()
            self._restack()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _place_if_needed_on_release(self) -> None:
        # Keep the bubble reachable if it was dragged mostly off every screen.
        if not self._pos_on_a_screen(self.x(), self.y()):
            self.move(self._default_pos())
