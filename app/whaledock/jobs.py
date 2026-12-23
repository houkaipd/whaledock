"""Background job functions.

These functions do all slow/network work and never touch SQLite or Qt widgets;
the service applies results on the main thread.
"""

from __future__ import annotations

import logging
import hashlib
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .api import (
    ApiResponseError,
    NetworkError,
    RateLimitError,
    UnauthorizedError,
    WallhavenClient,
    WallhavenError,
)
from .config import Config
from .repository import ImageInfo, RepositoryError, inspect_and_normalize_image
from .sourcing import (
    CandidateChoice,
    CandidateFinder,
    DiscoveryResult,
    effective_filter,
    matches_basic_filter,
    search_discovery,
)

log = logging.getLogger(__name__)


@dataclass
class PreparedFetch:
    item: dict[str, Any]
    image: ImageInfo
    detail: dict[str, Any] | None
    fallback_used: bool
    group_label: str
    q: str

    def __getitem__(self, key: str) -> Any:  # convenience for signal/result dicts
        return getattr(self, key)


@dataclass
class DownloadPrepared:
    item: dict[str, Any]
    image: ImageInfo
    detail: dict[str, Any] | None


@dataclass
class LocalPrepared:
    source: str
    wallpaper_id: str
    local_name: str
    image: ImageInfo


def _download_item(
    client: WallhavenClient,
    item: dict[str, Any],
    tmp_dir: Path,
) -> ImageInfo:
    wallpaper_id = str(item.get("id") or "").strip()
    path = str(item.get("path") or "").strip()
    if not wallpaper_id or not path:
        raise RepositoryError("壁纸缺少下载地址。")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{wallpaper_id}.part"
    try:
        client.download_to(path, tmp_path)
        return inspect_and_normalize_image(tmp_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def fetch_new_wallpaper(
    client: WallhavenClient,
    config: Config,
    tag_map: dict[str, int],
    seen_ids: set[str],
    tmp_dir: Path,
    *,
    max_attempts: int = 3,
) -> PreparedFetch | None:
    """Pick an unseen candidate, download+validate it, and fetch its detail."""
    eff = effective_filter(config)
    local_seen = set(seen_ids)
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        choice: CandidateChoice | None = CandidateFinder(client, config, tag_map, local_seen).find()
        if choice is None:
            return None
        item = choice.item
        wallpaper_id = str(item.get("id") or "")
        try:
            image = _download_item(client, item, tmp_dir)
            actual_item = dict(item, dimension_x=image.width, dimension_y=image.height)
            if not matches_basic_filter(actual_item, eff):
                # API metadata and actual pixels disagreed; skip this one.
                local_seen.add(wallpaper_id)
                try:
                    image.path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
        except (ApiResponseError, RepositoryError) as exc:
            last_error = exc
            local_seen.add(wallpaper_id)
            if attempt + 1 < max_attempts:
                continue
            raise
        detail = choice.detail
        if detail is None:
            try:
                detail = client.wallpaper(wallpaper_id)
            except WallhavenError as exc:
                # The wallpaper itself is fine; tags can be loaded on demand.
                log.warning("detail fetch failed for %s: %s", wallpaper_id, exc)
                detail = None
        return PreparedFetch(
            item=item,
            image=image,
            detail=detail,
            fallback_used=choice.fallback_used,
            group_label=choice.group_label,
            q=choice.q,
        )
    if last_error:
        raise last_error
    return None


def download_specific(
    client: WallhavenClient,
    item: dict[str, Any],
    tmp_dir: Path,
    detail: dict[str, Any] | None = None,
) -> DownloadPrepared:
    """Download one specific search result (Discover page action)."""
    image = _download_item(client, item, tmp_dir)
    try:
        if detail is None:
            try:
                detail = client.wallpaper(str(item.get("id") or ""))
            except WallhavenError as exc:
                log.warning("detail fetch failed during direct download: %s", exc)
                detail = None
        return DownloadPrepared(item=item, image=image, detail=detail)
    except Exception:
        try:
            image.path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def search_page(
    client: WallhavenClient,
    config: Config,
    tag_map: dict[str, int],
    page: int,
) -> DiscoveryResult:
    return search_discovery(client, config, tag_map, page=page)


def fetch_detail(client: WallhavenClient, wallpaper_id: str) -> dict[str, Any]:
    return client.wallpaper(wallpaper_id)


def sync_account_settings(client: WallhavenClient) -> dict[str, Any]:
    return client.account_settings()


LOCAL_IMAGE_SUFFIXES = {
    ".jpg",
    ".jpeg",
    ".jfif",
    ".png",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
    ".avif",
}


def prepare_local_image(source: Path, tmp_dir: Path) -> LocalPrepared:
    """Hash, copy and validate a user-provided image without ever touching it.

    Runs on the worker thread; only reads the user's file, writes a temp copy
    in the repository and lets Pillow validate/normalize that copy.
    """
    source = Path(source)
    if not source.is_file():
        raise RepositoryError(f"找不到文件：{source.name}")
    digest = hashlib.sha256()
    try:
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise RepositoryError(f"读不了「{source.name}」：{exc}") from exc
    sha = digest.hexdigest()
    tmp_dir = Path(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    temp = tmp_dir / f"local-{sha[:16]}-src{source.suffix.lower() or '.img'}"
    try:
        shutil.copy2(source, temp)
    except OSError as exc:
        raise RepositoryError(f"复制「{source.name}」失败：{exc}") from exc
    try:
        image = inspect_and_normalize_image(temp)
    except Exception as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RepositoryError(
            f"「{source.name}」不是可识别的图片（支持 JPG / PNG / WebP / BMP / GIF / TIFF 等）。"
        ) from exc
    name = " ".join(source.stem.replace("_", " ").split()) or f"本地图片 {sha[:6]}"
    if len(name) > 80:
        name = name[:79].rstrip() + "…"
    return LocalPrepared(
        source=str(source),
        wallpaper_id=f"local-{sha[:12]}",
        local_name=name,
        image=image,
    )
