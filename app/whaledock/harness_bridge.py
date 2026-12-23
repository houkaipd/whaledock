"""Read-only bridge that lets the DSH client background plugin see WhaleDock.

WhaleDock owns the data; this module only publishes small JSON manifests
(state.json, library.json) under <data_dir>/harness-bridge.  Images stay in
the whale repository — the DSH host plugin serves them from same-origin routes
using the allowlisted filenames in these manifests.  No network, no server and
no database access is handed to DSH.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from . import constants as C

log = logging.getLogger(__name__)

BRIDGE_DIR_NAME = "harness-bridge"
SCHEMA_VERSION = 1


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(raw).hexdigest()[:20]


def _file_token(wallpaper_id: str, path: Path) -> str | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return f"{wallpaper_id}-{stat.st_size}-{stat.st_mtime_ns}"


class HarnessBridge:
    """Atomically publish the data the DSH client background plugin needs."""

    def __init__(self, data_dir: Path | str, repo: Any, db: Any) -> None:
        self.data_dir = Path(data_dir)
        self.repo = repo
        self.db = db
        self.directory = self.data_dir / BRIDGE_DIR_NAME
        self.state_path = self.directory / "state.json"
        self.library_path = self.directory / "library.json"
        self._state_fingerprint: str | None = None
        self._library_fingerprint: str | None = None

    # ------------------------------------------------------------------ state
    def _current_info(self, current_id: str | None) -> dict[str, Any] | None:
        if not current_id:
            return None
        wp = self.db.get(current_id)
        if wp is None:
            return None
        path = self.repo.path_for(wp)
        token = _file_token(wp.id, path)
        if token is None:
            return None
        try:
            stat = path.stat()
        except OSError:
            return None
        return {
            "id": wp.id,
            "title": wp.title,
            "filename": wp.filename,
            "width": wp.width,
            "height": wp.height,
            "resolution": wp.resolution,
            "fileSize": int(stat.st_size),
            "mtimeMs": int(stat.st_mtime * 1000),
            "token": token,
            "origin": wp.origin,
            "favorite": bool(wp.favorite),
            "purity": wp.purity,
            "category": wp.category,
            "localName": wp.local_name,
        }

    def _state_payload(self, current_id: str | None, config: Any) -> dict[str, Any]:
        current = self._current_info(current_id)
        settings = {
            "backgroundDim": int(getattr(config, "background_dim", 60)),
            "backgroundBlur": int(getattr(config, "background_blur", 24)),
            "backgroundMode": str(getattr(config, "background_mode", "preset") or "preset"),
        }
        revision = _digest(
            {
                "schema": SCHEMA_VERSION,
                "appVersion": C.APP_VERSION,
                "current": current["token"] if current else None,
                "settings": settings,
            }
        )
        return {
            "schema": SCHEMA_VERSION,
            "source": "whaledock",
            "appVersion": C.APP_VERSION,
            "generatedAt": int(time.time() * 1000),
            "revision": revision,
            "current": current,
            "settings": settings,
        }

    def sync_state(self, current_id: str | None, config: Any) -> None:
        # Publish the library index first: DSH resolves a current image's
        # filename through this manifest. If state.json advertised a new
        # current id before its entry existed, DSH would briefly fetch a 404
        # during rotation (often exactly when the old image is being evicted).
        self.sync_library()
        payload = self._state_payload(current_id, config)
        fingerprint = payload["revision"]
        if (
            fingerprint == self._state_fingerprint
            and self.state_path.is_file()
        ):
            return
        _atomic_write_json(self.state_path, payload)
        self._state_fingerprint = fingerprint

    # ---------------------------------------------------------------- library
    def _library_items(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for wp in self.db.list_wallpapers():
            path = self.repo.path_for(wp)
            token = _file_token(wp.id, path)
            if token is None:
                continue
            thumb = self.repo.thumbnail_path(wp.id)
            items.append(
                {
                    "id": wp.id,
                    "title": wp.title,
                    "filename": wp.filename,
                    "thumbFile": thumb.name if thumb.is_file() else "",
                    "width": wp.width,
                    "height": wp.height,
                    "resolution": wp.resolution,
                    "token": token,
                    "origin": wp.origin,
                    "favorite": bool(wp.favorite),
                    "purity": wp.purity,
                    "category": wp.category,
                }
            )
        return items

    def sync_library(self) -> None:
        items = self._library_items()
        # Keep fingerprints stable across launches; do not include timestamps.
        fingerprint = _digest(
            [
                (
                    item["id"],
                    item["filename"],
                    item["title"],
                    item["thumbFile"],
                    item["token"],
                    item["favorite"],
                )
                for item in items
            ]
        )
        if (
            fingerprint == self._library_fingerprint
            and self.library_path.is_file()
        ):
            return
        payload = {
            "schema": SCHEMA_VERSION,
            "source": "whaledock",
            "appVersion": C.APP_VERSION,
            "generatedAt": int(time.time() * 1000),
            "revision": fingerprint,
            "repoDir": str(self.repo.repo_dir),
            "thumbsDir": str(self.repo.thumbs_dir),
            "count": len(items),
            "items": items,
        }
        _atomic_write_json(self.library_path, payload)
        self._library_fingerprint = fingerprint
