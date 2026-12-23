"""Async loader + small on-disk cache for Wallhaven thumbnails."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import requests
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QPixmap

from .. import constants as C
from ..service import AppService

log = logging.getLogger(__name__)


class ThumbnailLoader(QObject):
    loaded = Signal(str, object)  # wallpaper id, QPixmap
    failed = Signal(str)

    def __init__(self, service: AppService, parent: QObject | None = None):
        super().__init__(parent)
        self.service = service
        self.cache_dir = service.data_dir / "remote_thumbs"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._memory: dict[str, QPixmap] = {}
        self._pending: set[str] = set()
        self._failed: set[str] = set()

    def get(self, wallpaper_id: str) -> QPixmap | None:
        pm = self._memory.get(wallpaper_id)
        if pm is not None and not pm.isNull():
            return pm
        path = self._cache_path(wallpaper_id)
        if path.is_file():
            loaded = QPixmap(str(path))
            if not loaded.isNull():
                self._memory[wallpaper_id] = loaded
                return loaded
        return None

    def _cache_path(self, wallpaper_id: str) -> Path:
        return self.cache_dir / f"{wallpaper_id}.jpg"

    def load(self, wallpaper_id: str, url: str) -> None:
        if not wallpaper_id or not url:
            return
        existing = self.get(wallpaper_id)
        if existing is not None:
            QTimer.singleShot(0, lambda: self.loaded.emit(wallpaper_id, existing))
            return
        if wallpaper_id in self._pending:
            return
        self._pending.add(wallpaper_id)
        self._failed.discard(wallpaper_id)
        self._memory.pop(wallpaper_id, None)
        dest = self._cache_path(wallpaper_id)

        def job() -> bytes:
            response = requests.get(
                url,
                headers={
                    "User-Agent": C.USER_AGENT,
                    "Accept": "image/*,*/*;q=0.8",
                    "Referer": C.SITE_BASE + "/",
                },
                timeout=(12, 30),
            )
            response.raise_for_status()
            content_type = (response.headers.get("Content-Type") or "").lower()
            if content_type and not content_type.startswith("image/"):
                raise ValueError("not an image")
            data = response.content
            if not data or len(data) > 12 * 1024 * 1024:
                raise ValueError("image too large or empty")
            tmp = dest.with_suffix(".jpg.part")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
            return data

        def done(_data: bytes) -> None:
            self._pending.discard(wallpaper_id)
            pm = QPixmap(str(dest))
            if pm.isNull():
                self._failed.add(wallpaper_id)
                self.failed.emit(wallpaper_id)
                return
            self._memory[wallpaper_id] = pm
            self.loaded.emit(wallpaper_id, pm)

        def fail(error: BaseException) -> None:
            self._pending.discard(wallpaper_id)
            self._failed.add(wallpaper_id)
            log.debug("thumbnail failed for %s: %s", wallpaper_id, error)
            self.failed.emit(wallpaper_id)
            try:
                dest.with_suffix(".jpg.part").unlink(missing_ok=True)
            except OSError:
                pass

        self.service.runner.submit(f"thumb:{wallpaper_id}", job, done, fail)

    @staticmethod
    def thumb_url(item: dict[str, Any]) -> str:
        thumbs = item.get("thumbs") or {}
        if isinstance(thumbs, dict):
            return str(thumbs.get("large") or thumbs.get("original") or thumbs.get("small") or "")
        return ""

