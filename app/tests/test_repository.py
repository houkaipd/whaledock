from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from whaledock.database import Database
from whaledock.repository import (
    ImageInfo,
    Repository,
    RepositoryError,
    format_bytes,
    inspect_and_normalize_image,
)


def make_image(path: Path, color=(120, 80, 160)) -> Path:
    Image.new("RGB", (320, 180), color).save(path, "JPEG")
    return path


def make_item(wid: str, **overrides):
    data = {
        "id": wid,
        "url": f"https://wallhaven.cc/w/{wid}",
        "short_url": f"https://whvn.cc/{wid}",
        "category": "anime",
        "purity": "sfw",
        "dimension_x": 320,
        "dimension_y": 180,
        "resolution": "320x180",
        "file_size": 100,
        "file_type": "image/jpeg",
        "path": f"https://w.wallhaven.cc/full/xx/wallhaven-{wid}.jpg",
        "colors": ["#112233"],
        "views": 5,
        "favorites": 2,
        "created_at": "2026-01-01 00:00:00",
        "thumbs": {"large": f"https://th.wallhaven.cc/lg/xx/{wid}.jpg"},
    }
    data.update(overrides)
    return data


def add(repo: Repository, tmp_path: Path, wid: str, *, now: float, favorite=False, detail=None):
    tmp = tmp_path / f"{wid}.part"
    make_image(tmp)
    info = inspect_and_normalize_image(tmp)
    return repo.add_downloaded(make_item(wid), info, detail, favorite=favorite, now=now)


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "library.db")
    repo = Repository(db, tmp_path / "repo", tmp_path / "thumbs")
    yield repo
    db.close()


def test_add_downloaded_persists_metadata_and_thumbnail(repo, tmp_path):
    detail = {
        "tags": [{"id": 1070, "name": "pantyhose"}, {"id": 53281, "name": "black pantyhose"}],
        "uploader": {"username": "tester"},
        "views": 55,
        "favorites": 12,
    }
    wp = add(repo, tmp_path, "abc123", now=100.0, detail=detail)
    assert wp.filename == "wallhaven-abc123.jpg"
    assert wp.favorite is False
    assert wp.tags_loaded is True
    assert wp.tag_names == ["pantyhose", "black pantyhose"]
    assert wp.uploader == "tester"
    assert wp.views == 55 and wp.favorites_count == 12
    assert wp.width == 320 and wp.height == 180
    assert repo.path_for(wp).is_file()
    assert repo.thumbnail_path("abc123").is_file()
    assert repo.db.get("abc123") is not None
    assert "abc123" in repo.db.seen_ids()
    assert repo.db.tag_id("pantyhose") == 1070


def test_duplicate_add_does_not_overwrite_and_favorite_can_be_applied(repo, tmp_path):
    first = add(repo, tmp_path, "dup001", now=1.0)
    assert first.favorite is False
    temp = tmp_path / "again.part"
    make_image(temp)
    info = inspect_and_normalize_image(temp)
    again = repo.add_downloaded(make_item("dup001"), info, None, favorite=True, now=2.0)
    assert again.id == "dup001"
    assert again.favorite is True
    assert repo.db.count_all() == 1
    assert not temp.exists()  # temp cleaned when duplicate


def test_enforce_limit_never_removes_favorites_or_current(repo, tmp_path):
    t0 = 1000.0
    for i, wid in enumerate(["one", "two", "three", "four", "five"]):
        add(repo, tmp_path, wid, now=t0 + i)
    repo.set_favorite("two", True)
    removed = repo.enforce_limit(2, current_id="five")
    assert [w.id for w in removed] == ["one", "three"]
    assert [w.id for w in repo.db.list_wallpapers()] == ["five", "four", "two"]
    assert repo.db.count_normal() == 2
    assert repo.db.count_favorites() == 1
    assert repo.db.get("two").favorite is True
    assert repo.path_for(repo.db.get("five")).is_file()
    assert not repo.path_for("wallhaven-one.jpg").exists()
    assert not repo.thumbnail_path("one").exists()
    # Seen history keeps evicted IDs so hot doesn't immediately fetch them again.
    assert {"one", "three"} <= repo.db.seen_ids()
    # Current wallpaper is protected even when the limit is below the count.
    assert [w.id for w in repo.enforce_limit(0, current_id="five")] == ["four"]
    assert repo.db.count_normal() == 1
    # Favorites never count, and when everything is a favorite nothing else is deleted.
    repo.set_favorite("five", True)
    assert repo.enforce_limit(0, current_id="five") == []


def test_delete_removes_file_and_row_but_keeps_seen(repo, tmp_path):
    add(repo, tmp_path, "del001", now=1.0)
    assert repo.delete("del001") is True
    assert repo.db.get("del001") is None
    assert not repo.path_for("wallhaven-del001.jpg").exists()
    assert not repo.thumbnail_path("del001").exists()
    assert "del001" in repo.db.seen_ids()
    assert repo.delete("del001") is False


def test_move_repository_moves_managed_files_only(repo, tmp_path):
    add(repo, tmp_path, "mv1", now=1.0)
    add(repo, tmp_path, "mv2", now=2.0)
    old = tmp_path / "repo"
    (old / "user-file.txt").write_text("leave me", encoding="utf-8")
    new = tmp_path / "new-repo"
    result = repo.move_repository(new)
    assert result["moved"] == 2
    assert Path(result["repo_dir"]) == new.resolve()
    assert repo.repo_dir == new.resolve()
    assert (new / "wallhaven-mv1.jpg").is_file()
    assert (new / "wallhaven-mv2.jpg").is_file()
    assert (old / "user-file.txt").read_text(encoding="utf-8") == "leave me"
    assert not (old / "wallhaven-mv1.jpg").exists()
    # DB rows are still usable because they store filenames, not absolute paths.
    assert repo.db.get("mv1") is not None
    assert repo.path_for(repo.db.get("mv1")).is_file()


def test_move_repository_refuses_conflict_without_touching_files(tmp_path):
    db = Database(tmp_path / "library.db")
    repo = Repository(db, tmp_path / "repo", tmp_path / "thumbs")
    add(repo, tmp_path, "conflict", now=1.0)
    target = tmp_path / "target"
    target.mkdir()
    (target / "wallhaven-conflict.jpg").write_bytes(b"existing user file")
    with pytest.raises(RepositoryError):
        repo.move_repository(target)
    assert repo.repo_dir == (tmp_path / "repo").resolve()
    assert (tmp_path / "repo" / "wallhaven-conflict.jpg").is_file()
    assert (target / "wallhaven-conflict.jpg").read_bytes() == b"existing user file"


def test_inspect_rejects_non_image(tmp_path):
    bad = tmp_path / "bad.part"
    bad.write_text("this is not an image", encoding="utf-8")
    with pytest.raises(RepositoryError):
        inspect_and_normalize_image(bad)


def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(1024) == "1 KB"
    assert format_bytes(5 * 1024 * 1024).endswith("MB")
