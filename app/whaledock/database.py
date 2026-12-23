"""SQLite library, seen-history and small key/value state store."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


def _as_bool(value: Any) -> bool:
    return bool(value)


@dataclass
class Wallpaper:
    """One locally downloaded wallpaper. Paths are derived from filename + repo dir."""

    id: str
    filename: str
    category: str
    purity: str
    resolution: str
    width: int
    height: int
    file_size: int = 0
    file_type: str = "image/jpeg"
    source_url: str = ""
    short_url: str = ""
    tags: list[dict[str, Any]] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    uploader: str = ""
    views: int = 0
    favorites_count: int = 0
    created_at: str = ""
    added_at: float = 0.0
    last_shown_at: float | None = None
    shown_count: int = 0
    favorite: bool = False
    tags_loaded: bool = False
    origin: str = "wallhaven"  # "wallhaven" or "local"
    local_name: str = ""

    @property
    def tag_names(self) -> list[str]:
        return [str(t.get("name", "")) for t in self.tags if isinstance(t, dict) and t.get("name")]

    @property
    def title(self) -> str:
        if self.origin == "local":
            return self.local_name or "本地图片"
        names = self.tag_names
        if names:
            return " · ".join(names[:2])
        if self.uploader:
            return f"Wallhaven #{self.id}"
        return f"Wallhaven #{self.id}"

    @property
    def is_4k(self) -> bool:
        return self.width >= 3840 and self.height >= 2160

    def to_dict(self) -> dict[str, Any]:
        data = dict(self.__dict__)
        data["tag_names"] = self.tag_names
        data["is_4k"] = self.is_4k
        return data


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.init_schema()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS wallpapers (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                category TEXT NOT NULL,
                purity TEXT NOT NULL,
                resolution TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                file_type TEXT NOT NULL DEFAULT 'image/jpeg',
                source_url TEXT NOT NULL DEFAULT '',
                short_url TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                colors_json TEXT NOT NULL DEFAULT '[]',
                uploader TEXT NOT NULL DEFAULT '',
                views INTEGER NOT NULL DEFAULT 0,
                favorites_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT '',
                added_at REAL NOT NULL,
                last_shown_at REAL,
                shown_count INTEGER NOT NULL DEFAULT 0,
                favorite INTEGER NOT NULL DEFAULT 0,
                tags_loaded INTEGER NOT NULL DEFAULT 0,
                origin TEXT NOT NULL DEFAULT 'wallhaven',
                local_name TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_wallpapers_added ON wallpapers(added_at);
            CREATE INDEX IF NOT EXISTS idx_wallpapers_fav ON wallpapers(favorite);
            CREATE INDEX IF NOT EXISTS idx_wallpapers_cat ON wallpapers(category);
            CREATE TABLE IF NOT EXISTS seen (
                id TEXT PRIMARY KEY,
                seen_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tag_cache (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE
            );
            """
        )
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(wallpapers)")}
        if "origin" not in columns:
            self.conn.execute(
                "ALTER TABLE wallpapers ADD COLUMN origin TEXT NOT NULL DEFAULT 'wallhaven'"
            )
        if "local_name" not in columns:
            self.conn.execute(
                "ALTER TABLE wallpapers ADD COLUMN local_name TEXT NOT NULL DEFAULT ''"
            )
        self.conn.commit()
        # Exact tag IDs the app knows out of the box. Wallhaven's `id:` query
        # is the only reliable way to search a whole multi-word tag exactly.
        self.conn.executemany(
            "INSERT OR IGNORE INTO tag_cache (id, name) VALUES (?, ?)",
            [(53281, "black pantyhose"), (1070, "pantyhose")],
        )
        self.conn.commit()

    # ------------------------------------------------------------------ rows
    @staticmethod
    def _row_to_wallpaper(row: sqlite3.Row) -> Wallpaper:
        try:
            tags = json.loads(row["tags_json"] or "[]")
            if not isinstance(tags, list):
                tags = []
        except (json.JSONDecodeError, TypeError):
            tags = []
        try:
            colors = json.loads(row["colors_json"] or "[]")
            if not isinstance(colors, list):
                colors = []
        except (json.JSONDecodeError, TypeError):
            colors = []
        return Wallpaper(
            id=row["id"],
            filename=row["filename"],
            category=row["category"],
            purity=row["purity"],
            resolution=row["resolution"],
            width=int(row["width"]),
            height=int(row["height"]),
            file_size=int(row["file_size"] or 0),
            file_type=row["file_type"] or "image/jpeg",
            source_url=row["source_url"] or "",
            short_url=row["short_url"] or "",
            tags=tags,
            colors=colors,
            uploader=row["uploader"] or "",
            views=int(row["views"] or 0),
            favorites_count=int(row["favorites_count"] or 0),
            created_at=row["created_at"] or "",
            added_at=float(row["added_at"] or 0),
            last_shown_at=float(row["last_shown_at"]) if row["last_shown_at"] is not None else None,
            shown_count=int(row["shown_count"] or 0),
            favorite=_as_bool(row["favorite"]),
            tags_loaded=_as_bool(row["tags_loaded"]),
            origin=str(row["origin"] or "wallhaven"),
            local_name=str(row["local_name"] or ""),
        )

    def add_wallpaper(self, wp: Wallpaper) -> None:
        self.conn.execute(
            """
            INSERT INTO wallpapers (
                id, filename, category, purity, resolution, width, height,
                file_size, file_type, source_url, short_url, tags_json, colors_json,
                uploader, views, favorites_count, created_at, added_at,
                last_shown_at, shown_count, favorite, tags_loaded, origin, local_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                wp.id,
                wp.filename,
                wp.category,
                wp.purity,
                wp.resolution,
                wp.width,
                wp.height,
                wp.file_size,
                wp.file_type,
                wp.source_url,
                wp.short_url,
                json.dumps(wp.tags, ensure_ascii=False),
                json.dumps(wp.colors, ensure_ascii=False),
                wp.uploader,
                wp.views,
                wp.favorites_count,
                wp.created_at,
                wp.added_at,
                wp.last_shown_at,
                wp.shown_count,
                1 if wp.favorite else 0,
                1 if wp.tags_loaded else 0,
                wp.origin or "wallhaven",
                wp.local_name,
            ),
        )
        self.conn.commit()

    def get(self, wallpaper_id: str) -> Wallpaper | None:
        row = self.conn.execute("SELECT * FROM wallpapers WHERE id = ?", (wallpaper_id,)).fetchone()
        return self._row_to_wallpaper(row) if row else None

    def list_wallpapers(self) -> list[Wallpaper]:
        rows = self.conn.execute(
            "SELECT * FROM wallpapers ORDER BY added_at DESC, id DESC"
        ).fetchall()
        return [self._row_to_wallpaper(r) for r in rows]

    def list_by_added_asc(self) -> list[Wallpaper]:
        rows = self.conn.execute(
            "SELECT * FROM wallpapers ORDER BY added_at ASC, id ASC"
        ).fetchall()
        return [self._row_to_wallpaper(r) for r in rows]

    def list_favorites(self) -> list[Wallpaper]:
        rows = self.conn.execute(
            "SELECT * FROM wallpapers WHERE favorite = 1 ORDER BY added_at ASC, id ASC"
        ).fetchall()
        return [self._row_to_wallpaper(r) for r in rows]

    def count_all(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) AS n FROM wallpapers").fetchone()["n"])

    def count_normal(self) -> int:
        return int(
            self.conn.execute(
                "SELECT COUNT(*) AS n FROM wallpapers WHERE favorite = 0 AND origin != 'local'"
            ).fetchone()["n"]
        )

    def count_favorites(self) -> int:
        return int(
            self.conn.execute("SELECT COUNT(*) AS n FROM wallpapers WHERE favorite = 1").fetchone()["n"]
        )

    def count_local(self) -> int:
        return int(
            self.conn.execute("SELECT COUNT(*) AS n FROM wallpapers WHERE origin = 'local'").fetchone()["n"]
        )

    def total_bytes(self) -> int:
        row = self.conn.execute("SELECT COALESCE(SUM(file_size), 0) AS n FROM wallpapers").fetchone()
        return int(row["n"] or 0)

    def update_tags(self, wallpaper_id: str, tags: list[dict[str, Any]]) -> None:
        self.conn.execute(
            "UPDATE wallpapers SET tags_json = ?, tags_loaded = 1 WHERE id = ?",
            (json.dumps(tags, ensure_ascii=False), wallpaper_id),
        )
        self.conn.commit()

    def set_favorite(self, wallpaper_id: str, favorite: bool) -> None:
        self.conn.execute(
            "UPDATE wallpapers SET favorite = ? WHERE id = ?",
            (1 if favorite else 0, wallpaper_id),
        )
        self.conn.commit()

    def toggle_favorite(self, wallpaper_id: str) -> bool:
        row = self.conn.execute("SELECT favorite FROM wallpapers WHERE id = ?", (wallpaper_id,)).fetchone()
        if row is None:
            raise KeyError(wallpaper_id)
        new_value = 0 if row["favorite"] else 1
        self.conn.execute(
            "UPDATE wallpapers SET favorite = ? WHERE id = ?", (new_value, wallpaper_id)
        )
        self.conn.commit()
        return bool(new_value)

    def mark_shown(self, wallpaper_id: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.conn.execute(
            "UPDATE wallpapers SET last_shown_at = ?, shown_count = shown_count + 1 WHERE id = ?",
            (now, wallpaper_id),
        )
        self.conn.commit()

    def delete_wallpaper(self, wallpaper_id: str) -> Wallpaper | None:
        wp = self.get(wallpaper_id)
        if wp is None:
            return None
        self.conn.execute("DELETE FROM wallpapers WHERE id = ?", (wallpaper_id,))
        self.conn.commit()
        return wp

    def eviction_candidates(self, current_id: str | None) -> list[Wallpaper]:
        """Normal Wallhaven wallpapers, oldest first; never current or local imports."""
        rows = self.conn.execute(
            """
            SELECT * FROM wallpapers
            WHERE favorite = 0 AND origin != 'local' AND (? IS NULL OR id != ?)
            ORDER BY added_at ASC, id ASC
            """,
            (current_id, current_id),
        ).fetchall()
        return [self._row_to_wallpaper(r) for r in rows]

    # ------------------------------------------------------------------ seen
    def add_seen(self, wallpaper_ids: Iterable[str], now: float | None = None) -> None:
        now = time.time() if now is None else now
        rows = [(str(i), now) for i in wallpaper_ids if i]
        if not rows:
            return
        self.conn.executemany(
            "INSERT OR REPLACE INTO seen (id, seen_at) VALUES (?, ?)", rows
        )
        self.conn.commit()

    def seen_ids(self) -> set[str]:
        return {str(row["id"]) for row in self.conn.execute("SELECT id FROM seen").fetchall()}

    def clear_seen(self, keep_library: bool = True) -> int:
        if keep_library:
            cur = self.conn.execute(
                "DELETE FROM seen WHERE id NOT IN (SELECT id FROM wallpapers)"
            )
        else:
            cur = self.conn.execute("DELETE FROM seen")
        self.conn.commit()
        return int(cur.rowcount or 0)

    # ------------------------------------------------------------------ tags
    def upsert_tags(self, tags: Iterable[dict[str, Any]]) -> None:
        """Remember name -> tag id pairs learned from wallpaper details."""
        rows: list[tuple[int, str]] = []
        for tag in tags or []:
            if not isinstance(tag, dict):
                continue
            try:
                tag_id = int(tag.get("id"))
            except (TypeError, ValueError):
                continue
            name = " ".join(str(tag.get("name") or "").strip().split()).lower()
            if tag_id > 0 and name:
                rows.append((tag_id, name))
        if not rows:
            return
        self.conn.executemany(
            "INSERT OR REPLACE INTO tag_cache (id, name) VALUES (?, ?)", rows
        )
        self.conn.commit()

    def tag_id_map(self) -> dict[str, int]:
        rows = self.conn.execute("SELECT id, name FROM tag_cache").fetchall()
        return {str(r["name"]).lower(): int(r["id"]) for r in rows}

    def tag_id(self, name: str) -> int | None:
        row = self.conn.execute(
            "SELECT id FROM tag_cache WHERE name = ? COLLATE NOCASE",
            (" ".join(str(name or "").strip().split()).lower(),),
        ).fetchone()
        return int(row["id"]) if row else None

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return default

    def set_meta(self, key: str, value: Any) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        self.conn.commit()

    def delete_meta(self, key: str) -> None:
        self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self.conn.commit()
