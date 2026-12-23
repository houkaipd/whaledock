"""Shared detail drawer for library items and Discover search results."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..config import normalize_tag
from ..database import Wallpaper
from ..repository import format_bytes
from ..service import AppService, friendly_error
from ..tag_rules import apply_tag_choice
from . import icons
from .background import FrostedFrame
from .theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BORDER,
    GOLD,
    GREEN,
    MUTED,
    MUTED_2,
    RED,
    TEXT,
    TEXT_SOFT,
    repolish,
)
from .widgets import (
    CoverImage,
    FlowLayout,
    TagButton,
    category_badge,
    clear_layout,
    make_badge,
    make_divider,
    make_icon_button,
    purity_badge,
)

log = logging.getLogger(__name__)


class DetailPanel(FrostedFrame):
    closed = Signal()
    delete_requested = Signal(str)

    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent, radius=18, tint=0.74)
        self.service = service
        self.setFixedWidth(326)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

        self._mode: str | None = None  # "library" | "discovery"
        self._wp: Wallpaper | None = None
        self._item: dict[str, Any] | None = None
        self._detail: dict[str, Any] | None = None
        self._thumb_pixmap: QPixmap | None = None
        self._tag_objects: list[dict[str, Any]] = []
        self._loading_tags = False
        self._tags_error: str | None = None
        self._generation = 0
        self._selected_id: str | None = None
        self._last_favorite = False
        self._last_in_library = False
        self._last_current = False

        self._build_ui()
        self.hide()

        self.service.library_changed.connect(self._on_library_changed)
        self.service.current_changed.connect(self._on_current_changed)
        self.service.config_changed.connect(self._on_config_changed)
        self.service.busy_changed.connect(self._on_busy_changed)

    # ------------------------------------------------------------------ UI shell
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._scroll = scroll
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("scrollContent")
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 13, 14, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header_title = QLabel("壁纸详情")
        header_title.setObjectName("sectionTitle")
        close_btn = make_icon_button("x", "关闭详情", size=28, icon_size=15)
        close_btn.clicked.connect(self._close)
        header.addWidget(header_title)
        header.addStretch(1)
        header.addWidget(close_btn)
        layout.addLayout(header)

        self._preview = CoverImage(self, radius=12, placeholder_icon="image", fit="contain")
        self._preview.setFixedHeight(164)
        layout.addWidget(self._preview)

        self._badges_row = QHBoxLayout()
        self._badges_row.setContentsMargins(0, 0, 0, 0)
        self._badges_row.setSpacing(6)
        layout.addLayout(self._badges_row)

        self._title_label = QLabel("")
        self._title_label.setTextFormat(Qt.TextFormat.PlainText)
        self._title_label.setWordWrap(True)
        self._title_label.setStyleSheet(
            f"color: {TEXT}; font-size: 17px; font-weight: 700; background: transparent;"
        )
        layout.addWidget(self._title_label)

        self._id_label = QLabel("")
        self._id_label.setTextFormat(Qt.TextFormat.PlainText)
        self._id_label.setStyleSheet(
            f"color: {MUTED_2}; font-size: 11.5px; background: transparent;"
        )
        layout.addWidget(self._id_label)

        self._meta_label = QLabel("")
        self._meta_label.setTextFormat(Qt.TextFormat.PlainText)
        self._meta_label.setWordWrap(True)
        self._meta_label.setStyleSheet(
            f"color: {MUTED}; font-size: 12px; background: transparent;"
        )
        layout.addWidget(self._meta_label)

        self._sub_meta_label = QLabel("")
        self._sub_meta_label.setTextFormat(Qt.TextFormat.PlainText)
        self._sub_meta_label.setWordWrap(True)
        self._sub_meta_label.setStyleSheet(
            f"color: {MUTED}; font-size: 11.5px; background: transparent;"
        )
        layout.addWidget(self._sub_meta_label)

        layout.addSpacing(2)
        layout.addWidget(make_divider())
        layout.addSpacing(2)

        tags_header = QHBoxLayout()
        tags_header.setContentsMargins(0, 0, 0, 0)
        tags_header.setSpacing(6)
        tags_title = QLabel("详情标签")
        tags_title.setObjectName("sectionTitle")
        tags_hint = QLabel("点一下加入抓取 / 排除")
        tags_hint.setStyleSheet(
            f"color: {MUTED_2}; font-size: 11px; background: transparent;"
        )
        tags_header.addWidget(tags_title)
        tags_header.addStretch(1)
        tags_header.addWidget(tags_hint)
        layout.addLayout(tags_header)

        self._tags_host = QWidget()
        self._tags_layout = QVBoxLayout(self._tags_host)
        self._tags_layout.setContentsMargins(0, 0, 0, 0)
        self._tags_layout.setSpacing(6)
        layout.addWidget(self._tags_host)

        self._tags_note = QLabel(
            "标签改动会直接写入抓取规则；从详情点标签就能精准找同款。"
        )
        self._tags_note.setWordWrap(True)
        self._tags_note.setStyleSheet(
            f"color: {MUTED_2}; font-size: 10.5px; background: transparent;"
        )
        layout.addWidget(self._tags_note)

        layout.addSpacing(2)
        layout.addWidget(make_divider())
        layout.addSpacing(2)

        self._actions_host = QWidget()
        self._actions_layout = QVBoxLayout(self._actions_host)
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)
        layout.addWidget(self._actions_host)
        layout.addStretch(1)

    # ------------------------------------------------------------------ public API
    def show_library(self, wp: Wallpaper) -> None:
        self._mode = "library"
        self._wp = wp
        self._item = None
        self._detail = None
        self._thumb_pixmap = None
        self._selected_id = wp.id
        self._loading_tags = False
        self._tags_error = None
        self._generation += 1
        self._tag_objects = list(wp.tags) if wp.tags_loaded else []
        self._last_favorite = wp.favorite
        self._last_in_library = True
        self._last_current = self.service.current_id == wp.id
        self.show()
        self._scroll.verticalScrollBar().setValue(0)
        self._render()
        if not wp.tags_loaded:
            self._load_tags()

    def show_discovery(
        self,
        item: dict[str, Any],
        *,
        detail: dict[str, Any] | None = None,
        thumb_pixmap: QPixmap | None = None,
    ) -> None:
        wallpaper_id = str(item.get("id") or "")
        self._mode = "discovery"
        self._item = dict(item)
        self._wp = self.service.db.get(wallpaper_id)
        self._detail = detail
        self._thumb_pixmap = thumb_pixmap
        self._selected_id = wallpaper_id
        self._loading_tags = False
        self._tags_error = None
        self._generation += 1
        self._tag_objects = []
        if detail and isinstance(detail.get("tags"), list):
            self._tag_objects = [t for t in detail["tags"] if isinstance(t, dict)]
        elif self._wp is not None and self._wp.tags_loaded:
            self._tag_objects = list(self._wp.tags)
        self._last_favorite = self._wp.favorite if self._wp else False
        self._last_in_library = self._wp is not None
        self._last_current = self.service.current_id == wallpaper_id
        self.show()
        self._scroll.verticalScrollBar().setValue(0)
        self._render()
        if not self._has_loaded_tags():
            self._load_tags()

    def clear(self) -> None:
        self._generation += 1
        self._mode = None
        self._wp = None
        self._item = None
        self._detail = None
        self._selected_id = None
        self._thumb_pixmap = None
        self._tag_objects = []
        self._loading_tags = False
        self.hide()

    def update_thumb(self, wallpaper_id: str, pixmap: QPixmap | None) -> None:
        if self._mode == "discovery" and self._selected_id == wallpaper_id and pixmap is not None:
            self._thumb_pixmap = pixmap
            self._render_preview()

    # ------------------------------------------------------------------ data helpers
    def _has_loaded_tags(self) -> bool:
        if self._mode == "library":
            wp = self.service.db.get(self._selected_id or "")
            return bool(wp and wp.tags_loaded)
        if self._detail is not None and isinstance(self._detail.get("tags"), list):
            return True
        if self._wp is not None and self._wp.tags_loaded:
            return True
        return False

    def _current_tags(self) -> list[dict[str, Any]]:
        if self._mode == "library":
            wp = self.service.db.get(self._selected_id or "")
            return list(wp.tags) if wp and wp.tags_loaded else []
        if self._detail is not None and isinstance(self._detail.get("tags"), list):
            return [t for t in self._detail["tags"] if isinstance(t, dict)]
        if self._wp is not None and self._wp.tags_loaded:
            return list(self._wp.tags)
        return []

    def _load_tags(self) -> None:
        wallpaper_id = self._selected_id or ""
        if not wallpaper_id:
            return
        wp = self.service.db.get(wallpaper_id)
        if wp is not None and wp.origin == "local":
            self._loading_tags = False
            self._render_tags()
            self._render_actions()
            return
        self._generation += 1
        generation = self._generation
        self._loading_tags = True
        self._tags_error = None
        self._render_tags()
        self._render_actions()

        def done(detail: dict[str, Any]) -> None:
            if generation != self._generation or self._selected_id != wallpaper_id:
                return
            self._detail = detail
            self._loading_tags = False
            self._tags_error = None
            self._tag_objects = [t for t in (detail.get("tags") or []) if isinstance(t, dict)]
            self._wp = self.service.db.get(wallpaper_id)
            self._render()

        def fail(error: BaseException) -> None:
            if generation != self._generation or self._selected_id != wallpaper_id:
                return
            self._loading_tags = False
            self._tags_error = friendly_error(error)
            log.warning("detail load failed for %s: %s", wallpaper_id, self._tags_error)
            self._render_tags()
            self._render_actions()

        self.service.load_detail_async(wallpaper_id, done, fail)

    def _title_for(self, tags: list[dict[str, Any]]) -> str:
        names = [str(t.get("name")) for t in tags if isinstance(t, dict) and t.get("name")]
        if names:
            return " · ".join(names[:2])
        wp = self.service.db.get(self._selected_id or "")
        if wp and wp.origin == "local":
            return wp.title
        if wp and wp.tag_names:
            return " · ".join(wp.tag_names[:2])
        return "Wallhaven #" + (self._selected_id or "?")

    # ------------------------------------------------------------------ rendering
    def _render(self) -> None:
        if not self._selected_id:
            return
        self._last_favorite = self._is_favorite()
        self._last_in_library = self._in_library()
        self._last_current = self.service.current_id == self._selected_id
        self._render_preview()
        self._render_text()
        self._render_badges()
        self._render_tags()
        self._render_actions()

    def _in_library(self) -> bool:
        return self.service.db.get(self._selected_id or "") is not None

    def _is_favorite(self) -> bool:
        wp = self.service.db.get(self._selected_id or "")
        return bool(wp and wp.favorite)

    def _item_data(self) -> dict[str, Any]:
        if self._mode == "library":
            wp = self.service.db.get(self._selected_id or "")
            if wp is None:
                return {}
            data = wp.to_dict()
            data.update(
                {
                    "dimension_x": wp.width,
                    "dimension_y": wp.height,
                    "url": wp.source_url,
                    "favorites": wp.favorites_count,
                }
            )
            return data
        item = dict(self._item or {})
        wp = self.service.db.get(self._selected_id or "")
        if wp:
            item.update(
                {
                    "category": wp.category,
                    "purity": wp.purity,
                    "resolution": wp.resolution,
                    "dimension_x": wp.width,
                    "dimension_y": wp.height,
                    "file_size": wp.file_size,
                    "file_type": wp.file_type,
                    "colors": wp.colors,
                    "url": wp.source_url,
                }
            )
        return item

    def _render_preview(self) -> None:
        self._preview.clear()
        if self._mode == "library":
            wp = self.service.db.get(self._selected_id or "")
            if wp is not None:
                thumb = self.service.repo.ensure_thumbnail(wp)
                self._preview.set_path(thumb or self.service.repo.path_for(wp))
            return
        if self._thumb_pixmap is not None and not self._thumb_pixmap.isNull():
            self._preview.set_pixmap(self._thumb_pixmap)
            return
        wp = self.service.db.get(self._selected_id or "")
        if wp is not None:
            thumb = self.service.repo.ensure_thumbnail(wp)
            self._preview.set_path(thumb or self.service.repo.path_for(wp))
            return
        cached = self.service.data_dir / "remote_thumbs" / f"{self._selected_id}.jpg"
        if cached.is_file():
            self._preview.set_path(cached)

    def _render_text(self) -> None:
        item = self._item_data()
        tags = self._current_tags()
        self._title_label.setText(self._title_for(tags))
        wp = self.service.db.get(self._selected_id or "")
        is_local = bool(wp and wp.origin == "local")
        self._id_label.setText("本地图片" if is_local else f"Wallhaven #{self._selected_id}")
        width = int(item.get("dimension_x") or 0)
        height = int(item.get("dimension_y") or 0)
        size = int(item.get("file_size") or 0)
        parts: list[str] = []
        if width and height:
            parts.append(f"{width} × {height}")
        if size:
            parts.append(format_bytes(size))
        file_type = str(item.get("file_type") or "").replace("image/", "").replace("jpeg", "jpg")
        if file_type:
            parts.append(file_type.upper())
        self._meta_label.setText("  ·  ".join(parts))

        uploader = ""
        views = None
        favorites = None
        if self._mode == "library":
            wp = self.service.db.get(self._selected_id or "")
            if wp:
                uploader = wp.uploader
                views = wp.views
                favorites = wp.favorites_count
        elif self._detail:
            up = self._detail.get("uploader")
            if isinstance(up, dict):
                uploader = str(up.get("username") or "")
            views = self._detail.get("views")
            favorites = self._detail.get("favorites")
        chunks: list[str] = []
        if is_local:
            chunks = ["本地导入", "不占普通库上限", "不会被自动清理"]
        elif uploader:
            chunks.append(f"上传者 {uploader}")
        if not is_local and favorites is not None:
            chunks.append(f"站内收藏 {int(favorites or 0)}")
        if not is_local and views is not None:
            chunks.append(f"浏览 {int(views or 0)}")
        self._sub_meta_label.setText("  ·  ".join(chunks))
        self._sub_meta_label.setVisible(bool(chunks))

    def _render_badges(self) -> None:
        clear_layout(self._badges_row)
        item = self._item_data()
        category = str(item.get("category") or "")
        purity = str(item.get("purity") or "")
        width = int(item.get("dimension_x") or 0)
        height = int(item.get("dimension_y") or 0)
        if category:
            self._badges_row.addWidget(category_badge(category))
        if purity:
            self._badges_row.addWidget(purity_badge(purity))
        if width >= 3840 and height >= 2160:
            self._badges_row.addWidget(make_badge("4K+", "blue"))
        if self._last_current:
            self._badges_row.addWidget(make_badge("当前壁纸", "accent"))
        elif self._mode == "discovery" and self._last_in_library:
            self._badges_row.addWidget(make_badge("已入库", "accent"))
        self._badges_row.addStretch(1)

    def _tag_state(self, tag_name: str) -> str:
        normalized = normalize_tag(tag_name)
        includes = {normalize_tag(t) for t in self.service.config.include_tags}
        excludes = {normalize_tag(t) for t in self.service.config.exclude_tags}
        if normalized in excludes:
            return "exclude"
        if normalized in includes:
            return "include"
        return ""

    def _render_tags(self) -> None:
        clear_layout(self._tags_layout)
        wp = self.service.db.get(self._selected_id or "")
        if self._mode == "library" and wp is not None and wp.origin == "local":
            hint = QLabel("本地图片没有 Wallhaven 标签；标题取自文件名，搜索框可以按文件名找到它。")
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {MUTED}; font-size: 12px; background: transparent;")
            self._tags_layout.addWidget(hint)
            return
        if self._loading_tags:
            loading = QLabel("正在读取这张壁纸的详情标签…")
            loading.setStyleSheet(f"color: {MUTED}; font-size: 12px; background: transparent;")
            self._tags_layout.addWidget(loading)
            return
        if self._tags_error:
            error = QLabel("标签读取失败：" + self._tags_error)
            error.setWordWrap(True)
            error.setStyleSheet(f"color: {RED}; font-size: 11.5px; background: transparent;")
            self._tags_layout.addWidget(error)
            retry = QPushButton("重新读取标签")
            retry.setProperty("variant", "secondary")
            retry.setCursor(Qt.CursorShape.PointingHandCursor)
            retry.clicked.connect(self._retry_tags)
            self._tags_layout.addWidget(retry)
            return
        tags = self._current_tags()
        if not tags:
            empty = QLabel("这张壁纸没有可用的详情标签。")
            empty.setStyleSheet(f"color: {MUTED}; font-size: 12px; background: transparent;")
            self._tags_layout.addWidget(empty)
            return
        host = QWidget()
        flow = FlowLayout(host, spacing=6)
        flow.setContentsMargins(0, 0, 0, 0)
        seen: set[str] = set()
        for tag in tags:
            if not isinstance(tag, dict):
                continue
            name = str(tag.get("name") or "").strip()
            key = normalize_tag(name)
            if not key or key in seen:
                continue
            seen.add(key)
            button = TagButton(name)
            button.set_state(self._tag_state(name))
            button.clicked.connect(lambda _=False, n=name: self._open_tag_menu(n))
            flow.addWidget(button)
        self._tags_layout.addWidget(host)

    def _retry_tags(self) -> None:
        if self._loading_tags:
            return
        self._load_tags()

    def _render_actions(self) -> None:
        clear_layout(self._actions_layout)
        if not self._selected_id:
            return
        busy = self.service.busy
        in_library = self._in_library()
        favorite = self._is_favorite()
        is_current = self.service.current_id == self._selected_id
        item = self._item_data()
        selected_wp = self.service.db.get(self._selected_id or "")
        is_local = bool(selected_wp and selected_wp.origin == "local")

        if self._mode == "library":
            primary = QPushButton("当前壁纸" if is_current else "设为壁纸")
            primary.setProperty("variant", "primary")
            primary.setCursor(Qt.CursorShape.PointingHandCursor)
            primary.setEnabled((not busy) and (not is_current) and in_library)
            if is_current:
                primary.setToolTip("这张已经是当前桌面壁纸")
            elif busy:
                primary.setToolTip("正在处理其他任务，稍等片刻再设为壁纸")
            elif not in_library:
                primary.setToolTip("这张壁纸已经不在仓库里了")
            primary.clicked.connect(self._set_wallpaper)
            self._actions_layout.addWidget(primary)
        else:
            primary = QPushButton("当前壁纸" if is_current else "设为壁纸")
            primary.setProperty("variant", "primary")
            primary.setCursor(Qt.CursorShape.PointingHandCursor)
            primary.setEnabled((not busy) and (not is_current))
            if is_current:
                primary.setToolTip("这张已经是当前桌面壁纸")
            elif busy:
                primary.setToolTip("正在处理其他任务，稍等片刻再设为壁纸")
            primary.clicked.connect(self._set_wallpaper)
            self._actions_layout.addWidget(primary)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        fav_text = "已收藏" if favorite else ("收藏并入库" if (not in_library and self._mode == "discovery") else "收藏")
        fav_btn = QPushButton(fav_text)
        fav_btn.setProperty("variant", "secondary")
        fav_btn.setIcon(icons.heart_icon(favorite, 15))
        fav_btn.setIconSize(QSize(15, 15))
        fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fav_btn.setEnabled(not busy)
        fav_btn.setToolTip("收藏的壁纸不会被上限清理，也不占普通库上限")
        fav_btn.clicked.connect(self._toggle_favorite)
        row.addWidget(fav_btn, 1)

        open_btn = QPushButton("打开图片" if is_local else "打开来源")
        open_btn.setProperty("variant", "secondary")
        open_btn.setIcon(icons.icon("external", TEXT_SOFT, 15))
        open_btn.setIconSize(QSize(15, 15))
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self._open_source)
        row.addWidget(open_btn)
        self._actions_layout.addLayout(row)

        if self._mode == "discovery" and not in_library:
            only_add = QPushButton("只加入仓库，不换桌面")
            only_add.setProperty("variant", "ghost")
            only_add.setCursor(Qt.CursorShape.PointingHandCursor)
            only_add.setEnabled(not busy)
            only_add.clicked.connect(self._only_add)
            self._actions_layout.addWidget(only_add)
        elif self._mode == "library":
            delete = QPushButton("从仓库移除" if is_local else "从仓库删除")
            delete.setProperty("variant", "danger")
            delete.setIcon(icons.icon("trash", RED, 15))
            delete.setIconSize(QSize(15, 15))
            delete.setCursor(Qt.CursorShape.PointingHandCursor)
            delete.setEnabled(not busy)
            delete.clicked.connect(self._request_delete)
            self._actions_layout.addWidget(delete)
            if is_local:
                hint = QLabel("本地图片不占普通库上限，也不会被自动清理；删除只移除仓库副本，不动你的原文件。")
                hint.setWordWrap(True)
                hint.setStyleSheet(f"color: {MUTED}; font-size: 10.5px; background: transparent;")
                self._actions_layout.addWidget(hint)
            elif favorite:
                hint = QLabel("已收藏：超过普通库上限也不会被自动清理。")
                hint.setWordWrap(True)
                hint.setStyleSheet(f"color: {MUTED}; font-size: 10.5px; background: transparent;")
                self._actions_layout.addWidget(hint)
        elif self._mode == "discovery" and in_library:
            hint = QLabel("已在本仓库里，可以直接收藏或设为壁纸。")
            hint.setStyleSheet(f"color: {MUTED}; font-size: 10.5px; background: transparent;")
            self._actions_layout.addWidget(hint)

    # ------------------------------------------------------------------ actions
    def _set_wallpaper(self) -> None:
        wallpaper_id = self._selected_id or ""
        if not wallpaper_id:
            return
        if self._mode == "library":
            self.service.manual_set(wallpaper_id)
        else:
            item = self._item
            if item is None:
                return
            self.service.import_discovery_item(
                item, detail=self._detail, set_now=True, favorite=False
            )

    def _only_add(self) -> None:
        if self._item is None:
            return
        self.service.import_discovery_item(
            self._item, detail=self._detail, set_now=False, favorite=False
        )

    def _toggle_favorite(self) -> None:
        wallpaper_id = self._selected_id or ""
        if not wallpaper_id:
            return
        if self._is_favorite():
            self.service.toggle_favorite(wallpaper_id)
            return
        if self._in_library():
            self.service.toggle_favorite(wallpaper_id)
            return
        if self._item is None:
            return
        self.service.import_discovery_item(
            self._item, detail=self._detail, set_now=False, favorite=True
        )

    def _request_delete(self) -> None:
        if self._selected_id:
            self.delete_requested.emit(self._selected_id)

    def _open_source(self) -> None:
        wp = self.service.db.get(self._selected_id or "")
        if wp is not None and wp.origin == "local":
            path = self.service.repo.path_for(wp)
            if path.is_file():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            return
        item = self._item_data()
        url = str(item.get("url") or item.get("source_url") or "")
        if not url and self._selected_id:
            url = f"https://wallhaven.cc/w/{self._selected_id}"
        if url.startswith("https://") or url.startswith("http://"):
            QDesktopServices.openUrl(QUrl(url))

    def _open_tag_menu(self, tag_name: str) -> None:
        normalized = normalize_tag(tag_name)
        cfg = self.service.config
        includes = [normalize_tag(t) for t in cfg.include_tags]
        excluded = [normalize_tag(t) for t in cfg.exclude_tags]
        included = normalized in includes
        is_excluded = normalized in excluded

        menu = QMenu(self)
        action_include = menu.addAction("移出抓取标签" if included else "加入抓取标签")
        action_exclude = menu.addAction("取消排除这个标签" if is_excluded else "排除这个标签")
        menu.addSeparator()
        action_only = menu.addAction("只按这个标签抓取")
        action_copy = menu.addAction("复制标签名")
        chosen = menu.exec(self.cursor().pos())
        if chosen is None:
            return
        if chosen == action_copy:
            from PySide6.QtGui import QGuiApplication

            QGuiApplication.clipboard().setText(tag_name)
            self.service.notice.emit(f"已复制标签：{tag_name}", "info")
            return

        if chosen == action_include:
            choice = "toggle_include"
        elif chosen == action_exclude:
            choice = "toggle_exclude"
        elif chosen == action_only:
            choice = "only"
        else:
            return
        self._apply_tag_choice(tag_name, choice)

    def _apply_tag_choice(self, tag_name: str, choice: str) -> None:
        normalized = normalize_tag(tag_name)
        # Record name -> id for the exact `id:` query whenever the detail gave us one.
        tag_pool = self._tag_objects or self._current_tags()
        tag_obj = next(
            (t for t in tag_pool if normalize_tag(str(t.get("name") or "")) == normalized),
            None,
        )
        if tag_obj and tag_obj.get("id"):
            self.service.db.upsert_tags([tag_obj])
        try:
            new_cfg, message = apply_tag_choice(self.service.config, tag_name, choice)
            self.service.apply_config(new_cfg, reset_schedule=False)
            self.service.notice.emit(message + " 下次抓取时生效。", "success")
        except Exception as exc:
            self.service.notice.emit("更新抓取标签失败：" + friendly_error(exc), "error")

    # ------------------------------------------------------------------ signals from service
    def _on_library_changed(self) -> None:
        if not self.isVisible() or not self._selected_id:
            return
        current_wp = self.service.db.get(self._selected_id)
        if self._mode == "library" and current_wp is None:
            self._close()
            return
        self._wp = current_wp
        in_library = current_wp is not None
        favorite = bool(current_wp and current_wp.favorite)
        current = self.service.current_id == self._selected_id
        if (
            in_library != self._last_in_library
            or favorite != self._last_favorite
            or current != self._last_current
        ):
            self._render()
        else:
            self._render_preview()

    def _on_current_changed(self) -> None:
        if self.isVisible():
            self._render_badges()
            self._render_actions()

    def _on_config_changed(self) -> None:
        if self.isVisible():
            self._render_tags()

    def _on_busy_changed(self, busy: bool) -> None:
        if self.isVisible():
            self._render_actions()

    def _close(self) -> None:
        self.clear()
        self.closed.emit()
