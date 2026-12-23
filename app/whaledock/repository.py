"""Local wallpaper repository: safe files, thumbnails, eviction and repo moves."""

from __future__ import annotations

import logging
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from .database import Database, Wallpaper

log = logging.getLogger(__name__)


class RepositoryError(RuntimeError):
    pass


@dataclass
class ImageInfo:
    path: Path
    width: int
    height: int
    extension: str = "jpg"
    file_type: str = "image/jpeg"
    bytes: int = 0


def inspect_and_normalize_image(path: Path) -> ImageInfo:
    """Validate an image fully and normalize unusual formats to PNG.

    Windows' desktop API handles JPEG/PNG reliably; Wallhaven mostly serves
    those two. Anything else is converted so setting the wallpaper can't fail.
    """
    path = Path(path)
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
            fmt = (im.format or "").upper()
            width, height = im.size
            if fmt in {"JPEG", "JPG", "MPO"}:
                return ImageInfo(path, width, height, "jpg", "image/jpeg", path.stat().st_size)
            if fmt == "PNG":
                return ImageInfo(path, width, height, "png", "image/png", path.stat().st_size)
            converted = path.with_name(path.stem + ".png")
            if converted == path:
                converted = path.with_name(path.stem + "_conv.png")
            if im.mode in {"RGBA", "LA"} or "transparency" in im.info:
                rgba = im.convert("RGBA")
                rgba.save(converted, "PNG", optimize=True)
            else:
                im.convert("RGB").save(converted, "PNG", optimize=True)
            try:
                if converted != path:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
            return ImageInfo(
                converted, width, height, "png", "image/png", converted.stat().st_size
            )
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise RepositoryError("下载到的文件不是有效图片。") from exc


