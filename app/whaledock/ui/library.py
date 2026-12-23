"""Local wallpaper library, favourites filter and detail management."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..database import Wallpaper
from ..repository import format_bytes
from ..service import AppService, friendly_error
from . import icons
from .detail_panel import DetailPanel
from .dialogs import confirm
from .theme import ACCENT, BORDER, MUTED, MUTED_2, TEXT
from .widgets import (
    EmptyState,
    FlowLayout,
    WallpaperCard,
    clear_layout,
    make_page_header,
)


class LibraryPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._filter_key = "all"
        self._search_text = ""
        self._selected_id: str | None = None
        self._cards: dict[str, WallpaperCard] = {}
        self._filter_buttons: dict[str, QPushButton] = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(lambda: self.refresh(reset_scroll=True))
        self._build_ui()
        self.service.library_changed.connect(self.refresh)
        self.service.config_changed.connect(self.refresh)
        self.service.current_changed.connect(self._on_current_changed)
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        header_actions = QWidget()
        actions_row = QHBoxLayout(header_actions)
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(8)
        self._add_local_btn = QPushButton("添加本地图片…")
        self._add_local_btn.setProperty("variant", "secondary")
        self._add_local_btn.setIcon(icons.icon("plus", TEXT, 15))
        self._add_local_btn.setIconSize(QSize(15, 15))
        self._add_local_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_local_btn.setToolTip("选择本地图片加入图库；也可以直接把图片拖进窗口")
        self._add_local_btn.clicked.connect(self._add_local_images)
        actions_row.addWidget(self._add_local_btn)
        open_btn = QPushButton("打开仓库文件夹")
        open_btn.setProperty("variant", "secondary")
        open_btn.setIcon(icons.icon("folder", TEXT, 15))
        open_btn.setIconSize(QSize(15, 15))
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self._open_repo)
        actions_row.addWidget(open_btn)
        header = make_page_header(
            "壁纸库",
            "收藏和本地导入永不自动清理；把本地图片直接拖进窗口就能加入图库和轮播。",
            header_actions,
        )
        layout.addWidget(header)

        # Search + summary.
        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 2, 0, 0)
        search_row.setSpacing(12)
        self._search = QLineEdit()
        self._search.setObjectName("searchInput")
        self._search.setPlaceholderText("搜索标签、ID、文件名、上传者、分辨率…")
        self._search.addAction(icons.icon("search", MUTED, 16), QLineEdit.ActionPosition.LeadingPosition)
        self._search.setClearButtonEnabled(True)
        self._search.setAcceptDrops(False)  # let image drops fall through to the window
        self._search.setMinimumHeight(38)
        self._search.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self._search, 1)
        self._summary_label = QLabel("")
        self._summary_label.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        self._summary_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        search_row.addWidget(self._summary_label)
        layout.addLayout(search_row)

        filters_row = QHBoxLayout()
        filters_row.setContentsMargins(0, 0, 0, 0)
        filters_row.setSpacing(8)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        for key, label in (
            ("all", "全部"),
            ("favorites", "收藏"),
            ("general", C.CATEGORY_LABELS["general"]),
            ("anime", C.CATEGORY_LABELS["anime"]),
            ("people", C.CATEGORY_LABELS["people"]),
        ):
            button = QPushButton(label)
            button.setProperty("variant", "filter")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self._filter_group.addButton(button)
            self._filter_buttons[key] = button
            filters_row.addWidget(button)
        filters_row.addStretch(1)
        layout.addLayout(filters_row)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        self._stack = QStackedWidget()
        self._stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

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
        self._stack.addWidget(self._scroll)

        self._empty_host = QWidget()
        self._empty_layout = QVBoxLayout(self._empty_host)
        self._empty_layout.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._empty_host)
        # Make the empty page extend up to the height of the content area.
        self._empty_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        body.addWidget(self._stack, 1)

        self._detail = DetailPanel(self.service)
        self._detail.closed.connect(self._on_detail_closed)
        self._detail.delete_requested.connect(self._on_delete_requested)
        body.addWidget(self._detail, 0)
        layout.addLayout(body, 1)

    # ------------------------------------------------------------------ filter actions
    def set_filter(self, key: str) -> None:
        if key not in self._filter_buttons:
            key = "all"
        self._filter_key = key
        for k, button in self._filter_buttons.items():
            button.setChecked(k == key)
        self.refresh(reset_scroll=True)

    def show_favorites(self) -> None:
        self._search.clear()
        self._search_text = ""
        self.set_filter("favorites")

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text.strip().lower()
        self._search_timer.start()

    def _on_current_changed(self) -> None:
        # Detail panel has its own current_changed listener; nothing heavy here.
        pass

    def _open_repo(self) -> None:
        try:
            self.service.repo.open_folder()
        except Exception as exc:
            self.service.notice.emit("打不开仓库目录：" + friendly_error(exc), "error")

    def _add_local_images(self) -> None:
        files, _filter = QFileDialog.getOpenFileNames(
            self.window(),
            "选择要加入图库的本地图片",
            str(Path.home() / "Pictures"),
            "图片 (*.jpg *.jpeg *.jfif *.png *.webp *.bmp *.gif *.tif *.tiff *.avif);;所有文件 (*.*)",
        )
        if files:
            self.service.import_local_files(files)

    # ------------------------------------------------------------------ filtering
    def _all_items(self) -> list[Wallpaper]:
        return self.service.db.list_wallpapers()

    def _matches_search(self, wp: Wallpaper) -> bool:
        if not self._search_text:
            return True
        haystack = " ".join(
            [
                wp.id,
                wp.title,
                wp.local_name,
                " ".join(wp.tag_names),
                wp.uploader,
                wp.resolution,
                wp.category,
                C.CATEGORY_LABELS.get(wp.category, ""),
                wp.purity,
                C.PURITY_LABELS.get(wp.purity, ""),
            ]
        ).lower()
        return all(term in haystack for term in self._search_text.split())

    def _filtered_items(self, items: list[Wallpaper]) -> list[Wallpaper]:
        out: list[Wallpaper] = []
        for wp in items:
            if self._filter_key == "favorites" and not wp.favorite:
                continue
            if self._filter_key in C.CATEGORIES and wp.category != self._filter_key:
                continue
            if not self._matches_search(wp):
                continue
            out.append(wp)
        return out

    # ------------------------------------------------------------------ rendering
    def refresh(self, reset_scroll: bool = False) -> None:
        if not hasattr(self, "_stack"):
            return
        items = self._all_items()
        counts = {
            "all": len(items),
            "favorites": sum(1 for w in items if w.favorite),
            "general": sum(1 for w in items if w.category == "general"),
            "anime": sum(1 for w in items if w.category == "anime"),
            "people": sum(1 for w in items if w.category == "people"),
        }
        for key, button in self._filter_buttons.items():
            base = {
                "all": "全部",
                "favorites": "收藏",
                "general": C.CATEGORY_LABELS["general"],
                "anime": C.CATEGORY_LABELS["anime"],
                "people": C.CATEGORY_LABELS["people"],
            }[key]
            button.setText(f"{base}  {counts[key]}")
            button.setChecked(key == self._filter_key)

        normal, favs = self.service.counts()
        local_count = self.service.db.count_local()
        self._summary_label.setText(
            f"普通 {normal}/{self.service.config.max_normal}  ·  收藏 {favs}  ·  本地 {local_count}  ·  占用 {format_bytes(self.service.db.total_bytes())}"
        )

        filtered = self._filtered_items(items)
        valid_ids = {w.id for w in items}
        filtered_ids = {w.id for w in filtered}

        if self._selected_id:
            if self._selected_id not in valid_ids or self._selected_id not in filtered_ids:
                self._selected_id = None
                self._detail.clear()
            else:
                wp = self.service.db.get(self._selected_id)
                if wp is not None and self._detail.isVisible():
                    # Re-sync the drawer without resetting the reading position.
                    pass

        if not filtered:
            self._show_empty_state(items)
            self._cards = {}
            self._stack.setCurrentIndex(1)
            return

        self._stack.setCurrentIndex(0)
        scroll_value = 0 if reset_scroll else self._scroll.verticalScrollBar().value()
        clear_layout(self._flow)
        self._cards = {}
        for wp in filtered:
            card = WallpaperCard(
                wallpaper_id=wp.id,
                title=wp.title,
                resolution=wp.resolution,
                category=wp.category,
                purity=wp.purity,
                favorite=wp.favorite,
                selected=wp.id == self._selected_id,
            )
            thumb = self.service.repo.ensure_thumbnail(wp)
            card.set_image_path(thumb)
            card.clicked.connect(self._on_card_clicked)
            card.favorite_clicked.connect(self._on_favorite_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            self._flow.addWidget(card)
            self._cards[wp.id] = card
        self._flow.activate()
        self._grid_host.adjustSize()
        target_value = 0 if reset_scroll else scroll_value
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(target_value))

    def _show_empty_state(self, items: list[Wallpaper]) -> None:
        clear_layout(self._empty_layout)
        if not items:
            state = EmptyState(
                "library",
                "仓库还是空的",
                "可以把本地图片直接拖进窗口，或点右上角「添加本地图片…」。也可以点「抓取第一张」，让鲸坞去 Wallhaven 找一张并按筛选存下来。",
                "抓取第一张",
            )
            if state.button is not None:
                state.button.clicked.connect(lambda: self.service.manual_first_wallpaper())
        elif self._filter_key == "favorites":
            state = EmptyState(
                "heart",
                "收藏夹还是空的",
                "在壁纸详情或轮播台点一下心形，喜欢的壁纸就会被收藏。收藏不占普通库上限，也永远不会被自动清理。",
                "查看全部壁纸",
            )
            if state.button is not None:
                state.button.clicked.connect(lambda: self.set_filter("all"))
        elif self._search_text:
            state = EmptyState(
                "search",
                "没搜到匹配的壁纸",
                "试试更短的标签、Wallhaven ID，或者清空搜索。",
                "清空搜索",
            )
            if state.button is not None:
                state.button.clicked.connect(self._clear_search)
        else:
            state = EmptyState(
                "library",
                "这个分类下还没有壁纸",
                "换个分类看看，或者到「抓取与轮播」里调整分类与标签筛选。",
                "查看全部壁纸",
            )
            if state.button is not None:
                state.button.clicked.connect(lambda: self.set_filter("all"))
        self._empty_layout.addWidget(state)

    def _clear_search(self) -> None:
        self._search.clear()
        self._search_text = ""
        self.refresh(reset_scroll=True)

    # ------------------------------------------------------------------ selection & actions
    def _on_card_clicked(self, wallpaper_id: str) -> None:
        wp = self.service.db.get(wallpaper_id)
        if wp is None:
            return
        self._selected_id = wallpaper_id
        for cid, card in self._cards.items():
            card.set_selected(cid == wallpaper_id)
        self._detail.show_library(wp)

    def _on_detail_closed(self) -> None:
        self._selected_id = None
        for card in self._cards.values():
            card.set_selected(False)

    def _on_favorite_clicked(self, wallpaper_id: str) -> None:
        self.service.toggle_favorite(wallpaper_id)

    def _on_card_double_clicked(self, wallpaper_id: str) -> None:
        if self.service.busy:
            self.service.notice.emit("正在忙呢，等这次操作完成再换。", "info")
            return
        self.service.manual_set(wallpaper_id)

    def _on_delete_requested(self, wallpaper_id: str) -> None:
        wp = self.service.db.get(wallpaper_id)
        if wp is None:
            return
        notes: list[str] = []
        if wp.id == self.service.current_id:
            notes.append("它现在正显示在桌面上，删除后桌面画面会保留到下一次更换。")
        if wp.favorite:
            notes.append("它同时也在收藏夹里，删除后收藏记录也会一起消失。")
        if wp.origin == "local":
            message = (
                f"《{wp.title}》的仓库副本会被删除，之后不再出现在图库和轮播里。\n"
                "你在别处的原始文件不会被改动，Wallhaven 标签和其它壁纸的数据也不会受影响。\n"
                + ("\n".join(notes))
            )
        else:
            message = (
                f"《{wp.title}》会从本地仓库和磁盘中删除，并记入抓取历史，之后不会被自动重新抓取。\n"
                + ("\n".join(notes))
            )
        if not confirm(
            self.window(),
            "从仓库移除这张本地图片？" if wp.origin == "local" else "从仓库删除这张壁纸？",
            message,
            confirm_text="移除" if wp.origin == "local" else "删除",
            danger=True,
        ):
            return
        ok = self.service.delete_wallpaper(wallpaper_id)
        if ok and self._selected_id == wallpaper_id:
            self._selected_id = None
            self._detail.clear()
        self.refresh()
