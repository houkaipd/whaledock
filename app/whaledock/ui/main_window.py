"""Main window: sidebar, pages, tray integration and transient toasts."""

from __future__ import annotations

import logging
from pathlib import Path
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..resources import app_icon, app_logo_pixmap
from ..service import AppService, friendly_error
from ..win_utils import set_dark_titlebar
from . import icons
from . import theme as theme_mod
from .background import BackgroundRoot, FrostedFrame
from .bubble import DesktopBubble
from .dashboard import DashboardPage
from .discover import DiscoverPage
from .library import LibraryPage
from .rules import RulesPage
from .settings import SettingsPage
from .theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG,
    GOLD,
    GREEN,
    MUTED,
    MUTED_2,
    RED,
    TEXT,
    TEXT_SOFT,
    format_countdown,
    repolish,
)
from .widgets import EmptyState, NavButton, make_icon_button

log = logging.getLogger(__name__)


class Toast(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setMaximumWidth(680)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 16, 10)
        lay.setSpacing(9)
        self._icon = QLabel()
        self._icon.setFixedSize(18, 18)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._text = QLabel("")
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setWordWrap(True)
        self._text.setStyleSheet(f"color: {TEXT}; font-size: 12.5px;")
        lay.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._text, 1)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 150))
        self.setGraphicsEffect(shadow)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(3800)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, level: str, parent: QWidget) -> None:
        level = level if level in {"info", "success", "error"} else "info"
        self.setProperty("level", level)
        repolish(self)
        icon_name = {"info": "info", "success": "check", "error": "x"}.get(level, "info")
        color = {"info": theme_mod.accent_bright(), "success": GREEN, "error": "#f09196"}.get(
            level, theme_mod.accent_bright()
        )
        self._icon.setPixmap(icons.pixmap(icon_name, color, 16))
        self._text.setText(text)
        self.adjustSize()
        self.reposition(parent)
        self.show()
        self.raise_()
        self._timer.start()

    def reposition(self, parent: QWidget) -> None:
        self.adjustSize()
        sidebar = 214
        area_width = max(self.width(), parent.width() - sidebar)
        x = sidebar + (area_width - self.width()) // 2
        y = parent.height() - self.height() - 24
        self.move(max(8, x), max(8, y))


