"""Settings: repository, normal-library limit, autostart, API key and maintenance."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import constants as C
from ..repository import format_bytes
from ..service import AppService, friendly_error
from . import icons
from . import theme as theme_mod
from .background import AccentSwatch, FrostedFrame, PresetSwatch
from .dialogs import confirm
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
)
from .widgets import ComboBox, Stepper, Switch, make_divider, make_page_header


class SettingsPage(QWidget):
    def __init__(self, service: AppService, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self._loading = False
        self._build_ui()
        self._bg_tune_timer = QTimer(self)
        self._bg_tune_timer.setSingleShot(True)
        self._bg_tune_timer.setInterval(180)
        self._bg_tune_timer.timeout.connect(self._apply_bg_tune)
        self.service.config_changed.connect(self._sync_from_config)
        self.service.library_changed.connect(self._sync_stats)
        self.service.library_changed.connect(self._sync_background_controls)
        self.service.current_changed.connect(self._sync_background_controls)
        self.service.current_changed.connect(self._sync_fit_controls)
        self.service.busy_changed.connect(self._on_busy_changed)
        self.service.api_key_changed.connect(lambda _: self._sync_key_state())
        self._sync_from_config()
        self._sync_key_state()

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
        v = QVBoxLayout(content)
        v.setContentsMargins(28, 22, 28, 28)
        v.setSpacing(14)

        self._hint_label = QLabel("修改会自动保存")
        self._hint_label.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        self._hint_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addWidget(
            make_page_header(
                "设置",
                "主题与玻璃、界面背景、桌面壁纸显示、仓库位置、普通库上限、开机自启，以及可选的 Wallhaven 账号凭证。",
                self._hint_label,
            )
        )
        v.addWidget(self._build_repo_card())
        v.addWidget(self._build_startup_card())
        v.addWidget(self._build_wallpaper_card())
        v.addWidget(self._build_theme_card())
        v.addWidget(self._build_background_card())
        v.addWidget(self._build_key_card())
        v.addWidget(self._build_maintenance_card())
        v.addStretch(1)

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        card = FrostedFrame(radius=18, tint=0.74)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 15, 18, 16)
        layout.setSpacing(9)
        return card, layout

    def _section_header(self, title: str, hint: str = "") -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        row.addWidget(label)
        if hint:
            hint_label = QLabel(hint)
            hint_label.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
            row.addWidget(hint_label)
        row.addStretch(1)
        return row

    # ------------------------------------------------------------------ repository card
    def _build_repo_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(self._section_header("本地仓库", "只管理鲸坞自己下载并登记过的图片"))

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(8)
        self._path_edit = QLineEdit()
        self._path_edit.setReadOnly(True)
        self._path_edit.setToolTip("当前壁纸仓库目录")
        self._path_edit.setMinimumHeight(36)
        path_row.addWidget(self._path_edit, 1)
        self._open_repo_btn = QPushButton("打开文件夹")
        self._open_repo_btn.setProperty("variant", "secondary")
        self._open_repo_btn.setIcon(icons.icon("folder", TEXT, 15))
        self._open_repo_btn.setIconSize(QSize(15, 15))
        self._open_repo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_repo_btn.clicked.connect(self._open_repo)
        path_row.addWidget(self._open_repo_btn)
        self._change_repo_btn = QPushButton("更改目录…")
        self._change_repo_btn.setProperty("variant", "secondary")
        self._change_repo_btn.setIcon(icons.icon("folder", TEXT, 15))
        self._change_repo_btn.setIconSize(QSize(15, 15))
        self._change_repo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._change_repo_btn.clicked.connect(self._change_repo)
        path_row.addWidget(self._change_repo_btn)
        v.addLayout(path_row)

        self._stats_label = QLabel("")
        self._stats_label.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        self._stats_label.setWordWrap(True)
        v.addWidget(self._stats_label)
        v.addWidget(make_divider())

        limit_row = QHBoxLayout()
        limit_row.setContentsMargins(0, 0, 0, 0)
        limit_row.setSpacing(8)
        limit_title = QLabel("普通壁纸上限")
        limit_title.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 600;")
        limit_row.addWidget(limit_title)
        self._limit_spin = Stepper(5, 2000, 50, " 张")
        self._limit_spin.setFixedWidth(132)
        limit_row.addWidget(self._limit_spin)
        self._limit_apply_btn = QPushButton("应用上限")
        self._limit_apply_btn.setProperty("variant", "secondary")
        self._limit_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._limit_apply_btn.clicked.connect(self._apply_limit)
        limit_row.addWidget(self._limit_apply_btn)
        limit_row.addStretch(1)
        v.addLayout(limit_row)
        limit_hint = QLabel(
            "上限只计算非收藏的 Wallhaven 壁纸；收藏和本地导入都不占名额，也永远不会被自动清理；"
            "当前壁纸同样不会被清理。超限时从最早入库的普通 Wallhaven 图开始淘汰。"
        )
        limit_hint.setWordWrap(True)
        limit_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(limit_hint)
        return card

    # ------------------------------------------------------------------ startup card
    def _build_startup_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(self._section_header("启动与托盘"))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._launch_switch = Switch()
        row.addWidget(self._launch_switch)
        self._launch_switch.toggled.connect(self._on_launch_toggled)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title = QLabel("开机自动启动（登录 Windows 后）")
        title.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        hint = QLabel("启动后直接缩在托盘里，不弹主窗口；关闭主窗口只会缩到托盘，轮播会继续。")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        text_col.addWidget(title)
        text_col.addWidget(hint)
        row.addLayout(text_col, 1)
        v.addLayout(row)
        return card

    # ------------------------------------------------------------------ desktop wallpaper display card
    def _build_wallpaper_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(
            self._section_header("桌面壁纸显示", "自动按横竖与大小选择；不拉伸，也不为了铺满而裁边")
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        label = QLabel("显示方式")
        label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        row.addWidget(label)
        self._fit_combo = ComboBox()
        for key, text, _desc in C.WALLPAPER_FIT_OPTIONS:
            self._fit_combo.addItem(text, key)
        self._fit_combo.setFixedWidth(244)
        self._fit_combo.currentIndexChanged.connect(self._on_fit_changed)
        row.addWidget(self._fit_combo)
        row.addStretch(1)
        self._fit_apply_btn = QPushButton("应用当前壁纸")
        self._fit_apply_btn.setProperty("variant", "secondary")
        self._fit_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fit_apply_btn.setToolTip("按当前显示方式重新设置一次桌面壁纸，不必等下一轮换图")
        self._fit_apply_btn.clicked.connect(self._apply_fit_now)
        row.addWidget(self._fit_apply_btn)
        v.addLayout(row)
        self._fit_hint = QLabel("")
        self._fit_hint.setWordWrap(True)
        self._fit_hint.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        v.addWidget(self._fit_hint)
        self._fit_status = QLabel("")
        self._fit_status.setWordWrap(True)
        self._fit_status.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(self._fit_status)
        note = QLabel(
            "没有放「拉伸」和「铺满裁切」：你不喜欢，自动也不会选它们。自动规则：竖图且能放进屏幕 → 居中；"
            "横图很小（宽高都不到屏幕约 3/4）→ 平铺；其余 → 适应完整显示。换图时会按这套规则重新应用。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED_2}; font-size: 10.5px;")
        v.addWidget(note)
        return card

    # ------------------------------------------------------------------ theme + glass card
    def _build_theme_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(
            self._section_header("主题与玻璃", "强调色和玻璃底色随时可换，立即生效；不用重启")
        )
        accent_label = QLabel("主题色")
        accent_label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        v.addWidget(accent_label)
        accent_row = QHBoxLayout()
        accent_row.setContentsMargins(0, 0, 0, 0)
        accent_row.setSpacing(8)
        self._accent_buttons: dict[str, AccentSwatch] = {}
        for key in C.THEME_ACCENT_KEYS:
            palette = theme_mod.ACCENT_PALETTES[key]
            button = AccentSwatch(key, palette["label"], palette["accent"])
            button.clicked.connect(lambda _=False, k=key: self._on_accent_clicked(k))
            accent_row.addWidget(button, 1)
            self._accent_buttons[key] = button
        v.addLayout(accent_row)

        glass_row = QHBoxLayout()
        glass_row.setContentsMargins(0, 4, 0, 0)
        glass_row.setSpacing(10)
        glass_label = QLabel("玻璃底色")
        glass_label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        glass_row.addWidget(glass_label)
        self._glass_combo = ComboBox()
        for key, label, _desc in theme_mod.GLASS_MODES:
            self._glass_combo.addItem(label, key)
        self._glass_combo.setFixedWidth(198)
        self._glass_combo.currentIndexChanged.connect(self._on_glass_changed)
        glass_row.addWidget(self._glass_combo)
        self._glass_hint = QLabel("")
        self._glass_hint.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        glass_row.addWidget(self._glass_hint, 1)
        v.addLayout(glass_row)
        note = QLabel(
            "中性石墨不沾颜色，最干净；跟随主题色会把强调色淡淡染进玻璃；跟随背景取色则从当前背景的平均主色里取一点颜色。"
            "主题色会同时改变按钮、链接、选中态、进度条和主要图标；壁纸和预设背景本身不会跟着变。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED_2}; font-size: 10.5px;")
        v.addWidget(note)
        return card

    # ------------------------------------------------------------------ appearance card
    def _build_background_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(
            self._section_header("界面背景", "预设渐变，或用仓库里的一张壁纸做暗化、模糊背景")
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        source_label = QLabel("背景来源")
        source_label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        row.addWidget(source_label)
        self._bg_mode_combo = ComboBox()
        for key, label in C.BACKGROUND_MODES:
            self._bg_mode_combo.addItem(label, key)
        self._bg_mode_combo.setFixedWidth(176)
        self._bg_mode_combo.currentIndexChanged.connect(self._on_bg_mode_changed)
        row.addWidget(self._bg_mode_combo)
        row.addStretch(1)
        self._bg_hint = QLabel("")
        self._bg_hint.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        row.addWidget(self._bg_hint)
        v.addLayout(row)

        # Preset swatches (3 × 2).
        self._bg_preset_page = QWidget()
        preset_grid = QGridLayout(self._bg_preset_page)
        preset_grid.setContentsMargins(0, 2, 0, 0)
        preset_grid.setHorizontalSpacing(8)
        preset_grid.setVerticalSpacing(8)
        self._bg_swatches: dict[str, PresetSwatch] = {}
        for index, (key, label, hint) in enumerate(C.BACKGROUND_PRESETS):
            swatch = PresetSwatch(key, label, hint)
            swatch.clicked.connect(self._on_bg_preset_clicked)
            preset_grid.addWidget(swatch, index // 3, index % 3)
            self._bg_swatches[key] = swatch
        for column in range(3):
            preset_grid.setColumnStretch(column, 1)
        v.addWidget(self._bg_preset_page)

        # Repository image picker (a simple live-previewed dropdown).
        self._bg_wallpaper_page = QWidget()
        wp_layout = QVBoxLayout(self._bg_wallpaper_page)
        wp_layout.setContentsMargins(0, 2, 0, 0)
        wp_layout.setSpacing(5)
        wp_row = QHBoxLayout()
        wp_row.setContentsMargins(0, 0, 0, 0)
        wp_row.setSpacing(10)
        wp_label = QLabel("选择壁纸")
        wp_label.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        wp_row.addWidget(wp_label)
        self._bg_wallpaper_combo = ComboBox()
        self._bg_wallpaper_combo.currentIndexChanged.connect(self._on_bg_wallpaper_changed)
        wp_row.addWidget(self._bg_wallpaper_combo, 1)
        wp_layout.addLayout(wp_row)
        wp_hint = QLabel(
            "只用作界面背景，不会改动当前桌面壁纸；会按下方强度做模糊、压暗并加渐变遮罩，保证文字可读。"
        )
        wp_hint.setWordWrap(True)
        wp_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        wp_layout.addWidget(wp_hint)
        v.addWidget(self._bg_wallpaper_page)

        self._bg_current_page = QWidget()
        cur_layout = QVBoxLayout(self._bg_current_page)
        cur_layout.setContentsMargins(0, 2, 0, 0)
        cur_hint = QLabel(
            "背景会跟随当前轮播的壁纸一起更换，同样按下方强度模糊与压暗。换一张壁纸，背景也跟着换。"
        )
        cur_hint.setWordWrap(True)
        cur_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        cur_layout.addWidget(cur_hint)
        v.addWidget(self._bg_current_page)

        # Strength controls: only meaningful for wallpaper-backed modes.
        self._bg_tune_widget = QWidget()
        tune_layout = QVBoxLayout(self._bg_tune_widget)
        tune_layout.setContentsMargins(0, 4, 0, 0)
        tune_layout.setSpacing(5)
        tune_row = QHBoxLayout()
        tune_row.setContentsMargins(0, 0, 0, 0)
        tune_row.setSpacing(10)
        tune_title = QLabel("壁纸背景调节")
        tune_title.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        tune_row.addWidget(tune_title)
        dim_label = QLabel("暗化")
        dim_label.setStyleSheet(f"color: {MUTED}; font-size: 12px;")
        tune_row.addSpacing(8)
        tune_row.addWidget(dim_label)
        self._bg_dim_spin = Stepper(
            C.BACKGROUND_DIM_RANGE[0],
            C.BACKGROUND_DIM_RANGE[1],
            C.DEFAULT_CONFIG["background_dim"],
            " %",
        )
        self._bg_dim_spin.spin.setSingleStep(5)
        self._bg_dim_spin.setFixedWidth(132)
        self._bg_dim_spin.valueChanged.connect(self._on_bg_tune_changed)
        tune_row.addWidget(self._bg_dim_spin)
        blur_label = QLabel("模糊")
        blur_label.setStyleSheet(f"color: {MUTED}; font-size: 12px;")
        tune_row.addSpacing(10)
        tune_row.addWidget(blur_label)
        self._bg_blur_spin = Stepper(
            C.BACKGROUND_BLUR_RANGE[0],
            C.BACKGROUND_BLUR_RANGE[1],
            C.DEFAULT_CONFIG["background_blur"],
            " px",
        )
        self._bg_blur_spin.spin.setSingleStep(2)
        self._bg_blur_spin.setFixedWidth(132)
        self._bg_blur_spin.valueChanged.connect(self._on_bg_tune_changed)
        tune_row.addWidget(self._bg_blur_spin)
        tune_row.addStretch(1)
        tune_layout.addLayout(tune_row)
        tune_hint = QLabel(
            "暗化下限留了安全值，保证页头和文字在亮图上也看得清；模糊越大越磨砂。改动稍等片刻自动生效，只作用于壁纸背景。"
        )
        tune_hint.setWordWrap(True)
        tune_hint.setStyleSheet(f"color: {MUTED_2}; font-size: 10.5px;")
        tune_layout.addWidget(tune_hint)
        v.addWidget(self._bg_tune_widget)

        note = QLabel(
            "背景只影响界面外观：预设是本地绘制的渐变光晕；壁纸背景只在内存里缩放、模糊、压暗，不会改写原图文件。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED_2}; font-size: 10.5px;")
        v.addWidget(note)
        return card

    # ------------------------------------------------------------------ API key card
    def _build_key_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(self._section_header("Wallhaven API 密钥", "可选 · 仅「仅限成人」或同步账号筛选时需要"))
        note = QLabel(
            "只抓「全年龄 / 轻度擦边」不需要密钥；「仅限成人」需要在 Wallhaven 账号设置里生成 API 密钥，并确认账号允许该尺度。"
            "密钥会先用 Windows DPAPI 加密再存到本机，只有当前 Windows 用户能解密；不会写进 config.json、日志或仓库。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        v.addWidget(note)
        self._key_status = QLabel("")
        self._key_status.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
        v.addWidget(self._key_status)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("粘贴 Wallhaven API 密钥（不会回显；留空则保持不变）")
        self._key_input.setMinimumHeight(36)
        self._key_input.returnPressed.connect(self._save_key)
        row.addWidget(self._key_input, 1)
        self._save_key_btn = QPushButton("保存并验证")
        self._save_key_btn.setProperty("variant", "secondary")
        self._save_key_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_key_btn.clicked.connect(self._save_key)
        row.addWidget(self._save_key_btn)
        self._clear_key_btn = QPushButton("清除密钥")
        self._clear_key_btn.setProperty("variant", "danger")
        self._clear_key_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_key_btn.clicked.connect(self._clear_key)
        row.addWidget(self._clear_key_btn)
        v.addLayout(row)
        self._key_msg = QLabel("")
        self._key_msg.setWordWrap(True)
        self._key_msg.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        v.addWidget(self._key_msg)
        return card

    # ------------------------------------------------------------------ maintenance card
    def _build_maintenance_card(self) -> QFrame:
        card, v = self._card()
        v.addLayout(self._section_header("数据与维护"))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title = QLabel("重置抓取历史")
        title.setStyleSheet(f"color: {TEXT_SOFT}; font-size: 12.5px; font-weight: 500;")
        hint = QLabel(
            "热门榜里抓过、淘汰过或删掉的壁纸会记在「看过」历史里，默认不再自动抓回。重置后它们可能再次出现；仓库和收藏不动。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {MUTED_2}; font-size: 11px;")
        text_col.addWidget(title)
        text_col.addWidget(hint)
        row.addLayout(text_col, 1)
        self._reset_history_btn = QPushButton("重置历史")
        self._reset_history_btn.setProperty("variant", "secondary")
        self._reset_history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_history_btn.clicked.connect(self._reset_history)
        row.addWidget(self._reset_history_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(row)
        v.addWidget(make_divider())
        footer = QLabel(
            f"鲸坞 WhaleDock v{C.APP_VERSION}  ·  Wallhaven 上的图片版权归原作者所有，仅用于本机个人壁纸轮播，请勿二次分发或商用。"
            "API 请求遵守约 45 次/分钟限速；默认每 10 分钟抓一张，不会高频打扰。"
        )
        footer.setWordWrap(True)
        footer.setStyleSheet(f"color: {MUTED_2}; font-size: 10.5px;")
        v.addWidget(footer)
        return card

    # ------------------------------------------------------------------ sync from service
    def _sync_from_config(self) -> None:
        cfg = self.service.config
        self._loading = True
        try:
            self._path_edit.setText(str(self.service.repo.repo_dir))
            self._limit_spin.setValue(cfg.max_normal)
            self._launch_switch.setChecked(bool(cfg.launch_at_login))
            self._sync_stats()
            self._sync_theme_controls()
            self._sync_fit_controls()
            self._sync_background_controls()
            self._sync_busy_controls()
        finally:
            self._loading = False

    def refresh(self) -> None:
        self._sync_from_config()
        self._sync_key_state()
        self._sync_busy_controls()

    def _sync_stats(self) -> None:
        if not hasattr(self, "_stats_label"):
            return
        normal, favs = self.service.counts()
        local = self.service.db.count_local()
        used = format_bytes(self.service.db.total_bytes())
        total = self.service.db.count_all()
        self._stats_label.setText(
            f"当前占用 {used}  ·  共 {total} 张  ·  普通 {normal}/{self.service.config.max_normal}  ·  收藏 {favs}  ·  本地 {local}（后两类不占上限）"
        )

    # ------------------------------------------------------------------ theme controls
    def _sync_theme_controls(self) -> None:
        if not hasattr(self, "_accent_buttons"):
            return
        was_loading = self._loading
        self._loading = True
        try:
            cfg = self.service.config
            for key, button in self._accent_buttons.items():
                button.setChecked(key == cfg.theme_accent)
                button.update()
            idx = self._glass_combo.findData(cfg.glass_mode)
            if idx >= 0:
                self._glass_combo.setCurrentIndex(idx)
            self._glass_hint.setText(
                theme_mod.GLASS_MODE_DESCRIPTIONS.get(cfg.glass_mode, "")
            )
        finally:
            self._loading = was_loading

    def _apply_theme_settings(self, cfg) -> None:
        try:
            self.service.apply_config(cfg, reset_schedule=False)
        except Exception as exc:
            self.service.notice.emit("保存外观设置失败：" + friendly_error(exc), "error")
        self._sync_theme_controls()

    def _on_accent_clicked(self, key: str) -> None:
        if self._loading:
            return
        if key not in theme_mod.ACCENT_PALETTES:
            return
        cfg = self.service.config.copy()
        cfg.theme_accent = key
        self._apply_theme_settings(cfg)

    def _on_glass_changed(self, _index: int) -> None:
        if self._loading:
            return
        key = str(self._glass_combo.currentData() or "")
        if key not in theme_mod.GLASS_MODE_LABELS:
            return
        cfg = self.service.config.copy()
        cfg.glass_mode = key
        self._apply_theme_settings(cfg)

    def refresh_theme(self) -> None:
        self._sync_theme_controls()
        for swatch in self._bg_swatches.values():
            swatch.update()

    # ------------------------------------------------------------------ wallpaper display controls
    def _sync_fit_controls(self) -> None:
        if not hasattr(self, "_fit_combo"):
            return
        was_loading = self._loading
        self._loading = True
        try:
            cfg = self.service.config
            idx = self._fit_combo.findData(cfg.wallpaper_fit)
            if idx >= 0:
                self._fit_combo.setCurrentIndex(idx)
            self._fit_hint.setText(
                C.WALLPAPER_FIT_DESCRIPTIONS.get(cfg.wallpaper_fit, "")
            )
            current = self.service.current
            if current is None:
                self._fit_status.setText("还没有当前壁纸；换第一张时会按上面的显示方式应用。")
            else:
                last_mode = self.service.db.get_meta("last_wallpaper_fit_mode")
                last_effect = self.service.db.get_meta("last_wallpaper_fit")
                if last_mode == cfg.wallpaper_fit and last_effect in C.WALLPAPER_FIT_LABELS:
                    if cfg.wallpaper_fit == "auto":
                        effect = f"自动 → {C.WALLPAPER_FIT_LABELS[last_effect]}"
                    else:
                        effect = C.WALLPAPER_FIT_LABELS[last_effect]
                    self._fit_status.setText(f"当前壁纸实际生效：{effect}")
                else:
                    self._fit_status.setText(
                        "当前桌面壁纸还在用旧的显示方式；点「应用当前壁纸」立即生效，或者等下次换图。"
                    )
        finally:
            self._loading = was_loading

    def _on_fit_changed(self, _index: int) -> None:
        if self._loading:
            return
        key = self._fit_combo.currentData()
        if key not in C.WALLPAPER_FIT_LABELS:
            return
        cfg = self.service.config.copy()
        cfg.wallpaper_fit = key
        try:
            self.service.apply_config(cfg, reset_schedule=False)
        except Exception as exc:
            self.service.notice.emit("保存显示方式失败：" + friendly_error(exc), "error")
            self._sync_fit_controls()
            return
        self._sync_fit_controls()
        if self.service.current is not None:
            self.service.reapply_current_wallpaper()
        self._sync_fit_controls()

    def _apply_fit_now(self) -> None:
        self.service.reapply_current_wallpaper()
        self._sync_fit_controls()

    # ------------------------------------------------------------------ background controls
    def _sync_background_controls(self) -> None:
        if not hasattr(self, "_bg_mode_combo"):
            return
        was_loading = self._loading
        self._loading = True
        try:
            cfg = self.service.config
            mode = cfg.background_mode
            index = self._bg_mode_combo.findData(mode)
            if index >= 0:
                self._bg_mode_combo.setCurrentIndex(index)
            for key, swatch in self._bg_swatches.items():
                swatch.set_selected(key == cfg.background_preset)
            self._bg_mode_combo.blockSignals(True)
            self._bg_wallpaper_combo.blockSignals(True)
            try:
                items = self.service.db.list_wallpapers()
                self._bg_wallpaper_combo.clear()
                for wp in items:
                    self._bg_wallpaper_combo.addItem(f"{wp.title}  ·  #{wp.id}", wp.id)
                chosen = cfg.background_wallpaper_id
                chosen_index = self._bg_wallpaper_combo.findData(chosen)
                if items:
                    if chosen_index < 0:
                        self._bg_wallpaper_combo.insertItem(0, "选择一张壁纸…", "")
                        chosen_index = 0
                    self._bg_wallpaper_combo.setCurrentIndex(chosen_index)
                else:
                    self._bg_wallpaper_combo.addItem("壁纸库为空——先抓一张，或使用预设背景", "")
                    self._bg_wallpaper_combo.setCurrentIndex(0)
                self._bg_wallpaper_combo.setEnabled(bool(items))
            finally:
                self._bg_wallpaper_combo.blockSignals(False)
                self._bg_mode_combo.blockSignals(False)

            self._bg_preset_page.setVisible(mode == "preset")
            self._bg_wallpaper_page.setVisible(mode == "wallpaper")
            self._bg_current_page.setVisible(mode == "current")
            self._bg_tune_widget.setVisible(mode != "preset")
            self._bg_dim_spin.setValue(int(cfg.background_dim))
            self._bg_blur_spin.setValue(int(cfg.background_blur))
            preset_name = dict((k, v) for k, v, _ in C.BACKGROUND_PRESETS).get(
                cfg.background_preset, "深海夜"
            )
            if mode == "wallpaper":
                wp = self.service.db.get(cfg.background_wallpaper_id)
                if wp is None:
                    status = "所选壁纸已不在仓库里，临时使用预设背景"
                else:
                    status = f"当前：#{wp.id} · {wp.title}"
            elif mode == "current":
                current = self.service.current
                if current is None:
                    status = "当前没有轮播中的壁纸，临时使用预设背景"
                else:
                    status = f"当前：跟随轮播 #{current.id}"
            else:
                status = f"当前：预设「{preset_name}」"
            self._bg_hint.setText(status)
        finally:
            self._loading = was_loading

    def _apply_background_config(self, cfg) -> None:
        try:
            self.service.apply_config(cfg, reset_schedule=False)
        except Exception as exc:
            self.service.notice.emit("保存背景设置失败：" + friendly_error(exc), "error")
        self._sync_background_controls()

    def _on_bg_mode_changed(self, _index: int) -> None:
        if self._loading:
            return
        mode = self._bg_mode_combo.currentData()
        cfg = self.service.config.copy()
        if mode == "wallpaper":
            items = self.service.db.list_wallpapers()
            if not items:
                self.service.notice.emit("壁纸库还是空的：先用预设背景吧，抓几张图后再来选。", "info")
                self._sync_background_controls()
                return
            chosen = cfg.background_wallpaper_id
            if self.service.db.get(chosen) is None:
                chosen = items[0].id
            cfg.background_mode = "wallpaper"
            cfg.background_wallpaper_id = chosen
        elif mode == "current":
            cfg.background_mode = "current"
        else:
            cfg.background_mode = "preset"
        self._apply_background_config(cfg)

    def _on_bg_preset_clicked(self, preset_key: str) -> None:
        if self._loading:
            return
        cfg = self.service.config.copy()
        cfg.background_mode = "preset"
        cfg.background_preset = preset_key
        self._apply_background_config(cfg)

    def _on_bg_wallpaper_changed(self, _index: int) -> None:
        if self._loading:
            return
        wallpaper_id = str(self._bg_wallpaper_combo.currentData() or "")
        if not wallpaper_id:
            self._sync_background_controls()
            return
        cfg = self.service.config.copy()
        cfg.background_mode = "wallpaper"
        cfg.background_wallpaper_id = wallpaper_id
        self._apply_background_config(cfg)

    def _on_bg_tune_changed(self, _value: int) -> None:
        if self._loading:
            return
        self._bg_tune_timer.start()

    def _apply_bg_tune(self) -> None:
        if self._loading:
            return
        dim = int(self._bg_dim_spin.value())
        blur = int(self._bg_blur_spin.value())
        cfg = self.service.config.copy()
        if dim == cfg.background_dim and blur == cfg.background_blur:
            return
        cfg.background_dim = dim
        cfg.background_blur = blur
        self._apply_background_config(cfg)

    def _sync_key_state(self) -> None:
        if not hasattr(self, "_key_status"):
            return
        has = bool(self.service.api_key)
        if has:
            self._key_status.setText("● 已保存 API 密钥（DPAPI 加密）。输入框留空不会覆盖；要更换请粘贴新的密钥。")
            self._key_status.setStyleSheet(f"color: {GREEN}; font-size: 11.5px;")
            self._clear_key_btn.setEnabled(True)
        else:
            self._key_status.setText("○ 未设置 API 密钥（抓取「全年龄 / 轻度擦边」不需要它）。")
            self._key_status.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")
            self._clear_key_btn.setEnabled(False)
        self._key_input.clear()
        self._key_msg.setText("")

    def _sync_busy_controls(self) -> None:
        if not hasattr(self, "_change_repo_btn"):
            return
        busy = self.service.busy
        self._change_repo_btn.setEnabled(not busy)
        self._open_repo_btn.setEnabled(not busy)
        self._limit_apply_btn.setEnabled(not busy)
        self._reset_history_btn.setEnabled(not busy)
        self._save_key_btn.setEnabled(not busy)
        self._fit_apply_btn.setEnabled(not busy)

    def _on_busy_changed(self, busy: bool) -> None:
        self._sync_busy_controls()
        if busy:
            self._hint_label.setText("正在处理…")
            self._hint_label.setStyleSheet(f"color: {GOLD}; font-size: 11.5px;")
        else:
            self._hint_label.setText("修改会自动保存")
            self._hint_label.setStyleSheet(f"color: {MUTED}; font-size: 11.5px;")

    # ------------------------------------------------------------------ actions
    def _open_repo(self) -> None:
        try:
            self.service.repo.open_folder()
        except Exception as exc:
            self.service.notice.emit("打不开仓库目录：" + friendly_error(exc), "error")

    def _on_launch_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        ok = self.service.set_autostart(bool(checked))
        if not ok:
            self._sync_from_config()
            return
        self._hint_label.setText("开机自启已" + ("开启" if checked else "关闭"))
        self._hint_label.setStyleSheet(f"color: {theme_mod.accent()}; font-size: 11.5px;")

    def _change_repo(self) -> None:
        if self.service.busy:
            self.service.notice.emit("正在忙呢，等这次操作完成再迁移。", "info")
            return
        current = self.service.repo.repo_dir
        chosen = QFileDialog.getExistingDirectory(
            self.window(),
            "选择新的壁纸仓库目录",
            str(current),
            QFileDialog.Option.ShowDirsOnly,
        )
        if not chosen:
            return
        target = Path(chosen).expanduser().resolve()
        if target == current:
            return
        count = self.service.db.count_all()
        if count:
            if not confirm(
                self.window(),
                "迁移壁纸仓库？",
                f"将把鲸坞管理的 {count} 张壁纸从\n{current}\n迁移到\n{target}\n\n"
                "原目录里不属于鲸坞的其它文件不会被移动。迁移期间请不要操作仓库。",
                confirm_text="开始迁移",
            ):
                return
        self.service.change_repo_dir(target)

    def _apply_limit(self) -> None:
        if self.service.busy:
            return
        new_limit = int(self._limit_spin.value())
        old_limit = self.service.config.max_normal
        if new_limit == old_limit:
            self._hint_label.setText("上限没有变化")
            return
        normal = self.service.db.count_normal()
        will_trim = normal - new_limit
        if will_trim > 0:
            removable = len(self.service.db.eviction_candidates(self.service.current_id))
            actual = min(will_trim, removable)
            message = (
                f"把普通库上限定为 {new_limit} 张，将清理最早入库的 {actual} 张普通壁纸。\n"
                "收藏的、以及当前正在显示的壁纸不会被清理。\n\n要继续吗？"
            )
            if not confirm(self.window(), "调低普通库上限？", message, confirm_text="清理并应用"):
                self._limit_spin.setValue(old_limit)
                return
        cfg = self.service.config.copy()
        cfg.max_normal = new_limit
        try:
            self.service.apply_config(cfg, reset_schedule=False)
        except Exception as exc:
            self.service.notice.emit("保存上限失败：" + friendly_error(exc), "error")
            self._limit_spin.setValue(old_limit)
            return
        removed = self.service.trim_to_limit()
        self._sync_from_config()
        if removed:
            self.service.notice.emit(f"普通库上限定为 {new_limit} 张，已清理 {len(removed)} 张旧壁纸。", "success")
        else:
            self.service.notice.emit(f"普通库上限已设为 {new_limit} 张。", "success")

    def _save_key(self) -> None:
        if self._loading:
            return
        key = self._key_input.text().strip()
        if not key:
            self._key_msg.setText(
                "输入框是空的：要更换密钥请先粘贴；要清除已保存的密钥请点右边「清除密钥」。"
            )
            self._key_msg.setStyleSheet(f"color: {GOLD}; font-size: 11px;")
            return
        if self.service.busy:
            self.service.notice.emit("正在忙呢，稍后再试。", "info")
            return
        self._save_key_btn.setEnabled(False)
        self._save_key_btn.setText("验证中…")
        self._key_msg.setText("正在向 Wallhaven 验证这个密钥…")
        self._key_msg.setStyleSheet(f"color: {MUTED}; font-size: 11px;")

        def done(_settings) -> None:
            self._save_key_btn.setEnabled(True)
            self._save_key_btn.setText("保存并验证")
            self._key_input.clear()
            self._key_msg.setText("验证通过，已加密保存。现在可以到「抓取与轮播」里开启「仅限成人」或从账号同步筛选。")
            self._key_msg.setStyleSheet(f"color: {GREEN}; font-size: 11px;")
            self._sync_key_state()
            self._key_msg.setText("验证通过，已加密保存。现在可以到「抓取与轮播」里开启「仅限成人」或从账号同步筛选。")
            self._key_msg.setStyleSheet(f"color: {GREEN}; font-size: 11px;")

        def fail(error: BaseException) -> None:
            self._save_key_btn.setEnabled(True)
            self._save_key_btn.setText("保存并验证")
            self._key_msg.setText("验证失败：" + friendly_error(error))
            self._key_msg.setStyleSheet(f"color: {RED}; font-size: 11px;")
            self.service.notice.emit("API 密钥验证失败：" + friendly_error(error), "error")

        self.service.validate_and_save_api_key(key, done, fail)

    def _clear_key(self) -> None:
        if not self.service.api_key:
            return
        if not confirm(
            self.window(),
            "清除保存的 API 密钥？",
            "清除后本机不再保存密钥，也不会上传到别处。「仅限成人」尺度将不可用，直到你重新填入有效密钥。",
            confirm_text="清除密钥",
            danger=True,
        ):
            return
        if self.service.clear_api_key():
            self._sync_key_state()

    def _reset_history(self) -> None:
        if self.service.busy:
            return
        if not confirm(
            self.window(),
            "重置抓取历史？",
            "会清空“看过”记录。之前被淘汰或删除的壁纸，可能会再次出现在热门榜候选中。\n仓库里的壁纸和收藏不会被删除。",
            confirm_text="重置历史",
        ):
            return
        self.service.reset_seen()
