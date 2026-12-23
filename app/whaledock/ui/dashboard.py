"""The rotation cockpit: current wallpaper, countdown and quick actions."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..repository import format_bytes
from ..service import AppService
from . import icons
from . import theme as theme_mod
from .background import FrostedFrame
from .theme import (
    ACCENT,
    ACCENT_BRIGHT,
    GOLD,
    GREEN,
    MUTED,
    MUTED_2,
    RED,
    TEXT,
    TEXT_SOFT,
    format_countdown,
)
from .widgets import (
    CountdownChip,
    CoverImage,
    category_badge,
    clear_layout,
    hspacer,
    make_badge,
    make_divider,
    make_page_header,
    purity_badge,
)


class DashboardPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._build_ui()
        self.service.current_changed.connect(self.refresh)
        self.service.library_changed.connect(self.refresh)
        self.service.config_changed.connect(self.refresh)
        self.service.paused_changed.connect(lambda _: self.refresh())
        self.service.busy_changed.connect(lambda _: self.refresh_controls())

        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._refresh_countdown)
        self._clock.start()
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("scrollContent")
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)

        header = make_page_header("轮播台", "正在准备今天的桌面…", None)
        self._header_subtitle = header.findChild(QLabel, "pageSubtitle")
        if self._header_subtitle is not None:
            self._header_subtitle.setWordWrap(True)
        layout.addWidget(header)

        # Row 1: full-width rotation console.
        console = FrostedFrame(radius=18, tint=0.66, accent=0.14)
        cv = QVBoxLayout(console)
        cv.setContentsMargins(20, 14, 20, 16)
        cv.setSpacing(9)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        console_title = QLabel("主动轮播控制台")
        console_title.setObjectName("consoleTitle")
        top.addWidget(console_title)
        top.addStretch(1)
        self._status_chip = CountdownChip()
        top.addWidget(self._status_chip)
        cv.addLayout(top)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        left = QWidget()
        left.setFixedWidth(218)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(1)
        count_label = QLabel("距下次更换")
        count_label.setObjectName("fieldLabel")
        lv.addWidget(count_label)
        self._countdown_label = QLabel("--:--")
        self._countdown_label.setObjectName("countdown")
        lv.addWidget(self._countdown_label)
        self._progress = QProgressBar()
        self._progress.setRange(0, 1000)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(4)
        lv.addSpacing(3)
        lv.addWidget(self._progress)
        lv.addStretch(1)
        body.addWidget(left)
        body.addWidget(self._vline())

        middle = QWidget()
        mv = QVBoxLayout(middle)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(5)
        self._mode_label = QLabel("")
        self._mode_label.setWordWrap(True)
        self._mode_label.setStyleSheet(f"color: {TEXT}; font-weight: 600; font-size: 14px;")
        mv.addWidget(self._mode_label)
        self._mode_desc = QLabel("")
        self._mode_desc.setWordWrap(True)
        self._mode_desc.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        mv.addWidget(self._mode_desc)
        mv.addSpacing(2)
        rule_row = QHBoxLayout()
        rule_row.setContentsMargins(0, 0, 0, 0)
        rule_row.setSpacing(8)
        self._rule_label = QLabel("")
        self._rule_label.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        self._rule_label.setWordWrap(True)
        rule_row.addWidget(self._rule_label, 1)
        rule_link = QPushButton("调整规则 →")
        rule_link.setProperty("variant", "link")
        rule_link.setCursor(Qt.CursorShape.PointingHandCursor)
        rule_link.clicked.connect(lambda: self.navigate_requested.emit("rules"))
        rule_row.addWidget(rule_link, 0, Qt.AlignmentFlag.AlignBottom)
        mv.addLayout(rule_row)
        mv.addStretch(1)
        body.addWidget(middle, 1)
        body.addWidget(self._vline())

        actions = QWidget()
        actions.setFixedWidth(310)
        av = QGridLayout(actions)
        av.setContentsMargins(0, 0, 0, 0)
        av.setHorizontalSpacing(8)
        av.setVerticalSpacing(8)
        av.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._primary_btn = QPushButton("换一张")
        self._primary_btn.setProperty("variant", "primary")
        self._primary_btn.setIcon(icons.icon("next", theme_mod.on_accent(), 17))
        self._primary_btn.setIconSize(QSize(17, 17))
        self._primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._primary_btn.setFixedHeight(40)
        self._primary_btn.clicked.connect(self._on_primary)
        av.addWidget(self._primary_btn, 0, 0, 1, 2)

        self._favorite_btn = QPushButton("收藏当前")
        self._favorite_btn.setProperty("variant", "secondary")
        self._favorite_btn.setIconSize(QSize(15, 15))
        self._favorite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._favorite_btn.setFixedHeight(34)
        self._favorite_btn.clicked.connect(self._toggle_favorite)
        av.addWidget(self._favorite_btn, 1, 0)
        self._pause_btn = QPushButton("暂停轮播")
        self._pause_btn.setProperty("variant", "secondary")
        self._pause_btn.setIconSize(QSize(15, 15))
        self._pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_btn.setFixedHeight(34)
        self._pause_btn.clicked.connect(self._toggle_pause)
        av.addWidget(self._pause_btn, 1, 1)

        self._fetch_btn = QPushButton("只抓一张入库，不换桌面")
        self._fetch_btn.setProperty("variant", "ghost")
        self._fetch_btn.setIcon(icons.icon("download", MUTED, 15))
        self._fetch_btn.setIconSize(QSize(15, 15))
        self._fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_btn.setFixedHeight(31)
        self._fetch_btn.clicked.connect(lambda: self.service.manual_fetch())
        av.addWidget(self._fetch_btn, 2, 0, 1, 2)
        av.setColumnStretch(0, 1)
        av.setColumnStretch(1, 1)
        body.addWidget(actions)
        cv.addLayout(body)
        layout.addWidget(console)

        # Row 2: three full-width overview cards.
        self._stat_icons: list[tuple[QLabel, str]] = []
        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(0, 0, 0, 0)
        stats_row.setSpacing(14)
        normal_card, self._normal_value, self._normal_hint = self._make_stat_card(
            "library", "普通壁纸", "查看壁纸库 →", "library"
        )
        normal_card.findChild(QPushButton).clicked.connect(
            lambda: self.navigate_requested.emit("library")
        )
        fav_card, self._favorite_value, self._favorite_hint = self._make_stat_card(
            "heart", "收藏夹", "只看收藏 →", "favorites"
        )
        fav_card.findChild(QPushButton).clicked.connect(
            lambda: self.navigate_requested.emit("favorites")
        )
        filter_card, self._filter_value, self._filter_hint = self._make_stat_card(
            "rules", "抓取筛选", "调整抓取 →", "rules"
        )
        filter_card.findChild(QPushButton).clicked.connect(
            lambda: self.navigate_requested.emit("rules")
        )
        stats_row.addWidget(normal_card, 1)
        stats_row.addWidget(fav_card, 1)
        stats_row.addWidget(filter_card, 1)
        layout.addLayout(stats_row)

        # Row 3: the wallpaper preview fills every remaining pixel.
        self._hero = CoverImage(
            self, radius=20, placeholder_icon="image", bottom_gradient=True, fit="contain"
        )
        self._hero.setMinimumHeight(300)
        self._hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        hero_layout = QVBoxLayout(self._hero)
        hero_layout.setContentsMargins(24, 20, 24, 22)
        hero_layout.setSpacing(8)
        self._hero_badges = QHBoxLayout()
        self._hero_badges.setContentsMargins(0, 0, 0, 0)
        self._hero_badges.setSpacing(6)
        hero_layout.addLayout(self._hero_badges)
        hero_layout.addStretch(1)
        self._hero_title = QLabel("")
        self._hero_title.setObjectName("heroTitle")
        self._hero_title.setTextFormat(Qt.TextFormat.PlainText)
        self._hero_title.setWordWrap(True)
        self._hero_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._hero_meta = QLabel("")
        self._hero_meta.setObjectName("heroMeta")
        self._hero_meta.setTextFormat(Qt.TextFormat.PlainText)
        self._hero_meta.setWordWrap(True)
        self._hero_meta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._hero_tags = QLabel("")
        self._hero_tags.setTextFormat(Qt.TextFormat.PlainText)
        self._hero_tags.setWordWrap(True)
        self._hero_tags.setStyleSheet("color: #a8bbc2; font-size: 12px; background: transparent;")
        self._hero_tags.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hero_layout.addWidget(self._hero_title)
        hero_layout.addWidget(self._hero_meta)
        hero_layout.addWidget(self._hero_tags)
        layout.addWidget(self._hero, 1)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    @staticmethod
    def _vline() -> QFrame:
        line = QFrame()
        line.setObjectName("vDivider")
        line.setFixedWidth(1)
        line.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        return line

    def _make_stat_card(
        self, icon_name: str, label: str, action_text: str, _key: str
    ) -> tuple[QFrame, QLabel, QLabel]:
        frame = FrostedFrame(radius=16, tint=0.70)
        v = QVBoxLayout(frame)
        v.setContentsMargins(16, 13, 16, 13)
        v.setSpacing(5)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap(icon_name, theme_mod.accent(), 16))
        self._stat_icons.append((icon_label, icon_name))
        title = QLabel(label)
        title.setStyleSheet(f"color: {MUTED}; font-size: 12px;")
        top.addWidget(icon_label)
        top.addWidget(title)
        top.addStretch(1)
        link = QPushButton(action_text)
        link.setProperty("variant", "link")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.setStyleSheet(f"color: {MUTED}; font-size: 11px; padding: 2px;")
        top.addWidget(link)
        v.addLayout(top)
        value = QLabel("—")
        value.setTextFormat(Qt.TextFormat.PlainText)
        value.setStyleSheet(f"color: {TEXT}; font-size: 23px; font-weight: 700;")
        v.addWidget(value)
        hint = QLabel("")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        v.addWidget(hint)
        return frame, value, hint

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        if not hasattr(self, "_hero"):
            return
        cfg = self.service.config
        mode_label = C.ROTATION_MODE_LABELS.get(cfg.rotation_mode, cfg.rotation_mode)
        self._header_subtitle.setText(
            f"每 {cfg.rotate_interval_min} 分钟换一张；追新会优先抓新图，收藏的壁纸永远安全。"
        )
        clear_layout(self._hero_badges)
        current = self.service.current
        if current is not None and self.service.repo.path_for(current).is_file():
            path = self.service.repo.path_for(current)
            self._hero.set_path(path)
            self._hero_title.setText(current.title)
            self._hero_meta.setText(
                f"{current.resolution.replace('x', ' × ')}  ·  {format_bytes(current.file_size)}  ·  {C.PURITY_LABELS.get(current.purity, current.purity)}"
            )
            names = current.tag_names
            if current.origin == "local":
                self._hero_tags.setText("本地图片 · 没有 Wallhaven 标签，不占上限也不会被自动清理")
            elif names:
                self._hero_tags.setText("标签  " + "  /  ".join(names[:6]) + ("  …" if len(names) > 6 else ""))
            else:
                self._hero_tags.setText("标签读取中…" if not current.tags_loaded else "")
            self._hero_badges.addWidget(category_badge(current.category))
            self._hero_badges.addWidget(purity_badge(current.purity))
            if current.width >= 3840 and current.height >= 2160:
                self._hero_badges.addWidget(make_badge("4K+", "blue"))
            if current.favorite:
                self._hero_badges.addWidget(make_badge("♥ 已收藏", "accent"))
            elif self.service.current_id and current.id == self.service.current_id:
                self._hero_badges.addWidget(make_badge("当前壁纸", "dark"))
            self._hero_badges.addStretch(1)
        else:
            self._hero.clear()
            self._hero_title.setText("桌面还空着")
            self._hero_meta.setText(
                "点上方「抓取第一张」，让鲸坞去 Wallhaven 找一张。"
                if self.service.db.count_all() == 0
                else "仓库里有壁纸，点上面的「换一张」挑一张上来。"
            )
            self._hero_tags.setText("")

        self._mode_label.setText(f"当前模式：{mode_label} · 每 {cfg.rotate_interval_min} 分钟")
        self._mode_desc.setText(C.ROTATION_MODE_DESCRIPTIONS.get(cfg.rotation_mode, ""))
        tags_summary = self.service.tag_summary()
        if cfg.include_tags:
            match_word = "任一" if cfg.tag_match == "any" else "全部"
            self._rule_label.setText(f"标签：{len(cfg.include_tags)} 个 · {match_word}匹配")
        else:
            self._rule_label.setText("标签：未启用（只按筛选抓取）")
        self._rule_label.setToolTip(tags_summary)

        normal, favs = self.service.counts()
        local_count = self.service.db.count_local()
        cap = cfg.max_normal
        self._normal_value.setText(f"{normal} / {cap}")
        if normal > cap:
            self._normal_value.setStyleSheet(f"color: {GOLD}; font-size: 23px; font-weight: 700;")
            self._normal_hint.setText("已超过上限：下次抓取会按顺序清理最早的普通壁纸。")
        else:
            self._normal_value.setStyleSheet(f"color: {TEXT}; font-size: 23px; font-weight: 700;")
            local_hint = f" 本地图片 {local_count} 张（不占上限、不清理）。" if local_count else ""
            self._normal_hint.setText("超上限只清最早入库的普通图；收藏永远豁免。" + local_hint)
        self._favorite_value.setText(f"{favs} 张")
        self._favorite_hint.setText("不占普通库上限，也不会被自动清理。")

        cats = " + ".join(C.CATEGORY_LABELS[c] for c in C.CATEGORIES if c in cfg.categories)
        purs = " + ".join(C.PURITY_LABELS[p] for p in C.PURITIES if p in cfg.purity)
        self._filter_value.setText(f"{cats} · {purs}")
        self._filter_value.setStyleSheet(f"color: {TEXT}; font-size: 15.5px; font-weight: 700;")
        sort_label = dict(C.SORT_OPTIONS).get(cfg.sorting, cfg.sorting)
        sort_arrow = "↓" if cfg.order == "desc" else "↑"
        if cfg.include_tags:
            min_res = cfg.tag_min_resolution if cfg.tag_filter_override else cfg.min_resolution
            ratio = (cfg.tag_ratio if cfg.tag_filter_override else cfg.ratio) or "不限比例"
            mode = "任一" if cfg.tag_match == "any" else "全部"
            tag_line = f"标签 {mode}匹配 {len(cfg.include_tags)} 个 · {min_res.replace('x', '×')} · {ratio.replace('x', ':')}"
        else:
            tag_line = f"≥{cfg.min_resolution.replace('x', '×')} · {(cfg.ratio or '不限比例').replace('x', ':')}"
        self._filter_hint.setText(f"{tag_line} · {sort_label}{sort_arrow}")
        self.refresh_controls()
        self._refresh_countdown()

    def refresh_controls(self) -> None:
        if not hasattr(self, "_primary_btn"):
            return
        svc = self.service
        cfg = svc.config
        busy = svc.busy
        current = svc.current
        has_items = svc.db.count_all() > 0
        if not has_items and current is None:
            self._primary_btn.setText("正在抓取第一张…" if busy else "抓取第一张")
        else:
            self._primary_btn.setText("正在处理…" if busy else "换一张")
        self._primary_btn.setEnabled(not busy)
        self._primary_btn.setIcon(
            icons.icon(
                "sparkles" if (current is None and not has_items) else "next",
                theme_mod.on_accent(),
                17,
            )
        )

        if current is not None:
            self._favorite_btn.setEnabled(True)
            if current.favorite:
                self._favorite_btn.setText("已收藏")
                self._favorite_btn.setIcon(icons.heart_icon(True, 15))
            else:
                self._favorite_btn.setText("收藏当前")
                self._favorite_btn.setIcon(icons.heart_icon(False, 15))
        else:
            self._favorite_btn.setEnabled(False)
            self._favorite_btn.setText("收藏当前")
            self._favorite_btn.setIcon(icons.heart_icon(False, 15))

        if not cfg.auto_rotate:
            self._pause_btn.setEnabled(False)
            self._pause_btn.setText("自动轮播已关闭")
            self._pause_btn.setIcon(icons.icon("pause", MUTED_2, 15))
        else:
            self._pause_btn.setEnabled(True)
            if svc.paused:
                self._pause_btn.setText("继续轮播")
                self._pause_btn.setIcon(icons.icon("play", TEXT_SOFT, 15))
            else:
                self._pause_btn.setText("暂停轮播")
                self._pause_btn.setIcon(icons.icon("pause", TEXT_SOFT, 15))
        self._fetch_btn.setEnabled(not busy)
        self._fetch_btn.setText("正在抓取…" if busy and svc.busy_reason.startswith("正在抓取") else "只抓一张入库，不换桌面")

    def refresh_schedule(self) -> None:
        """Cheap refresh for interval / auto / rotation-mode-only changes."""
        if not hasattr(self, "_mode_label"):
            return
        cfg = self.service.config
        mode_label = C.ROTATION_MODE_LABELS.get(cfg.rotation_mode, cfg.rotation_mode)
        self._header_subtitle.setText(
            f"每 {cfg.rotate_interval_min} 分钟换一张；追新会优先抓新图，收藏的壁纸永远安全。"
        )
        self._mode_label.setText(f"当前模式：{mode_label} · 每 {cfg.rotate_interval_min} 分钟")
        self._mode_desc.setText(C.ROTATION_MODE_DESCRIPTIONS.get(cfg.rotation_mode, ""))
        self.refresh_controls()
        self._refresh_countdown()

    def refresh_theme(self) -> None:
        """Re-tint custom icons after an accent palette change."""
        for label, icon_name in getattr(self, "_stat_icons", []):
            label.setPixmap(icons.pixmap(icon_name, theme_mod.accent(), 16))
        self.refresh_controls()
        self._refresh_countdown()

    def _refresh_countdown(self) -> None:
        if not hasattr(self, "_countdown_label"):
            return
        svc = self.service
        cfg = svc.config
        seconds = svc.countdown_seconds()
        if not cfg.auto_rotate:
            label = "已关闭"
            running = False
            status_text = "自动轮播已关闭"
            value = 0
        elif svc.paused:
            label = "已暂停"
            running = False
            status_text = "自动轮播 · 已暂停"
            value = 0
        else:
            label = format_countdown(seconds, paused=False)
            running = True
            status_text = "自动轮播 · 运行中"
            total = max(1, cfg.rotate_interval_min * 60)
            value = int(1000 * max(0, seconds if seconds is not None else 0) / total)
        self._countdown_label.setText(label)
        self._progress.setValue(max(0, min(1000, value)))
        self._status_chip.set_state(running, status_text)

    # ------------------------------------------------------------------ actions
    def _on_primary(self) -> None:
        if self.service.busy:
            return
        if self.service.current is None and self.service.db.count_all() == 0:
            self.service.manual_first_wallpaper()
        else:
            self.service.manual_next()

    def _toggle_favorite(self) -> None:
        current = self.service.current
        if current is not None:
            self.service.toggle_favorite(current.id)

    def _toggle_pause(self) -> None:
        self.service.toggle_paused()
