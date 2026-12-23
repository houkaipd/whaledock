"""Discover: preview Wallhaven candidates using the current fetch filters."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..service import AppService, friendly_error
from ..sourcing import DiscoveryResult
from . import icons
from .detail_panel import DetailPanel
from .theme import ACCENT, BORDER, GOLD, MUTED, MUTED_2, TEXT, TEXT_SOFT
from .thumbnails import ThumbnailLoader
from .widgets import (
    EmptyState,
    FlowLayout,
    WallpaperCard,
    clear_layout,
    make_page_header,
)

log = logging.getLogger(__name__)


class DiscoverPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._items: list[dict[str, Any]] = []
        self._cards: dict[str, WallpaperCard] = {}
        self._selected_id: str | None = None
        self._page = 0
        self._has_more = False
        self._loading = False
        self._loading_more = False
        self._generation = 0
        self._loaded_signature: tuple[Any, ...] | None = None
        self._initialized = False
        self._error_message = ""
        self._thumb_loader = ThumbnailLoader(service, self)
        self._thumb_loader.loaded.connect(self._on_thumb_loaded)
        self._build_ui()
        self._thumb_loader.failed.connect(lambda wid: None)
        self.service.config_changed.connect(self._on_config_changed)
        self.service.library_changed.connect(self._on_library_changed)
        self._sync_filter_summary()
        self._update_stale_banner()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        header_right = QHBoxLayout()
        header_right.setContentsMargins(0, 0, 0, 0)
        header_right.setSpacing(8)
        edit_btn = QPushButton("调整筛选")
        edit_btn.setProperty("variant", "secondary")
        edit_btn.setIcon(icons.icon("rules", TEXT, 15))
        edit_btn.setIconSize(QSize(15, 15))
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.clicked.connect(lambda: self.navigate_requested.emit("rules"))
        header_right.addWidget(edit_btn)
        site_btn = QPushButton("Wallhaven 原站")
        site_btn.setProperty("variant", "secondary")
        site_btn.setIcon(icons.icon("globe", TEXT, 15))
        site_btn.setIconSize(QSize(15, 15))
        site_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(C.SITE_BASE + "/hot")))
        header_right.addWidget(site_btn)
        header_wrap = QWidget()
        header_wrap.setLayout(header_right)
        layout.addWidget(
            make_page_header(
                "发现",
                "用当前筛选在 Wallhaven 预览候选；这里只负责逛，不会自动入库或换桌面。",
                header_wrap,
            )
        )

        # Filter summary + refresh.
        summary_frame = QFrame()
        summary_frame.setObjectName("cardSoft")
        summary_layout = QHBoxLayout(summary_frame)
        summary_layout.setContentsMargins(14, 10, 12, 10)
        summary_layout.setSpacing(10)
        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        self._filter_summary = QLabel("")
        self._filter_summary.setTextFormat(Qt.TextFormat.PlainText)
        self._filter_summary.setWordWrap(True)
        self._filter_summary.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12px; font-weight: 600;")
        self._tag_summary = QLabel("")
        self._tag_summary.setTextFormat(Qt.TextFormat.PlainText)
        self._tag_summary.setWordWrap(True)
        self._tag_summary.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        text_col.addWidget(self._filter_summary)
        text_col.addWidget(self._tag_summary)
        summary_layout.addLayout(text_col, 1)
        self._refresh_btn = QPushButton("刷新候选")
        self._refresh_btn.setProperty("variant", "primary")
        self._refresh_btn.setIcon(icons.icon("refresh", "#061415", 15))
        self._refresh_btn.setIconSize(QSize(15, 15))
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.refresh_search)
        summary_layout.addWidget(self._refresh_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(summary_frame)

        self._stale_banner = QLabel("筛选条件更新了，点右侧「刷新候选」应用新条件。")
        self._stale_banner.setWordWrap(True)
        self._stale_banner.setStyleSheet(
            f"background: #2d2a1d; color: #e4d08b; border: 1px solid #5a4e2c; border-radius: 9px; padding: 7px 10px; font-size: 11.5px;"
        )
        self._stale_banner.hide()
        layout.addWidget(self._stale_banner)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        self._stack = QStackedWidget()
        self._stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        body.addWidget(self._stack, 1)

        # Page 0: results.
        self._results_page = QWidget()
        rv = QVBoxLayout(self._results_page)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        self._scroll.setWidget(content)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 2, 6, 10)
        content_layout.setSpacing(0)
        self._grid_host = QWidget()
        self._grid_host.setObjectName("scrollContent")
        self._flow = FlowLayout(self._grid_host, spacing=14)
        content_layout.addWidget(self._grid_host)
        content_layout.addStretch(1)
        rv.addWidget(self._scroll, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 4, 0)
        bottom.setSpacing(10)
        self._results_info = QLabel("")
        self._results_info.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        bottom.addWidget(self._results_info)
        bottom.addStretch(1)
        self._more_btn = QPushButton("加载更多")
        self._more_btn.setProperty("variant", "secondary")
        self._more_btn.setIcon(icons.icon("chevron-down", TEXT_SOFT, 14))
        self._more_btn.setIconSize(QSize(14, 14))
        self._more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more_btn.clicked.connect(self.load_more)
        bottom.addWidget(self._more_btn)
        rv.addLayout(bottom)
        self._stack.addWidget(self._results_page)

        # Page 1: loading / empty / error message.
        self._message_page = QWidget()
        self._message_layout = QVBoxLayout(self._message_page)
        self._message_layout.setContentsMargins(0, 0, 0, 0)
        self._message_layout.setSpacing(0)
        self._stack.addWidget(self._message_page)
        self._stack.setCurrentIndex(1)

        self._detail = DetailPanel(self.service)
        self._detail.closed.connect(self._on_detail_closed)
        body.addWidget(self._detail, 0)
        layout.addLayout(body, 1)

    # ------------------------------------------------------------------ state
    def _signature(self) -> tuple[Any, ...]:
        c = self.service.config
        return (
            tuple(c.categories),
            tuple(c.purity),
            c.min_resolution,
            c.ratio,
            c.color,
            c.sorting,
            c.order,
            c.top_range,
            c.prefer_4k,
            tuple(c.include_tags),
            tuple(c.exclude_tags),
            c.tag_match,
            c.tag_filter_override,
            c.tag_min_resolution,
            c.tag_ratio,
            c.tag_prefer_4k,
            c.tag_prefer_landscape,
        )

    def _sync_filter_summary(self) -> None:
        c = self.service.config
        cats = " + ".join(C.CATEGORY_LABELS[k] for k in C.CATEGORIES if k in c.categories)
        purs = " + ".join(C.PURITY_LABELS[k] for k in C.PURITIES if k in c.purity)
        sort_label = dict(C.SORT_OPTIONS).get(c.sorting, c.sorting)
        arrow = "↓" if c.order == "desc" else "↑"
        parts = [cats, purs]
        if c.include_tags:
            if c.tag_filter_override:
                parts.append(f"标签档 ≥{c.tag_min_resolution.replace('x', '×')}")
                parts.append((c.tag_ratio or "不限比例").replace("x", ":"))
            else:
                parts.append(f"≥{c.min_resolution.replace('x', '×')}")
                parts.append((c.ratio or "不限比例").replace("x", ":"))
        else:
            parts.append(f"≥{c.min_resolution.replace('x', '×')}")
            parts.append((c.ratio or "不限比例").replace("x", ":"))
        parts.append(f"{sort_label}{arrow}")
        self._filter_summary.setText("  ·  ".join(parts))
        tag_text = self.service.tag_summary()
        if c.include_tags:
            tag_text += "  ·  标签按独立筛选（修改右上方「调整筛选」）" if c.tag_filter_override else "  ·  沿用主筛选"
        if c.exclude_tags:
            tag_text += "  ·  排除：" + "、".join(c.exclude_tags)
        self._tag_summary.setText(tag_text)

    def _update_stale_banner(self) -> None:
        if not hasattr(self, "_stale_banner"):
            return
        stale = self._loaded_signature is not None and self._loaded_signature != self._signature()
        self._stale_banner.setVisible(stale)

    def _on_config_changed(self) -> None:
        self._sync_filter_summary()
        self._update_stale_banner()

    # ------------------------------------------------------------------ searching
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._initialized:
            self._initialized = True
            QTimer.singleShot(50, self.refresh_search)
        elif self._loaded_signature is not None and self._loaded_signature != self._signature():
            self.refresh_search()

    def refresh_search(self) -> None:
        if self._loading:
            return
        self._generation += 1
        generation = self._generation
        self._loading = True
        self._loading_more = False
        self._error_message = ""
        self._items = []
        self._cards = {}
        self._selected_id = None
        self._page = 0
        self._has_more = False
        self._detail.clear()
        self._sync_filter_summary()
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("正在搜索…")
        self._show_message("refresh", "正在看看 Wallhaven…", "按当前筛选拉取候选，很快就好。")
        self.service.search_discovery_async(
            1,
            lambda result: self._on_search_done(result, generation, 1, replace=True),
            lambda error: self._on_search_error(error, generation, 1),
        )

    def load_more(self) -> None:
        if self._loading or self._loading_more or not self._has_more:
            return
        self._loading_more = True
        generation = self._generation
        next_page = self._page + 1
        self._more_btn.setEnabled(False)
        self._more_btn.setText("正在加载…")
        self.service.search_discovery_async(
            next_page,
            lambda result: self._on_search_done(result, generation, next_page, replace=False),
            lambda error: self._on_search_error(error, generation, next_page, load_more=True),
        )

    def _on_search_done(
        self, result: DiscoveryResult, generation: int, page: int, *, replace: bool
    ) -> None:
        if generation != self._generation:
            return
        self._loading = False
        self._loading_more = False
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("刷新候选")
        if replace:
            self._items = list(result.items)
        else:
            known = {str(i.get("id")) for i in self._items}
            for item in result.items:
                if str(item.get("id")) not in known:
                    self._items.append(item)
                    known.add(str(item.get("id")))
        self._page = result.page
        self._has_more = result.has_more
        self._loaded_signature = self._signature()
        self._update_stale_banner()
        if not self._items:
            self._show_message(
                "search",
                "这次没有找到候选",
                "当前筛选可能太严格了。去「调整筛选」里放宽分辨率、比例或减少标签，再回来刷新。",
                "调整筛选",
                lambda: self.navigate_requested.emit("rules"),
            )
            return
        self._stack.setCurrentIndex(0)
        self._render_results(reset_scroll=replace)

    def _on_search_error(
        self, error: BaseException, generation: int, page: int, *, load_more: bool = False
    ) -> None:
        if generation != self._generation:
            return
        self._loading = False
        self._loading_more = False
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("刷新候选")
        self._error_message = friendly_error(error)
        log.warning("discover search failed: %s", self._error_message)
        if load_more and self._items:
            self._more_btn.setEnabled(True)
            self._more_btn.setText("加载更多")
            self.service.notice.emit("加载更多失败：" + self._error_message, "error")
            return
        self._show_message(
            "info",
            "搜索没有成功",
            self._error_message,
            "再试一次",
            self.refresh_search,
        )

    def _show_message(
        self,
        icon_name: str,
        title: str,
        body: str,
        button_text: str | None = None,
        callback=None,
    ) -> None:
        clear_layout(self._message_layout)
        state = EmptyState(icon_name, title, body, button_text)
        if state.button is not None and callback is not None:
            state.button.clicked.connect(callback)
        self._message_layout.addWidget(state)
        self._stack.setCurrentIndex(1)

    # ------------------------------------------------------------------ results rendering
    def _render_results(self, *, reset_scroll: bool = False) -> None:
        if not self._items:
            return
        scroll_value = 0 if reset_scroll else self._scroll.verticalScrollBar().value()
        clear_layout(self._flow)
        self._cards = {}
        for item in self._items:
            wid = str(item.get("id") or "")
            if not wid:
                continue
            wp = self.service.db.get(wid)
            card = WallpaperCard(
                wallpaper_id=wid,
                title=wp.title if wp and wp.tags_loaded else f"Wallhaven #{wid}",
                resolution=str(item.get("resolution") or "—"),
                category=str(item.get("category") or "general"),
                purity=str(item.get("purity") or "sfw"),
                favorite=bool(wp and wp.favorite),
                selected=wid == self._selected_id,
            )
            pm = self._thumb_loader.get(wid)
            if pm is not None:
                card.set_image_pixmap(pm)
            else:
                url = self._thumb_loader.thumb_url(item)
                if url:
                    self._thumb_loader.load(wid, url)
            card.clicked.connect(self._on_card_clicked)
            card.favorite_clicked.connect(self._on_favorite_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            self._flow.addWidget(card)
            self._cards[wid] = card
        self._flow.activate()
        self._grid_host.adjustSize()
        count = len(self._items)
        self._results_info.setText(
            f"已载入 {count} 张候选" + ("" if self._has_more else " · 没有更多了")
        )
        self._more_btn.setVisible(self._has_more)
        self._more_btn.setEnabled(True)
        self._more_btn.setText("加载更多")
        target = 0 if reset_scroll else scroll_value
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(target))

    def _on_thumb_loaded(self, wallpaper_id: str, pixmap: QPixmap) -> None:
        card = self._cards.get(wallpaper_id)
        if card is not None:
            card.set_image_pixmap(pixmap)
        if self._selected_id == wallpaper_id:
            self._detail.update_thumb(wallpaper_id, pixmap)

    # ------------------------------------------------------------------ actions
    def _find_item(self, wallpaper_id: str) -> dict[str, Any] | None:
        for item in self._items:
            if str(item.get("id")) == wallpaper_id:
                return item
        return None

    def _on_card_clicked(self, wallpaper_id: str) -> None:
        item = self._find_item(wallpaper_id)
        if item is None:
            return
        self._selected_id = wallpaper_id
        for wid, card in self._cards.items():
            card.set_selected(wid == wallpaper_id)
        self._detail.show_discovery(
            item,
            thumb_pixmap=self._thumb_loader.get(wallpaper_id),
        )

    def _on_detail_closed(self) -> None:
        self._selected_id = None
        for card in self._cards.values():
            card.set_selected(False)

    def _on_favorite_clicked(self, wallpaper_id: str) -> None:
        wp = self.service.db.get(wallpaper_id)
        if wp is not None:
            self.service.toggle_favorite(wallpaper_id)
            return
        item = self._find_item(wallpaper_id)
        if item is not None:
            self.service.import_discovery_item(item, favorite=True)

    def _on_card_double_clicked(self, wallpaper_id: str) -> None:
        item = self._find_item(wallpaper_id)
        if item is None:
            return
        if self.service.busy:
            self.service.notice.emit("正在忙呢，等这次操作完成再换。", "info")
            return
        self.service.import_discovery_item(item, set_now=True)

    def _on_library_changed(self) -> None:
        # Update hearts and titles in place; DetailPanel updates itself.
        for wid, card in self._cards.items():
            wp = self.service.db.get(wid)
            card.set_favorite(bool(wp and wp.favorite))
            if wp is not None and wp.tags_loaded:
                card.set_title(wp.title)
