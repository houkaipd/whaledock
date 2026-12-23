"""Fetch rules and rotation settings — mirrors the site's filter bar and tags."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..config import Config, normalize_tag
from ..recommendations import recommend_tags
from ..service import AppService, friendly_error
from . import icons
from . import theme as theme_mod
from .background import FrostedFrame
from .theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BORDER,
    GOLD,
    MUTED,
    MUTED_2,
    RED,
    TEXT,
    TEXT_SOFT,
    repolish,
)
from .widgets import (
    ComboBox,
    FlowLayout,
    Switch,
    TagButton,
    clear_layout,
    make_divider,
    make_page_header,
)


class ModeCard(QFrame):
    clicked = Signal(str)

    def __init__(self, key: str, title: str, description: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("modeCard")
        self.setProperty("selected", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(72)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        title_label = QLabel(title)
        title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        title_label.setStyleSheet(f"color: {TEXT}; font-size: 13.5px; font-weight: 700;")
        top.addWidget(title_label)
        top.addStretch(1)
        self._check = QLabel()
        self._check.setPixmap(icons.pixmap("check", theme_mod.accent_bright(), 16))
        self._check.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._check.hide()
        top.addWidget(self._check)
        layout.addLayout(top)
        desc = QLabel(description)
        desc.setWordWrap(True)
        desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        desc.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        layout.addWidget(desc)

    def refresh_theme(self) -> None:
        self._check.setPixmap(icons.pixmap("check", theme_mod.accent_bright(), 16))

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        changed = (self.property("selected") == "true") != selected
        if changed:
            self.setProperty("selected", "true" if selected else "false")
            repolish(self)
        self._check.setVisible(selected)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)


class RulesPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._loading = False
        self._cat_buttons: dict[str, QPushButton] = {}
        self._purity_buttons: dict[str, QPushButton] = {}
        self._mode_cards: dict[str, ModeCard] = {}
        self._tag_include_host: QWidget | None = None
        self._tag_exclude_host: QWidget | None = None
        self._build_ui()
        self.service.config_changed.connect(self._on_config_changed)
        self.service.api_key_changed.connect(self._on_api_key_changed)
        self.service.library_changed.connect(self._refresh_recommended_tags)
        self._sync_from_config()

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
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(28, 22, 28, 28)
        self._content_layout.setSpacing(14)

        self._saved_hint = QLabel("修改会自动保存")
        self._saved_hint.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        self._saved_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._content_layout.addWidget(
            make_page_header(
                "抓取与轮播",
                "筛选条件对齐 Wallhaven 搜索栏；标签可以精确定位。所有改动自动保存，下次抓取生效。",
                self._saved_hint,
            )
        )

        self._build_filter_card()
        self._build_tag_card()
        self._build_rotation_card()
        self._content_layout.addStretch(1)

    # ------------------------------------------------------------------ filter card
    def _build_filter_card(self) -> None:
        card = FrostedFrame(radius=18, tint=0.74)
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 15, 18, 16)
        v.setSpacing(10)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title = QLabel("网站筛选")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("和网页的搜索筛选器对应；无标签时按这一套抓热度榜")
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        header.addSpacing(8)
        header.addWidget(hint)
        header.addStretch(1)
        self._sync_account_btn = QPushButton("从账号同步")
        self._sync_account_btn.setProperty("variant", "ghost")
        self._sync_account_btn.setIcon(icons.icon("refresh", MUTED, 14))
        self._sync_account_btn.setIconSize(QSize(14, 14))
        self._sync_account_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_account_btn.setToolTip("读取 Wallhaven 账号的分类、内容尺度、榜单范围和标签黑名单")
        self._sync_account_btn.clicked.connect(self._sync_from_account)
        header.addWidget(self._sync_account_btn)
        v.addLayout(header)

        # Category toggles — same three as the site.
        cat_row = QHBoxLayout()
        cat_row.setContentsMargins(0, 0, 0, 0)
        cat_row.setSpacing(8)
        cat_label = QLabel("分类")
        cat_label.setObjectName("fieldLabel")
        cat_label.setFixedWidth(64)
        cat_row.addWidget(cat_label)
        for key in C.CATEGORIES:
            button = QPushButton(C.CATEGORY_LABELS[key])
            button.setProperty("variant", "category")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumWidth(92)
            button.setToolTip(C.CATEGORY_TOOLTIPS.get(key, ""))
            button.clicked.connect(self._on_category_clicked)
            self._cat_buttons[key] = button
            cat_row.addWidget(button)
        cat_row.addStretch(1)
        v.addLayout(cat_row)

        # Purity toggles — colours mirror the site (green / gold / red).
        purity_row = QHBoxLayout()
        purity_row.setContentsMargins(0, 0, 0, 0)
        purity_row.setSpacing(8)
        purity_label = QLabel("内容尺度")
        purity_label.setObjectName("fieldLabel")
        purity_label.setFixedWidth(64)
        purity_row.addWidget(purity_label)
        for key in C.PURITIES:
            button = QPushButton(C.PURITY_LABELS[key])
            button.setProperty("variant", key)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumWidth(118)
            button.setToolTip(C.PURITY_TOOLTIPS.get(key, ""))
            button.clicked.connect(self._on_purity_clicked)
            self._purity_buttons[key] = button
            purity_row.addWidget(button)
        purity_row.addStretch(1)
        v.addLayout(purity_row)
        scale_note = QLabel(
            "尺度说明：全年龄 = 适合工作场所，无裸露或明显性暗示；轻度擦边 = 内衣/泳装/轻度挑逗，但不露骨；"
            "仅限成人 = 露骨内容（需要 API 密钥，且 Wallhaven 账号允许）。鼠标停在按钮上也有官网原文对照。"
        )
        scale_note.setWordWrap(True)
        scale_note.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(scale_note)

        # Resolution / ratio / color.
        res_row = QHBoxLayout()
        res_row.setContentsMargins(0, 2, 0, 0)
        res_row.setSpacing(12)
        self._min_res_combo = ComboBox()
        self._ratio_combo = ComboBox()
        self._color_combo = ComboBox()
        self._fill_combo(self._min_res_combo, C.RESOLUTION_OPTIONS)
        self._fill_combo(self._ratio_combo, C.RATIO_OPTIONS)
        self._fill_combo(self._color_combo, C.COLOR_OPTIONS)
        self._min_res_combo.setFixedWidth(188)
        self._ratio_combo.setFixedWidth(152)
        self._color_combo.setFixedWidth(134)
        res_row.addLayout(self._field("最低分辨率", self._min_res_combo))
        res_row.addLayout(self._field("画面比例", self._ratio_combo))
        res_row.addLayout(self._field("颜色", self._color_combo))
        res_row.addStretch(1)
        v.addLayout(res_row)

        # Sorting / order / toplist range / 4K preference.
        sort_row = QHBoxLayout()
        sort_row.setContentsMargins(0, 0, 0, 0)
        sort_row.setSpacing(12)
        self._sort_combo = ComboBox()
        self._order_combo = ComboBox()
        self._top_range_combo = ComboBox()
        self._fill_combo(self._sort_combo, C.SORT_OPTIONS)
        self._fill_combo(self._order_combo, C.ORDER_OPTIONS)
        self._fill_combo(self._top_range_combo, C.TOP_RANGE_OPTIONS)
        self._sort_combo.setFixedWidth(134)
        self._order_combo.setFixedWidth(92)
        self._top_range_combo.setFixedWidth(106)
        sort_row.addLayout(self._field("排序", self._sort_combo))
        sort_row.addLayout(self._field("顺序", self._order_combo))
        self._top_range_field = self._field("榜单范围", self._top_range_combo)
        sort_row.addLayout(self._top_range_field)
        sort_row.addSpacing(8)
        self._prefer_4k = Switch()
        switch_col = QVBoxLayout()
        switch_col.setContentsMargins(0, 0, 0, 0)
        switch_col.setSpacing(4)
        sw_row = QHBoxLayout()
        sw_row.setContentsMargins(0, 0, 0, 0)
        sw_row.setSpacing(7)
        sw_row.addWidget(self._prefer_4k)
        sw_label = QLabel("4K 优先")
        sw_label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12px;")
        sw_row.addWidget(sw_label)
        sw_row.addStretch(1)
        switch_col.addStretch(1)
        switch_col.addLayout(sw_row)
        switch_col.addStretch(1)
        sort_row.addLayout(switch_col)
        sort_row.addStretch(1)
        v.addLayout(sort_row)

        note = QLabel(
            "网页里的「分辨率」是筛选门槛，不会把图压成那个尺寸；仓库存原图，设为桌面时铺满屏幕。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(note)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        preview_link = QPushButton("用当前条件去「发现」预览 →")
        preview_link.setProperty("variant", "link")
        preview_link.setCursor(Qt.CursorShape.PointingHandCursor)
        preview_link.clicked.connect(lambda: self.navigate_requested.emit("discover"))
        bottom.addWidget(preview_link)
        bottom.addStretch(1)
        v.addLayout(bottom)
        self._content_layout.addWidget(card)

        # Connect change signals only after initial values are set by _sync_from_config.
        self._min_res_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._ratio_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._color_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        self._order_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._top_range_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._prefer_4k.toggled.connect(lambda _: self._apply_filter_change())

    def _field(self, label_text: str, widget: QWidget) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        label = QLabel(label_text)
        label.setObjectName("fieldLabel")
        col.addWidget(label)
        col.addWidget(widget)
        return col

    @staticmethod
    def _fill_combo(combo: ComboBox, options: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> None:
        for value, label in options:
            combo.addItem(label, value)

    # ------------------------------------------------------------------ tags card
    def _build_tag_card(self) -> None:
        card = FrostedFrame(radius=18, tint=0.74)
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 15, 18, 16)
        v.setSpacing(9)

        header = QHBoxLayout()
        title = QLabel("抓取标签")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("从壁纸详情点标签也能一键加入或排除；标签保留 Wallhaven 英文原文，支持精确多词匹配")
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        header.addSpacing(8)
        header.addWidget(hint)
        header.addStretch(1)
        v.addLayout(header)

        include_head = QHBoxLayout()
        include_head.setContentsMargins(0, 0, 0, 0)
        inc_title = QLabel("包含标签")
        inc_title.setObjectName("fieldLabel")
        include_head.addWidget(inc_title)
        include_head.addSpacing(10)
        self._match_any_btn = QPushButton("满足任一")
        self._match_all_btn = QPushButton("满足全部")
        self._match_group = QButtonGroup(self)
        self._match_group.setExclusive(True)
        for btn in (self._match_any_btn, self._match_all_btn):
            btn.setProperty("variant", "filter")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(self._on_tag_match_clicked)
            self._match_group.addButton(btn)
            include_head.addWidget(btn)
        include_head.addSpacing(8)
        self._match_hint = QLabel("")
        self._match_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        include_head.addWidget(self._match_hint)
        include_head.addStretch(1)
        v.addLayout(include_head)

        self._tag_include_host = QWidget()
        self._tag_include_host.setObjectName("scrollContent")
        self._tag_include_layout = FlowLayout(self._tag_include_host, spacing=6)
        v.addWidget(self._tag_include_host)

        reco_head = QHBoxLayout()
        reco_head.setContentsMargins(0, 0, 0, 0)
        reco_head.setSpacing(8)
        reco_title = QLabel("推荐标签")
        reco_title.setObjectName("fieldLabel")
        reco_head.addWidget(reco_title)
        reco_hint = QLabel("按壁纸里出现次数排序 · 点一下就能加入包含标签")
        reco_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        reco_head.addWidget(reco_hint)
        reco_head.addStretch(1)
        v.addLayout(reco_head)
        self._tag_reco_host = QWidget()
        self._tag_reco_host.setObjectName("scrollContent")
        self._tag_reco_layout = FlowLayout(self._tag_reco_host, spacing=6)
        v.addWidget(self._tag_reco_host)

        add_inc_row = QHBoxLayout()
        add_inc_row.setContentsMargins(0, 0, 0, 0)
        add_inc_row.setSpacing(8)
        self._include_input = QLineEdit()
        self._include_input.setPlaceholderText("手动添加包含标签，回车确认，例如 black pantyhose")
        self._include_input.returnPressed.connect(lambda: self._add_manual_tag("include"))
        add_inc_row.addWidget(self._include_input, 1)
        inc_add = QPushButton("添加")
        inc_add.setProperty("variant", "secondary")
        inc_add.setCursor(Qt.CursorShape.PointingHandCursor)
        inc_add.clicked.connect(lambda: self._add_manual_tag("include"))
        add_inc_row.addWidget(inc_add)
        v.addLayout(add_inc_row)

        v.addWidget(make_divider())

        exc_title = QLabel("排除标签（完整标签名）")
        exc_title.setObjectName("fieldLabel")
        v.addWidget(exc_title)
        self._tag_exclude_host = QWidget()
        self._tag_exclude_host.setObjectName("scrollContent")
        self._tag_exclude_layout = FlowLayout(self._tag_exclude_host, spacing=6)
        v.addWidget(self._tag_exclude_host)
        add_exc_row = QHBoxLayout()
        add_exc_row.setContentsMargins(0, 0, 0, 0)
        add_exc_row.setSpacing(8)
        self._exclude_input = QLineEdit()
        self._exclude_input.setPlaceholderText("手动添加排除标签，例如 text")
        self._exclude_input.returnPressed.connect(lambda: self._add_manual_tag("exclude"))
        add_exc_row.addWidget(self._exclude_input, 1)
        exc_add = QPushButton("添加")
        exc_add.setProperty("variant", "secondary")
        exc_add.setCursor(Qt.CursorShape.PointingHandCursor)
        exc_add.clicked.connect(lambda: self._add_manual_tag("exclude"))
        add_exc_row.addWidget(exc_add)
        v.addLayout(add_exc_row)

        # Tag-only override card.
        override_frame = QFrame()
        override_frame.setObjectName("cardSoft")
        ov = QVBoxLayout(override_frame)
        ov.setContentsMargins(14, 11, 14, 12)
        ov.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self._tag_override_switch = Switch()
        top.addWidget(self._tag_override_switch)
        ov_title = QLabel("标签抓取使用独立的放宽筛选")
        ov_title.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 600;")
        top.addWidget(ov_title)
        top.addStretch(1)
        ov.addLayout(top)
        ov_hint = QLabel(
            "标签的热度池很小（pantyhose 约 10 张、black pantyhose 约 4 张），所以启用标签时默认改用下面这套："
            "≥1920×1080、不限比例、横向优先。关掉它就沿用主筛选。分类、尺度和排序仍沿用上方。"
        )
        ov_hint.setWordWrap(True)
        ov_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        ov.addWidget(ov_hint)
        self._tag_filter_controls = QWidget()
        ctl = QHBoxLayout(self._tag_filter_controls)
        ctl.setContentsMargins(0, 0, 0, 0)
        ctl.setSpacing(12)
        self._tag_min_res_combo = ComboBox()
        self._tag_ratio_combo = ComboBox()
        self._fill_combo(self._tag_min_res_combo, C.RESOLUTION_OPTIONS)
        self._fill_combo(self._tag_ratio_combo, C.RATIO_OPTIONS)
        self._tag_min_res_combo.setFixedWidth(188)
        self._tag_ratio_combo.setFixedWidth(152)
        ctl.addLayout(self._field("标签最低分辨率", self._tag_min_res_combo))
        ctl.addLayout(self._field("标签画面比例", self._tag_ratio_combo))
        ctl.addSpacing(4)
        sw_col = QVBoxLayout()
        sw_col.setSpacing(4)
        self._tag_landscape_switch = Switch()
        self._tag_4k_switch = Switch()
        for sw, text in ((self._tag_landscape_switch, "横向优先"), (self._tag_4k_switch, "4K 优先")):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(7)
            row.addWidget(sw)
            lab = QLabel(text)
            lab.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12px;")
            row.addWidget(lab)
            row.addStretch(1)
            sw_col.addLayout(row)
        ctl.addLayout(sw_col)
        ctl.addStretch(1)
        ov.addWidget(self._tag_filter_controls)
        v.addWidget(override_frame)

        fallback_row = QHBoxLayout()
        fallback_row.setContentsMargins(0, 2, 0, 0)
        fallback_row.setSpacing(8)
        self._fallback_switch = Switch()
        fallback_row.addWidget(self._fallback_switch)
        fb_text = QVBoxLayout()
        fb_text.setSpacing(1)
        fb_title = QLabel("热门 / 榜单抓空后，自动按「最新」补货")
        fb_title.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        fb_hint = QLabel("默认开启，让 10 分钟轮播不会因为热门池只有几百张就停摆；4K / 横向偏好仍然生效。")
        fb_hint.setWordWrap(True)
        fb_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        fb_text.addWidget(fb_title)
        fb_text.addWidget(fb_hint)
        fallback_row.addLayout(fb_text, 1)
        v.addLayout(fallback_row)

        self._content_layout.addWidget(card)

        self._tag_override_switch.toggled.connect(lambda _: self._apply_filter_change())
        self._tag_min_res_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._tag_ratio_combo.currentIndexChanged.connect(lambda _: self._apply_filter_change())
        self._tag_landscape_switch.toggled.connect(lambda _: self._apply_filter_change())
        self._tag_4k_switch.toggled.connect(lambda _: self._apply_filter_change())
        self._fallback_switch.toggled.connect(lambda _: self._apply_filter_change())

    # ------------------------------------------------------------------ rotation card
    def _build_rotation_card(self) -> None:
        card = FrostedFrame(radius=18, tint=0.74)
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 15, 18, 16)
        v.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("轮播模式")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("换壁纸时，从本地仓库里怎么挑下一张")
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        header.addSpacing(8)
        header.addWidget(hint)
        header.addStretch(1)
        v.addLayout(header)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for index, (key, label, desc) in enumerate(C.ROTATION_MODES):
            mode = ModeCard(key, label, desc)
            mode.clicked.connect(self._on_mode_clicked)
            self._mode_cards[key] = mode
            grid.addWidget(mode, index // 3, index % 3)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        v.addLayout(grid)

        timing = QHBoxLayout()
        timing.setContentsMargins(0, 2, 0, 0)
        timing.setSpacing(10)
        self._fetch_combo = ComboBox()
        self._fetch_combo.setFixedWidth(146)
        self._populate_interval_combo(self._fetch_combo)
        self._rotate_combo = ComboBox()
        self._rotate_combo.setFixedWidth(146)
        self._populate_interval_combo(self._rotate_combo)
        timing.addWidget(self._field_label("抓取间隔"))
        timing.addWidget(self._fetch_combo)
        timing.addSpacing(8)
        timing.addWidget(self._field_label("轮播间隔"))
        timing.addWidget(self._rotate_combo)
        timing.addSpacing(8)
        self._lock_btn = QPushButton("抓取间隔 = 轮播间隔")
        self._lock_btn.setProperty("variant", "filter")
        self._lock_btn.setCheckable(True)
        self._lock_btn.setIcon(icons.icon("lock", TEXT_SOFT, 14))
        self._lock_btn.setIconSize(QSize(14, 14))
        self._lock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lock_btn.setToolTip(
            "锁定后改任意一个间隔，另一个会跟着变；打开锁定时以当前抓取间隔为准。"
        )
        timing.addWidget(self._lock_btn)
        timing.addStretch(1)
        v.addLayout(timing)

        auto_row = QHBoxLayout()
        auto_row.setContentsMargins(0, 0, 0, 0)
        auto_row.setSpacing(8)
        self._auto_fetch_switch = Switch()
        auto_row.addWidget(self._auto_fetch_switch)
        auto_row.addWidget(self._inline_label("自动抓取"))
        auto_row.addSpacing(14)
        self._auto_rotate_switch = Switch()
        auto_row.addWidget(self._auto_rotate_switch)
        auto_row.addWidget(self._inline_label("自动更换"))
        auto_row.addStretch(1)
        v.addLayout(auto_row)

        hint = QLabel(
            "只有鲸坞在运行（含缩到托盘）时定时任务才生效。点开下拉列表选时间；修改后会重新开始计时。"
            "「抓取间隔 = 轮播间隔」锁定后，改任意一个，另一个会一起变。"
            "「按分类」按照 综合 → 动漫插画 → 人物 轮流挑，空分类会跳过。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(hint)
        self._content_layout.addWidget(card)

        self._fetch_combo.currentIndexChanged.connect(lambda _: self._on_interval_changed("fetch"))
        self._rotate_combo.currentIndexChanged.connect(lambda _: self._on_interval_changed("rotate"))
        self._lock_btn.toggled.connect(lambda _: self._apply_rotation_change())
        self._auto_fetch_switch.toggled.connect(lambda _: self._apply_rotation_change())
        self._auto_rotate_switch.toggled.connect(lambda _: self._apply_rotation_change())

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    def _inline_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12px;")
        return label

    # ------------------------------------------------------------------ sync config -> widgets
    def _on_config_changed(self) -> None:
        self._sync_from_config()

    def refresh(self) -> None:
        self._sync_from_config()

    def _on_api_key_changed(self, has_key: bool) -> None:
        # Nothing to enable in this page itself; NSFW selection is checked on click.
        pass

    def _sync_from_config(self) -> None:
        cfg = self.service.config
        self._loading = True
        try:
            for key, button in self._cat_buttons.items():
                button.setChecked(key in cfg.categories)
            for key, button in self._purity_buttons.items():
                button.setChecked(key in cfg.purity)
            self._set_combo(self._min_res_combo, cfg.min_resolution)
            self._set_combo(self._ratio_combo, cfg.ratio)
            self._set_combo(self._color_combo, cfg.color)
            self._set_combo(self._sort_combo, cfg.sorting)
            self._set_combo(self._order_combo, cfg.order)
            self._set_combo(self._top_range_combo, cfg.top_range)
            self._prefer_4k.setChecked(cfg.prefer_4k)
            self._sync_top_range_visibility()

            self._match_any_btn.setChecked(cfg.tag_match != "all")
            self._match_all_btn.setChecked(cfg.tag_match == "all")
            self._match_hint.setText(
                "命中任意一个标签就算候选，池子更大"
                if cfg.tag_match != "all"
                else "必须同时拥有全部标签；会用详情读取做精确校验"
            )
            self._rebuild_tag_chips()
            self._refresh_recommended_tags()

            self._tag_override_switch.setChecked(cfg.tag_filter_override)
            self._set_combo(self._tag_min_res_combo, cfg.tag_min_resolution)
            self._set_combo(self._tag_ratio_combo, cfg.tag_ratio)
            self._tag_landscape_switch.setChecked(cfg.tag_prefer_landscape)
            self._tag_4k_switch.setChecked(cfg.tag_prefer_4k)
            self._tag_filter_controls.setEnabled(cfg.tag_filter_override)
            self._fallback_switch.setChecked(cfg.fallback_latest)

            for key, mode_card in self._mode_cards.items():
                mode_card.set_selected(key == cfg.rotation_mode)
            self._sync_timing_controls(cfg)
        finally:
            self._loading = False

    @staticmethod
    def _set_combo(combo: ComboBox, value: Any) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _sync_top_range_visibility(self) -> None:
        if self._sort_combo.currentData() == "toplist":
            self._top_range_field.itemAt(0).widget().show()
            self._top_range_combo.show()
        else:
            self._top_range_field.itemAt(0).widget().hide()
            self._top_range_combo.hide()

    # ------------------------------------------------------------------ config mutation
    def _apply_filter_change(self) -> None:
        if self._loading:
            return
        cfg = self.service.config.copy()
        cfg.categories = [k for k, b in self._cat_buttons.items() if b.isChecked()]
        cfg.purity = [k for k, b in self._purity_buttons.items() if b.isChecked()]
        if not cfg.categories or not cfg.purity:
            self._revert_filter_widgets("至少保留一个分类和一个内容尺度。")
            return
        if "nsfw" in cfg.purity and not self.service.api_key:
            self._revert_filter_widgets("开启「仅限成人」尺度需要先在「设置」里保存有效 API 密钥。")
            return
        cfg.min_resolution = str(self._min_res_combo.currentData())
        cfg.ratio = str(self._ratio_combo.currentData() or "")
        cfg.color = str(self._color_combo.currentData() or "")
        cfg.sorting = str(self._sort_combo.currentData())
        cfg.order = str(self._order_combo.currentData())
        cfg.top_range = str(self._top_range_combo.currentData())
        cfg.prefer_4k = self._prefer_4k.isChecked()
        cfg.tag_match = "all" if self._match_all_btn.isChecked() else "any"
        cfg.tag_filter_override = self._tag_override_switch.isChecked()
        cfg.tag_min_resolution = str(self._tag_min_res_combo.currentData())
        cfg.tag_ratio = str(self._tag_ratio_combo.currentData() or "")
        cfg.tag_prefer_landscape = self._tag_landscape_switch.isChecked()
        cfg.tag_prefer_4k = self._tag_4k_switch.isChecked()
        cfg.fallback_latest = self._fallback_switch.isChecked()
        self._commit_config(cfg, reset_schedule=False, hint="已自动保存 · 下次抓取生效")

    def _revert_filter_widgets(self, message: str) -> None:
        self._loading = True
        try:
            cfg = self.service.config
            for key, button in self._cat_buttons.items():
                button.setChecked(key in cfg.categories)
            for key, button in self._purity_buttons.items():
                button.setChecked(key in cfg.purity)
        finally:
            self._loading = False
        self.service.notice.emit(message, "info")

    def _on_category_clicked(self) -> None:
        if self._loading:
            return
        if not any(b.isChecked() for b in self._cat_buttons.values()):
            self._revert_filter_widgets("至少保留一个分类。")
            return
        self._apply_filter_change()

    def _on_purity_clicked(self) -> None:
        if self._loading:
            return
        if not any(b.isChecked() for b in self._purity_buttons.values()):
            self._revert_filter_widgets("至少保留一个内容尺度。")
            return
        if self._purity_buttons["nsfw"].isChecked() and not self.service.api_key:
            self._revert_filter_widgets("开启「仅限成人」尺度需要先在「设置」里保存有效 API 密钥。")
            return
        self._apply_filter_change()

    def _on_sort_changed(self, _index: int) -> None:
        self._sync_top_range_visibility()
        self._apply_filter_change()

    # ------------------------------------------------------------------ interval controls
    @staticmethod
    def _interval_label(minutes: int) -> str:
        minutes = int(minutes)
        if minutes >= 1440 and minutes % 1440 == 0:
            return f"{minutes // 1440} 天"
        if minutes >= 60 and minutes % 60 == 0:
            return f"{minutes // 60} 小时"
        return f"{minutes} 分钟"

    def _populate_interval_combo(self, combo: ComboBox) -> None:
        combo.blockSignals(True)
        try:
            for value in C.INTERVAL_OPTIONS:
                combo.addItem(self._interval_label(value), value)
            combo.addItem("自定义…", -1)
        finally:
            combo.blockSignals(False)

    def _ensure_interval_item(self, combo: ComboBox, minutes: int) -> None:
        minutes = int(minutes)
        if combo.findData(minutes) >= 0:
            return
        insert_at = max(0, combo.findData(-1))
        for index in range(combo.count()):
            data = combo.itemData(index)
            if isinstance(data, int) and data != -1 and data > minutes:
                insert_at = index
                break
        combo.blockSignals(True)
        try:
            combo.insertItem(insert_at, self._interval_label(minutes), minutes)
        finally:
            combo.blockSignals(False)

    def _set_interval_combo(self, combo: ComboBox, minutes: int) -> None:
        minutes = max(1, min(1440, int(minutes)))
        self._ensure_interval_item(combo, minutes)
        combo.blockSignals(True)
        try:
            index = combo.findData(minutes)
            if index >= 0:
                combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(False)

    @staticmethod
    def _combo_interval(combo: ComboBox, fallback: int) -> int:
        data = combo.currentData()
        return int(data) if isinstance(data, int) and data > 0 else int(fallback)

    def _sync_timing_controls(self, cfg: Config) -> None:
        was_loading = self._loading
        self._loading = True
        try:
            self._set_interval_combo(self._fetch_combo, cfg.fetch_interval_min)
            self._set_interval_combo(self._rotate_combo, cfg.rotate_interval_min)
            self._auto_fetch_switch.setChecked(bool(cfg.auto_fetch))
            self._auto_rotate_switch.setChecked(bool(cfg.auto_rotate))
            self._lock_btn.setChecked(bool(cfg.interval_locked))
            self._lock_btn.setText(
                "已锁定：抓取 = 轮播" if cfg.interval_locked else "抓取间隔 = 轮播间隔"
            )
        finally:
            self._loading = was_loading

    def refresh_schedule(self) -> None:
        """Sync only the timing widgets after a light schedule signal."""
        if not hasattr(self, "_fetch_combo"):
            return
        self._sync_timing_controls(self.service.config)

    def _on_interval_changed(self, which: str) -> None:
        if self._loading:
            return
        combo = self._fetch_combo if which == "fetch" else self._rotate_combo
        data = combo.currentData()
        if data == -1:
            cfg = self.service.config
            current = cfg.fetch_interval_min if which == "fetch" else cfg.rotate_interval_min
            value, ok = QInputDialog.getInt(
                self,
                "自定义间隔",
                "多少分钟？（1–1440）",
                int(current),
                1,
                1440,
                1,
            )
            if not ok:
                self.refresh_schedule()
                return
            self._set_interval_combo(combo, value)
            data = int(value)
        try:
            minutes = int(data)
        except (TypeError, ValueError):
            self.refresh_schedule()
            return
        self._apply_interval_value(which, minutes)

    def _apply_interval_value(self, which: str, minutes: int) -> None:
        cfg = self.service.config.copy()
        cfg.rotation_mode = next(
            (k for k, c in self._mode_cards.items() if c.property("selected") == "true"),
            cfg.rotation_mode,
        )
        cfg.auto_fetch = self._auto_fetch_switch.isChecked()
        cfg.auto_rotate = self._auto_rotate_switch.isChecked()
        cfg.interval_locked = self._lock_btn.isChecked()
        if which == "fetch":
            cfg.fetch_interval_min = minutes
            if cfg.interval_locked:
                cfg.rotate_interval_min = minutes
        else:
            cfg.rotate_interval_min = minutes
            if cfg.interval_locked:
                cfg.fetch_interval_min = minutes
        self._commit_schedule(cfg, hint="已自动保存 · 计时已重置")

    def _on_mode_clicked(self, key: str) -> None:
        if self._loading:
            return
        for k, card in self._mode_cards.items():
            card.set_selected(k == key)
        self._apply_rotation_change()

    def _apply_rotation_change(self) -> None:
        if self._loading:
            return
        cfg = self.service.config.copy()
        was_locked = bool(cfg.interval_locked)
        cfg.rotation_mode = next(
            (k for k, c in self._mode_cards.items() if c.property("selected") == "true"),
            cfg.rotation_mode,
        )
        fetch_value = self._combo_interval(self._fetch_combo, cfg.fetch_interval_min)
        rotate_value = self._combo_interval(self._rotate_combo, cfg.rotate_interval_min)
        cfg.fetch_interval_min = fetch_value
        cfg.rotate_interval_min = rotate_value
        cfg.auto_fetch = self._auto_fetch_switch.isChecked()
        cfg.auto_rotate = self._auto_rotate_switch.isChecked()
        cfg.interval_locked = self._lock_btn.isChecked()
        if cfg.interval_locked:
            cfg.rotate_interval_min = fetch_value
            if not was_locked and fetch_value != rotate_value:
                self.service.notice.emit(
                    f"已锁定：抓取与轮播间隔同步为 {self._interval_label(fetch_value)}。",
                    "info",
                )
        self._commit_schedule(cfg, hint="已自动保存 · 计时已重置")

    def _commit_schedule(self, cfg: Config, *, hint: str) -> None:
        try:
            self.service.apply_schedule_config(cfg, reset_schedule=True)
        except Exception as exc:
            self.service.notice.emit("保存设置失败：" + friendly_error(exc), "error")
            self._sync_from_config()
            return
        self._saved_hint.setText(hint)
        self._saved_hint.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 11.5px;")
        self._sync_timing_controls(self.service.config)

    def _commit_config(self, cfg: Config, *, reset_schedule: bool, hint: str) -> None:
        try:
            self.service.apply_config(cfg, reset_schedule=reset_schedule)
        except Exception as exc:
            self.service.notice.emit("保存设置失败：" + friendly_error(exc), "error")
            self._sync_from_config()
            return
        self._saved_hint.setText(hint)
        self._saved_hint.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 11.5px;")

    def refresh_theme(self) -> None:
        for card in self._mode_cards.values():
            card.refresh_theme()
        if self._saved_hint.text():
            self._saved_hint.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 11.5px;")

    # ------------------------------------------------------------------ tag actions
    def _on_tag_match_clicked(self) -> None:
        if self._loading:
            return
        self._apply_filter_change()

    def _rebuild_tag_chips(self) -> None:
        assert self._tag_include_host is not None and self._tag_exclude_host is not None
        clear_layout(self._tag_include_layout)
        clear_layout(self._tag_exclude_layout)
        cfg = self.service.config
        if cfg.include_tags:
            for tag in cfg.include_tags:
                btn = TagButton(tag + "  ×")
                btn.setProperty("state", "include")
                repolish(btn)
                btn.setToolTip("点击移除包含标签：" + tag)
                btn.clicked.connect(lambda _=False, t=tag: self._remove_tag("include", t))
                self._tag_include_layout.addWidget(btn)
        else:
            empty = QLabel("未设置包含标签 —— 抓取会忽略标签，只按上方主筛选的热度榜走。")
            empty.setStyleSheet(f"color: {MUTED}; font-size: 11.5px; padding: 3px 0;")
            self._tag_include_layout.addWidget(empty)
        if cfg.exclude_tags:
            for tag in cfg.exclude_tags:
                btn = TagButton(tag + "  ×")
                btn.setProperty("state", "exclude")
                repolish(btn)
                btn.setToolTip("点击取消排除：" + tag)
                btn.clicked.connect(lambda _=False, t=tag: self._remove_tag("exclude", t))
                self._tag_exclude_layout.addWidget(btn)
        else:
            empty = QLabel("没有排除标签。")
            empty.setStyleSheet(f"color: {MUTED_2}; font-size: 11.5px; padding: 2px 0;")
            self._tag_exclude_layout.addWidget(empty)

    def _refresh_recommended_tags(self) -> None:
        if not hasattr(self, "_tag_reco_layout"):
            return
        clear_layout(self._tag_reco_layout)
        cfg = self.service.config
        recs = recommend_tags(
            self.service.db.list_wallpapers(),
            include_tags=cfg.include_tags,
            exclude_tags=cfg.exclude_tags,
            limit=18,
        )
        if not recs:
            empty = QLabel("壁纸库的标签样本还不够——再抓几张不同壁纸，这里会按出现次数给出推荐。")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
            self._tag_reco_layout.addWidget(empty)
            return
        for name, count in recs:
            button = TagButton(f"{name}  {count}")
            button.setToolTip(f"在 {count} 张本地壁纸中出现过 · 点击加入包含标签")
            button.clicked.connect(lambda _=False, t=name: self._add_recommended_tag(t))
            self._tag_reco_layout.addWidget(button)

    def _add_recommended_tag(self, tag: str) -> None:
        target = normalize_tag(tag)
        if not target:
            return
        cfg = self.service.config.copy()
        cfg.include_tags = [t for t in cfg.include_tags if normalize_tag(t) != target] + [target]
        cfg.exclude_tags = [t for t in cfg.exclude_tags if normalize_tag(t) != target]
        self._commit_config(cfg, reset_schedule=False, hint="已自动保存 · 下次抓取生效")
        self.service.notice.emit(f"已把推荐标签「{tag}」加入抓取。", "success")

    def _add_manual_tag(self, which: str) -> None:
        if self._loading:
            return
        line = self._include_input if which == "include" else self._exclude_input
        tag = normalize_tag(line.text())
        if not tag:
            return
        cfg = self.service.config.copy()
        if which == "include":
            cfg.include_tags = [t for t in cfg.include_tags if normalize_tag(t) != tag]
            cfg.include_tags.append(tag)
            cfg.exclude_tags = [t for t in cfg.exclude_tags if normalize_tag(t) != tag]
            line.clear()
            message = f"已把「{tag}」加入包含标签。"
        else:
            cfg.exclude_tags = [t for t in cfg.exclude_tags if normalize_tag(t) != tag]
            cfg.exclude_tags.append(tag)
            cfg.include_tags = [t for t in cfg.include_tags if normalize_tag(t) != tag]
            line.clear()
            message = f"已把「{tag}」加入排除标签。"
        try:
            cfg.normalize()
        except Exception as exc:
            self.service.notice.emit("标签不合法：" + friendly_error(exc), "error")
            return
        self._commit_config(cfg, reset_schedule=False, hint="已自动保存 · 下次抓取生效")
        self.service.notice.emit(message + " 下次抓取生效。", "success")

    def _remove_tag(self, which: str, tag: str) -> None:
        cfg = self.service.config.copy()
        target = normalize_tag(tag)
        if which == "include":
            cfg.include_tags = [t for t in cfg.include_tags if normalize_tag(t) != target]
            message = f"已移除包含标签「{tag}」。"
        else:
            cfg.exclude_tags = [t for t in cfg.exclude_tags if normalize_tag(t) != target]
            message = f"已取消排除「{tag}」。"
        self._commit_config(cfg, reset_schedule=False, hint="已自动保存 · 下次抓取生效")
        self.service.notice.emit(message, "success")

    # ------------------------------------------------------------------ account sync
    def _sync_from_account(self) -> None:
        if not self.service.api_key:
            self.service.notice.emit("先在「设置」里保存 Wallhaven API 密钥，再同步账号筛选。", "info")
            return
        if not self._sync_account_btn.isEnabled():
            return
        self._sync_account_btn.setEnabled(False)
        self._sync_account_btn.setText("正在同步…")

        def done(data: dict[str, Any]) -> None:
            self._sync_account_btn.setEnabled(True)
            self._sync_account_btn.setText("从账号同步")
            try:
                self.service.apply_account_settings(data)
            except Exception as exc:
                self.service.notice.emit("同步账号筛选失败：" + friendly_error(exc), "error")

        def fail(error: BaseException) -> None:
            self._sync_account_btn.setEnabled(True)
            self._sync_account_btn.setText("从账号同步")
            self.service.notice.emit("同步账号筛选失败：" + friendly_error(error), "error")

        self.service.sync_account_async(done, fail)