def _make_thumbnail(source: Path, destination: Path, max_size: tuple[int, int] = (720, 480)) -> bool:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with Image.open(source) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in {"RGBA", "LA"} or "transparency" in im.info:
                rgba = im.convert("RGBA")
                background = Image.new("RGB", rgba.size, (12, 18, 22))
                background.paste(rgba, mask=rgba.getchannel("A"))
                im = background
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.thumbnail(max_size, Image.Resampling.LANCZOS)
            im.save(tmp, "JPEG", quality=86, optimize=True, progressive=True)
        os.replace(tmp, destination)
        return True
    except Exception as exc:  # thumbnail failure must never break a download
        log.warning("thumbnail failed for %s: %s", source, exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


class Repository:
    def __init__(self, db: Database, repo_dir: Path | str, thumbs_dir: Path | str):
        self.db = db
        self.repo_dir = Path(repo_dir).expanduser().resolve()
        self.thumbs_dir = Path(thumbs_dir).expanduser().resolve()
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        (self.repo_dir / ".whale_tmp").mkdir(parents=True, exist_ok=True)

    @property
    def tmp_dir(self) -> Path:
        path = self.repo_dir / ".whale_tmp"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def path_for(self, wallpaper_or_filename: Wallpaper | str) -> Path:
        filename = wallpaper_or_filename.filename if isinstance(wallpaper_or_filename, Wallpaper) else wallpaper_or_filename
        return self.repo_dir / Path(filename).name

    def thumbnail_path(self, wallpaper_id: str) -> Path:
        return self.thumbs_dir / f"{wallpaper_id}.jpg"

    def ensure_thumbnail(self, wp: Wallpaper) -> Path | None:
        thumb = self.thumbnail_path(wp.id)
        if thumb.is_file():
            return thumb
        source = self.path_for(wp)
        if not source.is_file():
            return None
        if _make_thumbnail(source, thumb):
            return thumb
        return None

    def clean_temp_files(self) -> None:
        try:
            for child in self.tmp_dir.iterdir():
                if child.is_file():
                    child.unlink(missing_ok=True)
        except OSError:
            pass

    def _unique_final_path(
        self, wallpaper_id: str, extension: str, *, prefix: str = "wallhaven"
    ) -> Path:
        base = f"{prefix}-{wallpaper_id}"
        candidate = self.repo_dir / f"{base}.{extension}"
        if not candidate.exists():
            return candidate
        for number in range(1, 1000):
            candidate = self.repo_dir / f"{base}-{number}.{extension}"
            if not candidate.exists():
                return candidate
        raise RepositoryError("仓库里同名文件太多了，换个目录或清理一下。")

    def add_downloaded(
        self,
        item: dict[str, Any],
        image: ImageInfo,
        detail: dict[str, Any] | None,
        *,
        favorite: bool = False,
        now: float | None = None,
    ) -> Wallpaper:
        """Move a verified temp image into the repository and insert its row."""
        now = time.time() if now is None else now
        wallpaper_id = str(item.get("id") or "").strip()
        if not wallpaper_id:
            raise RepositoryError("壁纸缺少 ID。")
        existing = self.db.get(wallpaper_id)
        if existing is not None:
            try:
                image.path.unlink(missing_ok=True)
            except OSError:
                pass
            if favorite:
                self.db.set_favorite(wallpaper_id, True)
                existing = self.db.get(wallpaper_id) or existing
            return existing

        final_path = self._unique_final_path(wallpaper_id, image.extension)
        self.ensure_dirs()
        try:
            os.replace(image.path, final_path)
        except OSError as exc:
            raise RepositoryError(f"壁纸入库失败：{exc}") from exc

        tags: list[dict[str, Any]] = []
        tags_loaded = False
        uploader = ""
        views = int(item.get("views") or 0)
        favorites_count = int(item.get("favorites") or 0)
        if detail:
            tags_value = detail.get("tags")
            if isinstance(tags_value, list):
                tags = [t for t in tags_value if isinstance(t, dict)]
                tags_loaded = True
            uploader_obj = detail.get("uploader")
            if isinstance(uploader_obj, dict):
                uploader = str(uploader_obj.get("username") or "")
            views = int(detail.get("views") or views)
            favorites_count = int(detail.get("favorites") or favorites_count)

        wp = Wallpaper(
            id=wallpaper_id,
            filename=final_path.name,
            category=str(item.get("category") or "general"),
            purity=str(item.get("purity") or "sfw"),
            resolution=f"{image.width}x{image.height}",
            width=image.width,
            height=image.height,
            file_size=final_path.stat().st_size,
            file_type=image.file_type,
            source_url=str(item.get("url") or f"https://wallhaven.cc/w/{wallpaper_id}"),
            short_url=str(item.get("short_url") or ""),
            tags=tags,
            colors=[str(c) for c in (item.get("colors") or []) if isinstance(c, str)],
            uploader=uploader,
            views=views,
            favorites_count=favorites_count,
            created_at=str(item.get("created_at") or ""),
            added_at=now,
            favorite=favorite,
            tags_loaded=tags_loaded,
        )
        try:
            self.db.add_wallpaper(wp)
        except Exception:
            # Roll back the file if the DB rejects the row.
            try:
                final_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        self.db.add_seen([wallpaper_id], now=now)
        if tags:
            self.db.upsert_tags(tags)
        _make_thumbnail(final_path, self.thumbnail_path(wallpaper_id))
        return wp

    def add_local(self, prepared: Any) -> tuple[Wallpaper, bool]:
        """Move a prepared local image into the repository and index it.

        Returns (wallpaper, created). Local items have no Wallhaven tags and
        are protected from auto-eviction and the normal-library cap. The
        user's original file is never moved, modified or deleted.
        """
        wallpaper_id = str(prepared.wallpaper_id)
        existing = self.db.get(wallpaper_id)
        if existing is not None:
            try:
                prepared.image.path.unlink(missing_ok=True)
            except OSError:
                pass
            return existing, False
        image: ImageInfo = prepared.image
        final_path = self._unique_final_path(
            wallpaper_id, image.extension, prefix="local"
        )
        self.ensure_dirs()
        try:
            os.replace(image.path, final_path)
        except OSError as exc:
            raise RepositoryError(f"本地图片入库失败：{exc}") from exc
        now = time.time()
        wp = Wallpaper(
            id=wallpaper_id,
            filename=final_path.name,
            category="general",
            purity="local",
            resolution=f"{image.width}x{image.height}",
            width=image.width,
            height=image.height,
            file_size=final_path.stat().st_size,
            file_type=image.file_type,
            source_url="",
            short_url="",
            tags=[],
            colors=[],
            uploader="",
            views=0,
            favorites_count=0,
            created_at="",
            added_at=now,
            favorite=False,
            tags_loaded=True,
            origin="local",
            local_name=str(prepared.local_name or "本地图片"),
        )
        try:
            self.db.add_wallpaper(wp)
        except Exception:
            try:
                final_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        _make_thumbnail(final_path, self.thumbnail_path(wallpaper_id))
        return wp, True

    def attach_detail(self, wallpaper_id: str, detail: dict[str, Any]) -> Wallpaper | None:
        """Persist tags/uploader learned from `/w/<id>`."""
        wp = self.db.get(wallpaper_id)
        if wp is None:
            return None
        tags = detail.get("tags")
        if isinstance(tags, list):
            clean = [t for t in tags if isinstance(t, dict)]
            self.db.update_tags(wallpaper_id, clean)
            self.db.upsert_tags(clean)
            wp.tags = clean
            wp.tags_loaded = True
        return wp

    def toggle_favorite(self, wallpaper_id: str) -> bool:
        return self.db.toggle_favorite(wallpaper_id)

    def set_favorite(self, wallpaper_id: str, favorite: bool) -> None:
        self.db.set_favorite(wallpaper_id, favorite)

    def mark_shown(self, wallpaper_id: str, when: float | None = None) -> None:
        self.db.mark_shown(wallpaper_id, when)

    def evictable(self, current_id: str | None) -> list[Wallpaper]:
        return self.db.eviction_candidates(current_id)

    def delete(self, wallpaper_id: str) -> bool:
        """Delete one managed wallpaper from disk and index; seen history stays."""
        wp = self.db.get(wallpaper_id)
        if wp is None:
            return False
        path = self.path_for(wp)
        if path.exists():
            try:
                path.unlink()
            except OSError as exc:
                raise RepositoryError(f"删除壁纸文件失败：{exc}") from exc
        self.db.delete_wallpaper(wallpaper_id)
        try:
            self.thumbnail_path(wallpaper_id).unlink(missing_ok=True)
        except OSError:
            pass
        # Keep seen so a deleted Wallhaven wallpaper isn't instantly re-fetched.
        if wp.origin != "local":
            self.db.add_seen([wallpaper_id])
        return True

    def enforce_limit(self, max_normal: int, current_id: str | None) -> list[Wallpaper]:
        """Trim non-favorite, non-current wallpapers until the normal count fits.

        Favorites never count against the normal limit and are never touched.
        """
        removed: list[Wallpaper] = []
        excess = self.db.count_normal() - int(max_normal)
        if excess <= 0:
            return removed
        for candidate in self.db.eviction_candidates(current_id):
            if excess <= 0:
                break
            path = self.path_for(candidate)
            if path.exists():
                try:
                    path.unlink()
                except OSError as exc:
                    log.warning("could not evict %s: %s", path, exc)
                    continue
            self.db.delete_wallpaper(candidate.id)
            try:
                self.thumbnail_path(candidate.id).unlink(missing_ok=True)
            except OSError:
                pass
            removed.append(candidate)
            excess -= 1
        return removed

    def move_repository(self, new_dir: Path | str) -> dict[str, Any]:
        """Move all managed files to a new directory, with rollback on error."""
        target = Path(new_dir).expanduser().resolve()
        old = self.repo_dir
        if target == old:
            return {"moved": 0, "repo_dir": str(old)}
        if target.exists() and not target.is_dir():
            raise RepositoryError("选中的位置不是文件夹。")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RepositoryError(f"没法创建目标目录：{exc}") from exc

        rows = self.db.list_wallpapers()
        existing_rows = [wp for wp in rows if self.path_for(wp).exists()]
        for wp in existing_rows:
            dest = target / wp.filename
            if dest.exists():
                raise RepositoryError(f"目标目录已有同名文件：{wp.filename}")

        moved: list[tuple[Path, Path]] = []
        try:
            for wp in existing_rows:
                src = self.path_for(wp)
                dest = target / wp.filename
                shutil.move(str(src), str(dest))
                moved.append((src, dest))
            probe = target / ".whale_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            (target / ".whale_tmp").mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            # Roll back everything already moved.
            for src, dest in reversed(moved):
                try:
                    if dest.exists() and not src.exists():
                        src.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(dest), str(src))
                except Exception:
                    log.exception("rollback failed for %s", dest)
            raise RepositoryError(f"迁移仓库失败，已尽量退回原处：{exc}") from exc

        self.repo_dir = target
        return {"moved": len(moved), "repo_dir": str(target)}

    def open_folder(self) -> None:
        self.ensure_dirs()
        os.startfile(str(self.repo_dir))  # type: ignore[attr-defined]


def format_bytes(size: int | float) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size) < 1024.0 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in {"B", "KB"} else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"
