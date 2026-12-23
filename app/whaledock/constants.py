"""Shared constants, labels and defaults for WhaleDock."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "WhaleDock"
APP_TITLE = "鲸坞 · Wallhaven 壁纸管家"
APP_VERSION = "1.7.5"

API_BASE = "https://wallhaven.cc/api/v1"
SITE_BASE = "https://wallhaven.cc"
USER_AGENT = "WhaleDock/1.7.5"

CATEGORIES = ("general", "anime", "people")
CATEGORY_LABELS = {
    "general": "综合",
    "anime": "动漫插画",
    "people": "人物",
}
CATEGORY_SHORT = {"general": "综合", "anime": "动漫", "people": "人物"}
CATEGORY_TOOLTIPS = {
    "general": "网站原文 General：不含动漫与真人写实人物的插画、设计、风景、动物等",
    "anime": "网站原文 Anime：动漫、漫画或动漫风格插画（不是动画视频）",
    "people": "网站原文 People：真人照片、写实人物与 Cosplay",
}

PURITIES = ("sfw", "sketchy", "nsfw")
PURITY_LABELS = {"sfw": "全年龄", "sketchy": "轻度擦边", "nsfw": "仅限成人", "local": "本地"}
PURITY_LONG_LABELS = {
    "sfw": "全年龄",
    "sketchy": "轻度擦边",
    "nsfw": "仅限成人",
    "local": "本地图片",
}
PURITY_TOOLTIPS = {
    "sfw": "网站原文 SFW（Safe For Work）：全年龄、适合工作场所，无裸露或明显性暗示内容",
    "sketchy": "网站原文 Sketchy：内衣、泳装、情趣服饰或轻度挑逗，但无露骨内容",
    "nsfw": "网站原文 NSFW（Not Safe For Work）：露骨内容，需 API 密钥且 Wallhaven 账号允许",
}

RESOLUTION_OPTIONS = (
    ("1920x1080", "1920×1080 · 1080p"),
    ("2560x1440", "2560×1440 · 2K"),
    ("3840x2160", "3840×2160 · 4K"),
)

RATIO_OPTIONS = (
    ("", "不限比例"),
    ("16x9", "16:9 · 横向"),
    ("16x10", "16:10 · 横向"),
    ("21x9", "21:9 · 超宽"),
    ("4x3", "4:3 · 横向"),
    ("9x16", "9:16 · 竖屏"),
    ("10x16", "10:16 · 竖屏"),
    ("1x1", "1:1 · 方形"),
)

SORT_OPTIONS = (
    ("hot", "热度"),
    ("date_added", "最新"),
    ("favorites", "最多收藏"),
    ("views", "最多浏览"),
    ("toplist", "榜单"),
    ("random", "随机"),
    ("relevance", "相关度"),
)

TOP_RANGE_OPTIONS = (
    ("1d", "1 天"),
    ("3d", "3 天"),
    ("1w", "1 周"),
    ("1M", "1 个月"),
    ("3M", "3 个月"),
    ("6M", "6 个月"),
    ("1y", "1 年"),
)

ORDER_OPTIONS = (("desc", "降序"), ("asc", "升序"))

# Hex values documented by Wallhaven's API, plus readable labels.
COLOR_OPTIONS = (
    ("", "不限颜色"),
    ("660000", "暗红"),
    ("990000", "深红"),
    ("cc0000", "正红"),
    ("cc3333", "珊瑚红"),
    ("ea4c88", "玫红"),
    ("993399", "紫红"),
    ("663399", "蓝紫"),
    ("333399", "靛蓝"),
    ("0066cc", "宝蓝"),
    ("0099cc", "天蓝"),
    ("66cccc", "青色"),
    ("77cc33", "黄绿"),
    ("669900", "橄榄绿"),
    ("336600", "深绿"),
    ("666600", "暗橄榄"),
    ("999900", "黄绿黄"),
    ("cccc33", "柠檬黄"),
    ("ffff00", "亮黄"),
    ("ffcc33", "金黄"),
    ("ff9900", "橙色"),
    ("ff6600", "橙红"),
    ("cc6633", "棕橙"),
    ("996633", "棕色"),
    ("663300", "深棕"),
    ("000000", "黑色"),
    ("999999", "灰色"),
    ("cccccc", "浅灰"),
    ("ffffff", "白色"),
    ("424153", "蓝灰"),
)

TAG_MATCH_OPTIONS = (
    ("any", "满足任一标签", "命中任意一个标签就行，池子更大"),
    ("all", "满足全部标签", "必须同时拥有全部标签，结果更精准"),
)

ROTATION_MODES = (
    ("fresh", "追新", "每轮优先抓一张没看过的新图换上"),
    ("random", "仓库随机", "从全部本地壁纸里随机挑一张"),
    ("sequential", "仓库顺序", "按入库顺序，一张一张轮过去"),
    ("category", "按分类", "按 综合 → 动漫插画 → 人物 轮换"),
    ("favorites_random", "收藏夹随机", "只从收藏夹里随机挑"),
    ("favorites_sequential", "收藏夹顺序", "收藏按入库顺序轮流"),
)

ROTATION_MODE_LABELS = {key: label for key, label, _ in ROTATION_MODES}
ROTATION_MODE_DESCRIPTIONS = {key: desc for key, _, desc in ROTATION_MODES}
FAVORITE_MODES = ("favorites_random", "favorites_sequential")

WALLPAPER_FIT_OPTIONS = (
    (
        "auto",
        "自动（按横竖与大小）",
        "竖图且能完整放进屏幕 → 居中；横图很小（宽高都不到屏幕约 3/4）→ 平铺；其余 → 适应完整显示。不拉伸，也不会为了铺满而裁边。",
    ),
    ("fit", "适应（完整显示）", "等比缩放到能看见整张壁纸，比例不合时四周留边。"),
    ("center", "居中（原尺寸）", "不缩放、原尺寸居中；比屏幕大时会只看到中间部分。"),
    ("tile", "平铺（重复铺）", "按原尺寸重复铺满桌面；小图适用，大图会从左上角开始截取。"),
)
WALLPAPER_FIT_LABELS = {key: label for key, label, _ in WALLPAPER_FIT_OPTIONS}
WALLPAPER_FIT_DESCRIPTIONS = {key: desc for key, _, desc in WALLPAPER_FIT_OPTIONS}

BACKGROUND_DIM_RANGE = (30, 85)
BACKGROUND_BLUR_RANGE = (0, 40)
THEME_ACCENT_KEYS = ("teal", "blue", "violet", "rose", "amber", "graphite")
GLASS_MODE_KEYS = ("neutral", "theme", "background")
INTERVAL_OPTIONS = (1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 360, 720, 1440)

DEFAULT_INCLUDE_TAGS = ()

BACKGROUND_PRESETS = (
    ("midnight", "深海夜", "青蓝微光"),
    ("aurora", "极光", "青绿 × 紫"),
    ("ember", "暖暮", "琥珀 × 酒红"),
    ("forest", "苔原", "苔绿 × 雾蓝"),
    ("rose", "暮玫", "玫瑰 × 暗紫"),
    ("mono", "墨黑", "低调炭灰"),
)
BACKGROUND_PRESET_IDS = tuple(key for key, _, _ in BACKGROUND_PRESETS)
BACKGROUND_MODES = (
    ("preset", "预设背景"),
    ("wallpaper", "壁纸库图片"),
    ("current", "跟随当前轮播"),
)

# Default filter mirrors the user's normal wallhaven.cc filter bar:
# General + Anime, SFW + Sketchy, Hot descending, min 2560×1440, 16:9.
DEFAULT_CONFIG = {
    "version": 1,
    "categories": ["general", "anime"],
    "purity": ["sfw", "sketchy"],
    "min_resolution": "2560x1440",
    "ratio": "16x9",
    "color": "",
    "sorting": "hot",
    "order": "desc",
    "top_range": "1M",
    "prefer_4k": True,
    "include_tags": list(DEFAULT_INCLUDE_TAGS),
    "exclude_tags": [],
    "tag_match": "any",
    "tag_filter_override": True,
    "tag_min_resolution": "1920x1080",
    "tag_ratio": "",
    "tag_prefer_4k": True,
    "tag_prefer_landscape": True,
    "fallback_latest": True,
    "fetch_interval_min": 10,
    "rotate_interval_min": 10,
    "auto_fetch": True,
    "auto_rotate": True,
    "rotation_mode": "fresh",
    "repo_dir": "",
    "max_normal": 50,
    "launch_at_login": False,
    "background_mode": "preset",
    "background_preset": "midnight",
    "background_wallpaper_id": "",
    "background_dim": 60,
    "background_blur": 24,
    "wallpaper_fit": "auto",
    "theme_accent": "teal",
    "glass_mode": "neutral",
    "interval_locked": False,
}


def default_repo_dir() -> Path:
    """Default managed folder; deliberately a dedicated subfolder."""
    return Path.home() / "Pictures" / "Wallhaven"


def data_dir() -> Path:
    """Runtime data (DB, config, thumbnails) location.

    WHALEDOCK_DATA_DIR lets tests and development use an isolated location.
    """
    override = os.environ.get("WHALEDOCK_DATA_DIR")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "WhaleDock"
    return Path.home() / ".whaledock"