class MainWindow(QMainWindow):
    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._really_quit = False
        self._tray_notice_shown = False
        self._dark_title_done = False
        self._current_page = "dashboard"
        self._nav_buttons: dict[str, NavButton] = {}
        self._tray_actions: dict[str, QAction] = {}
        self.tray: QSystemTrayIcon | None = None
        self._bubble: DesktopBubble | None = None

        self.setWindowTitle(C.APP_TITLE)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1140, 720)
        self.resize(1440, 860)
        self.setAcceptDrops(True)
        theme_mod.configure_theme(self.service.config.theme_accent, self.service.config.glass_mode)
        theme_mod.refresh_stylesheet(QApplication.instance())
        self._build_ui()
        self._build_toast()
        self._build_bubble()
        self._build_tray()
        if self._bubble is not None:
            self._bubble.apply_saved_visibility()
        self._connect_signals()
        self._update_background()
        self._apply_theme_from_config(force=True)
        QTimer.singleShot(0, self._migrate_wallpaper_display)
        self._center_on_screen()
        self._navigate("dashboard", refresh=True)

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(500)
        self._ui_timer.timeout.connect(self._update_sidebar_status)
        self._ui_timer.start()
        self._update_sidebar_status()

    # ------------------------------------------------------------------ UI building
    def _build_ui(self) -> None:
        root = BackgroundRoot()
        self._bg_root = root
        self.setCentralWidget(root)
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        sidebar = FrostedFrame(radius=0, tint=0.86)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(214)
        row.addWidget(sidebar)
        sv = QVBoxLayout(sidebar)
        sv.setContentsMargins(14, 20, 14, 14)
        sv.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 4, 0)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(46, 46)
        logo.setPixmap(app_logo_pixmap(46))
        logo.setStyleSheet("background: transparent;")
        brand.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        name = QLabel("鲸坞")
        name.setObjectName("brandName")
        sub = QLabel("Wallhaven 壁纸管家")
        sub.setObjectName("brandSub")
        titles.addWidget(name)
        titles.addWidget(sub)
        brand.addLayout(titles, 1)
        sv.addLayout(brand)
        sv.addSpacing(22)

        nav = QVBoxLayout()
        nav.setSpacing(5)
        for key, icon_name, label in (
            ("dashboard", "dashboard", "轮播台"),
            ("library", "library", "壁纸库"),
            ("discover", "discover", "发现"),
            ("rules", "rules", "抓取与轮播"),
            ("settings", "settings", "设置"),
        ):
            button = NavButton(icon_name, label)
            button.setToolTip({"dashboard": "当前壁纸、倒计时与快捷操作", "library": "本地壁纸和收藏", "discover": "预览 Wallhaven 候选", "rules": "筛选、标签与轮播模式", "settings": "仓库、密钥与开机自启"}[key])
            button.clicked.connect(lambda _=False, k=key: self._navigate(k))
            nav.addWidget(button)
            self._nav_buttons[key] = button
        sv.addLayout(nav)
        sv.addStretch(1)

        status_card = FrostedFrame(radius=13, tint=0.72)
        sc = QVBoxLayout(status_card)
        sc.setContentsMargins(12, 10, 12, 10)
        sc.setSpacing(4)
        row_status = QHBoxLayout()
        row_status.setContentsMargins(0, 0, 0, 0)
        row_status.setSpacing(6)
        self._side_dot = QLabel("●")
        self._side_dot.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 8px;")
        self._side_status = QLabel("自动轮播 · 运行中")
        self._side_status.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 11.5px; font-weight: 600;")
        row_status.addWidget(self._side_dot)
        row_status.addWidget(self._side_status)
        row_status.addStretch(1)
        sc.addLayout(row_status)
        self._side_sub = QLabel("下次更换 --:--")
        self._side_sub.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        sc.addWidget(self._side_sub)
        sv.addWidget(status_card)
        sv.addSpacing(2)

        quit_btn = QPushButton("退出鲸坞")
        quit_btn.setProperty("variant", "ghost")
        quit_btn.setIcon(icons.icon("power", MUTED, 15))
        quit_btn.setIconSize(QSize(15, 15))
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.clicked.connect(self.quit_app)
        sv.addWidget(quit_btn)
        version = QLabel(f"v{C.APP_VERSION}  ·  本地运行")
        version.setStyleSheet(f"color: {MUTED_2}; font-size: 10px;")
        version.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        sv.addWidget(version)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        row.addWidget(self.stack, 1)

        self.dashboard = DashboardPage(service=self.service)
        self.library = LibraryPage(service=self.service)
        self.discover = DiscoverPage(service=self.service)
        self.rules = RulesPage(service=self.service)
        self.settings = SettingsPage(service=self.service)
        self._pages = {
            "dashboard": self.dashboard,
            "library": self.library,
            "discover": self.discover,
            "rules": self.rules,
            "settings": self.settings,
        }
        for page in self._pages.values():
            self.stack.addWidget(page)

    def _build_toast(self) -> None:
        self._toast = Toast(self)

    def _build_bubble(self) -> None:
        self._bubble = DesktopBubble(self.service)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log.info("system tray unavailable; close will quit")
            return
        tray = QSystemTrayIcon(app_icon(), self)
        tray.setToolTip("鲸坞 · Wallhaven 壁纸管家")
        menu = QMenu(self)
        actions = menu.addAction(icons.icon("dashboard", TEXT_SOFT, 16), "打开鲸坞")
        actions.triggered.connect(self.show_from_tray)
        menu.addSeparator()
        next_action = menu.addAction(icons.icon("next", TEXT_SOFT, 16), "换一张")
        next_action.triggered.connect(self._tray_next)
        pause_action = menu.addAction(icons.icon("pause", TEXT_SOFT, 16), "暂停轮播")
        pause_action.triggered.connect(self._tray_toggle_pause)
        fav_action = menu.addAction(icons.icon("heart", TEXT_SOFT, 16), "收藏当前")
        fav_action.triggered.connect(self._tray_favorite)
        bubble_action = menu.addAction(icons.icon("image", TEXT_SOFT, 16), "显示桌面气泡")
        bubble_action.setCheckable(True)
        bubble_action.setChecked(bool(self._bubble is not None and self._bubble.preferred_visible))
        bubble_action.toggled.connect(self._tray_set_bubble_visible)
        menu.addSeparator()
        quit_action = menu.addAction(icons.icon("power", MUTED, 16), "退出鲸坞")
        quit_action.triggered.connect(self.quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray
        self._tray_actions = {
            "next": next_action,
            "pause": pause_action,
            "favorite": fav_action,
            "bubble": bubble_action,
        }
        self._update_tray_actions()

    def _tray_set_bubble_visible(self, checked: bool) -> None:
        if self._bubble is not None:
            self._bubble.set_bubble_visible(bool(checked))

    def _connect_signals(self) -> None:
        self.service.notice.connect(self._on_notice)
        self.service.paused_changed.connect(lambda _: self._update_tray_actions())
        self.service.config_changed.connect(self._on_config_or_state_changed)
        self.service.current_changed.connect(self._on_current_or_busy_changed)
        self.service.busy_changed.connect(self._on_current_or_busy_changed)
        self.service.library_changed.connect(self._on_current_or_busy_changed)
        self.dashboard.navigate_requested.connect(self._on_navigate_request)
        self.library.navigate_requested.connect(self._on_navigate_request)
        self.discover.navigate_requested.connect(self._on_navigate_request)
        self.rules.navigate_requested.connect(self._on_navigate_request)
        self.service.config_changed.connect(self._update_background)
        self.service.config_changed.connect(self._apply_theme_from_config)
        self.service.schedule_changed.connect(self._on_schedule_changed)
        self.service.current_changed.connect(self._update_background)
        self.service.library_changed.connect(self._update_background)

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(self.width(), max(1140, area.width() - 100))
        height = min(self.height(), max(720, area.height() - 100))
        self.resize(width, height)
        self.move(area.x() + max(0, (area.width() - width) // 2), area.y() + max(0, (area.height() - height) // 2))

    # ------------------------------------------------------------------ navigation
    def _migrate_wallpaper_display(self) -> None:
        """One-time upgrade: apply the new auto display mode to the current wallpaper.

        Older versions could only fill the screen. On the first 1.2 launch the
        meta key is absent, so re-apply once quietly; after that the record
        exists and this is a no-op.
        """
        try:
            if self.service.current is None or self.service.busy:
                return
            if self.service.db.get_meta("last_wallpaper_fit_mode") is not None:
                return
            self.service.reapply_current_wallpaper(notify=False)
        except Exception:
            log.exception("wallpaper display migration failed")

    def _update_background(self, *_args) -> None:
        if not hasattr(self, "_bg_root"):
            return
        cfg = self.service.config
        image_path = None
        if cfg.background_mode == "wallpaper":
            wp = self.service.db.get(cfg.background_wallpaper_id)
            if wp is not None:
                candidate = self.service.repo.path_for(wp)
                if candidate.is_file():
                    image_path = candidate
        elif cfg.background_mode == "current":
            current = self.service.current
            if current is not None:
                candidate = self.service.repo.path_for(current)
                if candidate.is_file():
                    image_path = candidate
        self._bg_root.set_sources(
            cfg.background_preset,
            image_path,
            dim=cfg.background_dim,
            blur=cfg.background_blur,
        )
        avg_changed = theme_mod.set_background_rgb(self._bg_root.renderer.average_color())
        if avg_changed and theme_mod.glass_mode() == "background":
            theme_mod.refresh_stylesheet(QApplication.instance())
            self._refresh_theme_ui()

    def _apply_theme_from_config(self, *_args, force: bool = False) -> None:
        cfg = self.service.config
        changed = theme_mod.configure_theme(cfg.theme_accent, cfg.glass_mode)
        if force or changed:
            theme_mod.refresh_stylesheet(QApplication.instance())
            self._refresh_theme_ui()

    def _refresh_theme_ui(self) -> None:
        """Re-tint cached icon pixmaps / custom-painted widgets after a theme change."""
        for button in self._nav_buttons.values():
            button.refresh_theme()
        self.dashboard.refresh_theme()
        self.rules.refresh_theme()
        self.settings.refresh_theme()
        for empty in self.findChildren(EmptyState):
            empty.refresh_theme()
        for panel in self.findChildren(FrostedFrame):
            panel.update()
        if hasattr(self, "_bg_root"):
            self._bg_root.update()
        for widget in QApplication.allWidgets():
            widget.update()
        self._update_sidebar_status()
        self._update_tray_actions()

    def _on_navigate_request(self, key: str) -> None:
        if key == "favorites":
            self.library.show_favorites()
            self._navigate("library")
        else:
            self._navigate(key)

    def _navigate(self, key: str, *, refresh: bool = False) -> None:
        if key not in self._pages:
            key = "dashboard"
        self._current_page = key
        for k, button in self._nav_buttons.items():
            button.setChecked(k == key)
        self.stack.setCurrentWidget(self._pages[key])
        if refresh or key == "dashboard":
            self.dashboard.refresh()
        if refresh or key == "library":
            self.library.refresh()
        if refresh or key == "rules":
            self.rules.refresh()
        if refresh or key == "settings":
            self.settings.refresh()

    def _update_sidebar_status(self) -> None:
        if not hasattr(self, "_side_status"):
            return
        svc = self.service
        cfg = svc.config
        if not cfg.auto_rotate:
            text = "自动轮播已关闭"
            sub = "在「抓取与轮播」里开启"
            color = MUTED
        elif svc.paused:
            text = "自动轮播 · 已暂停"
            sub = "在轮播台点「继续轮播」"
            color = GOLD
        elif svc.busy:
            text = "正在处理…"
            sub = svc.busy_reason or "稍等一下"
            color = theme_mod.accent_bright()
        else:
            text = "自动轮播 · 运行中"
            secs = svc.countdown_seconds()
            sub = "下次更换 " + format_countdown(secs)
            color = theme_mod.accent()
        self._side_status.setText(text)
        self._side_sub.setText(sub)
        self._side_dot.setStyleSheet(f"color: {color}; font-size: 8px;")

    def _update_tray_actions(self) -> None:
        if self.tray is None:
            return
        svc = self.service
        cfg = svc.config
        paused = svc.paused
        pause_action = self._tray_actions.get("pause")
        if pause_action is not None:
            pause_action.setEnabled(bool(cfg.auto_rotate))
            if not cfg.auto_rotate:
                pause_action.setText("自动轮播已关闭")
                pause_action.setIcon(icons.icon("pause", MUTED_2, 16))
            elif paused:
                pause_action.setText("继续轮播")
                pause_action.setIcon(icons.icon("play", TEXT_SOFT, 16))
            else:
                pause_action.setText("暂停轮播")
                pause_action.setIcon(icons.icon("pause", TEXT_SOFT, 16))
        next_action = self._tray_actions.get("next")
        if next_action is not None:
            next_action.setEnabled(not svc.busy)
        fav_action = self._tray_actions.get("favorite")
        if fav_action is not None:
            current = svc.current
            fav_action.setEnabled(current is not None)
            fav_action.setText("取消收藏当前" if current is not None and current.favorite else "收藏当前")
            fav_action.setIcon(icons.heart_icon(bool(current is not None and current.favorite), 16))

    def _on_current_or_busy_changed(self, *_args) -> None:
        self._update_sidebar_status()
        self._update_tray_actions()

    def _on_config_or_state_changed(self, *_args) -> None:
        self._update_sidebar_status()
        self._update_tray_actions()

    def _on_schedule_changed(self) -> None:
        # Light path: only countdown/mode text and status chips need updating.
        self.dashboard.refresh_schedule()
        self.rules.refresh_schedule()
        self._update_sidebar_status()
        self._update_tray_actions()

    # ------------------------------------------------------------------ tray
    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_from_tray()

    def show_from_tray(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _tray_next(self) -> None:
        self.service.manual_next()

    def _tray_toggle_pause(self) -> None:
        self.service.toggle_paused()

    def _tray_favorite(self) -> None:
        current = self.service.current
        if current is None:
            return
        new_value = self.service.toggle_favorite(current.id)
        if self.tray is not None and new_value is not None:
            self.tray.showMessage(
                "鲸坞",
                "已收藏，超过上限也不会被清理。" if new_value else "已取消收藏。",
                QSystemTrayIcon.MessageIcon.Information,
                2600,
            )

    # ------------------------------------------------------------------ notices
    def _on_notice(self, message: str, level: str) -> None:
        if self.isVisible() and not self.isMinimized():
            self._toast.show_message(message, level, self)
        elif self.tray is not None:
            icon = {
                "success": QSystemTrayIcon.MessageIcon.Information,
                "info": QSystemTrayIcon.MessageIcon.Information,
                "error": QSystemTrayIcon.MessageIcon.Warning,
            }.get(level, QSystemTrayIcon.MessageIcon.Information)
            self.tray.showMessage("鲸坞", message, icon, 5000)

    # ------------------------------------------------------------------ window events
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime.hasUrls() and any(url.isLocalFile() for url in mime.urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        self.dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        urls = [url for url in mime.urls() if url.isLocalFile()] if mime.hasUrls() else []
        if not urls:
            event.ignore()
            return
        event.acceptProposedAction()
        if self.service.busy:
            self.service.notice.emit("正在忙呢，等这次操作完成再把本地图片拖进来。", "info")
            return
        paths = [Path(url.toLocalFile()) for url in urls]
        self._navigate("library")
        self.service.import_local_files(paths)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._dark_title_done:
            self._dark_title_done = True
            try:
                set_dark_titlebar(int(self.winId()))
            except Exception:
                pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_toast") and self._toast.isVisible():
            self._toast.reposition(self)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._really_quit:
            self.service.shutdown()
            event.accept()
            return
        if self.tray is not None:
            event.ignore()
            self.hide()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                self.tray.showMessage(
                    "鲸坞还在后台跑",
                    "关窗口只是缩到托盘，仍会按计划抓图和换壁纸。右键托盘图标可以退出。",
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )
            return
        self.quit_app()
        event.accept()

    def quit_app(self) -> None:
        if self._really_quit:
            return
        self._really_quit = True
        try:
            self._ui_timer.stop()
        except Exception:
            pass
        if self._bubble is not None:
            try:
                self._bubble.prepare_quit()
            except Exception:
                pass
        if self.tray is not None:
            self.tray.hide()
        self.service.shutdown()
        self.close()
        QApplication.instance().quit()
