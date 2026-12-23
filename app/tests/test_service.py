from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image

from whaledock import constants as C
from whaledock import jobs, win_utils
from whaledock.config import Config, save_config
from whaledock.repository import ImageInfo, inspect_and_normalize_image
from whaledock.service import AppService
from whaledock.sourcing import DiscoveryResult


def wait_until(qapp, predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


class StubFetch:
    def __init__(self, tmp_dir: Path):
        self.tmp_dir = tmp_dir
        self.counter = 0
        self.ids = []

    def __call__(self, client, config, tag_map, seen_ids, tmp_dir):
        wid = ["aa0001", "bb0002", "cc0003", "dd0004", "ee0005"][self.counter % 5]
        self.counter += 1
        self.ids.append(wid)
        path = tmp_dir / f"{wid}.part"
        Image.new("RGB", (320, 180), (30 + self.counter * 20, 60, 120)).save(path, "JPEG")
        info = inspect_and_normalize_image(path)
        item = {
            "id": wid,
            "url": f"https://wallhaven.cc/w/{wid}",
            "category": "anime",
            "purity": "sfw",
            "dimension_x": 320,
            "dimension_y": 180,
            "resolution": "320x180",
            "file_size": info.bytes,
            "file_type": info.file_type,
            "path": f"https://w.wallhaven.cc/full/xx/wallhaven-{wid}.jpg",
            "colors": [],
            "views": 1,
            "favorites": 0,
        }
        detail = {"tags": [{"id": 1070, "name": "pantyhose"}], "uploader": {"username": "u"}}
        return jobs.PreparedFetch(
            item=item,
            image=ImageInfo(info.path, 3840, 2160, info.extension, info.file_type, info.bytes),
            detail=detail,
            fallback_used=False,
            group_label="pantyhose",
            q="id:1070",
        )


@pytest.fixture
def service(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    cfg = Config()
    cfg.repo_dir = str(tmp_path / "repo")
    cfg.max_normal = 2
    save_config(cfg, data)
    applied = []
    applied_calls = []

    def fake_set_wallpaper(p, **kwargs):
        applied.append(Path(p))
        applied_calls.append(kwargs)
        mode = kwargs.get("fit_mode", "auto")
        return mode if mode in {"center", "tile"} else "fit"

    monkeypatch.setattr(win_utils, "set_wallpaper", fake_set_wallpaper)
    svc = AppService(data)
    svc.applied_paths = applied  # type: ignore[attr-defined]
    svc.applied_calls = applied_calls  # type: ignore[attr-defined]
    stub = StubFetch(svc.repo.tmp_dir)
    monkeypatch.setattr(jobs, "fetch_new_wallpaper", stub)
    svc.stub_fetch = stub  # type: ignore[attr-defined]
    yield svc
    svc.shutdown()
    qapp.processEvents()


def test_manual_first_wallpaper_end_to_end(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    assert svc.current.id == "aa0001"
    assert svc.applied_paths == [svc.repo.path_for(svc.current)]
    assert svc.applied_calls[-1]["fit_mode"] == "auto"
    assert svc.applied_calls[-1]["image_size"] == (svc.current.width, svc.current.height)
    assert svc.db.get_meta("last_wallpaper_fit_mode") == "auto"
    assert svc.db.get_meta("last_wallpaper_fit") == "fit"
    assert svc.repo.path_for(svc.current).is_file()
    assert svc.db.count_all() == 1
    assert svc.db.get_meta("current_id") == "aa0001"
    assert svc.db.get_meta("last_fetch_at") is not None
    assert svc.db.get_meta("last_rotate_at") is not None


def test_reapply_current_wallpaper_uses_new_display_mode(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    cfg = svc.config.copy()
    cfg.wallpaper_fit = "center"
    svc.apply_config(cfg, reset_schedule=False)
    count = len(svc.applied_paths)
    assert svc.reapply_current_wallpaper() is True
    assert len(svc.applied_paths) == count + 1
    assert svc.applied_calls[-1]["fit_mode"] == "center"
    assert svc.db.get_meta("last_wallpaper_fit_mode") == "center"
    assert svc.db.get_meta("last_wallpaper_fit") == "center"
    # Quiet mode (used by the startup migration) must not emit a toast.
    notices = []
    svc.notice.connect(lambda text, level="info": notices.append(text))
    assert svc.reapply_current_wallpaper(notify=False) is True
    assert notices == []
    assert svc.current.favorite is False
    assert svc.current.tags_loaded is True
    assert svc.current.tag_names == ["pantyhose"]


def test_cap_cleanup_protects_current_and_oldest_goes(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    # max normal = 2; current aa0001 + bb0002 + cc0003 -> oldest non-current is bb0002.
    ids = {w.id for w in svc.db.list_wallpapers()}
    assert ids == {"aa0001", "cc0003"}
    assert svc.current.id == "aa0001"
    assert not svc.repo.path_for("bb0002").exists()
    assert svc.db.get("bb0002") is None
    assert "bb0002" in svc.db.seen_ids()


def test_favorite_toggle_and_favorite_exempt_from_normal_count(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    assert svc.toggle_favorite("aa0001") is True
    assert svc.db.count_normal() == 0 and svc.db.count_favorites() == 1
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    assert svc.db.count_normal() == 1 and svc.db.count_favorites() == 1
    assert svc.toggle_favorite("aa0001") is False
    assert svc.db.count_normal() == 2


def test_manual_next_uses_unseen_item_before_network_fetch(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    calls_before = svc.stub_fetch.counter
    svc.manual_next()  # fresh mode, bb0002 is an unseen local item
    assert wait_until(qapp, lambda: svc.current.id == "bb0002" and not svc.busy)
    assert svc.stub_fetch.counter == calls_before


def test_manual_set_and_delete_current(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    svc.manual_set("bb0002")
    assert svc.current.id == "bb0002"
    assert svc.delete_wallpaper("bb0002") is True
    assert svc.current is None
    assert svc.current_id is None
    assert svc.db.get_meta("current_id") is None
    assert svc.db.count_all() == 1


def test_apply_config_keeps_repo_and_resets_schedule(service, qapp):
    svc = service
    cfg = svc.config.copy()
    cfg.fetch_interval_min = 7
    cfg.rotate_interval_min = 9
    svc.apply_config(cfg, reset_schedule=True)
    assert svc.config.fetch_interval_min == 7
    assert svc.config.rotate_interval_min == 9
    assert svc._next_fetch_at is not None
    assert svc._next_rotate_at is not None
    # Changing the repo path via generic config is refused: files must be migrated.
    bad = svc.config.copy()
    bad.repo_dir = str(Path(svc.repo.repo_dir).parent / "elsewhere")
    with pytest.raises(Exception):
        svc.apply_config(bad)
    assert svc.config.repo_dir == str(svc.repo.repo_dir)


def test_apply_account_settings_merges_defaults(service, qapp):
    svc = service
    svc.config.exclude_tags = ["local-exclude"]
    svc.apply_account_settings(
        {
            "categories": ["general", "anime", "people"],
            "purity": ["sfw", "sketchy"],
            "toplist_range": "3M",
            "tag_blacklist": ["text", "local-exclude"],
        }
    )
    cfg = svc.config
    assert cfg.categories == ["general", "anime", "people"]
    assert cfg.purity == ["sfw", "sketchy"]
    assert cfg.top_range == "3M"
    assert cfg.exclude_tags == ["local-exclude", "text"]


def test_scheduler_tick_prefers_unseen_local_before_fetch(service, qapp, monkeypatch):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    fetched = []
    monkeypatch.setattr(svc, "_start_auto_fetch", lambda *, manual: fetched.append(manual))
    monkeypatch.setattr(svc, "_start_fresh_rotate", lambda *, manual: fetched.append(("fresh", manual)))
    svc._scheduler_running = True
    svc.config.rotation_mode = "fresh"
    svc.config.auto_fetch = True
    svc.config.auto_rotate = True
    svc._next_rotate_at = 0.0
    svc._next_fetch_at = time.time() + 3600
    svc._tick()
    assert svc.current.id == "bb0002"
    assert fetched == []


def test_scheduler_tick_on_empty_triggers_bootstrap_only(service, qapp, monkeypatch):
    svc = service
    calls = []
    monkeypatch.setattr(svc, "_start_fresh_rotate", lambda *, manual: calls.append(manual))
    svc._scheduler_running = True
    svc._next_rotate_at = 0.0
    svc._next_fetch_at = 0.0
    svc._tick()
    assert calls == [False]


def test_scheduler_respects_pause_and_busy(service, qapp, monkeypatch):
    svc = service
    calls = []
    monkeypatch.setattr(svc, "_start_fresh_rotate", lambda *, manual: calls.append(manual))
    svc._scheduler_running = True
    svc._next_rotate_at = 0.0
    svc._next_fetch_at = 0.0
    svc.set_paused(True)
    svc._tick()
    assert calls == []
    svc.set_paused(False)
    svc._busy = True
    svc._tick()
    assert calls == []
    svc._busy = False
    svc._tick()
    assert calls == [False]


def test_discovery_task_returns_result(service, qapp, monkeypatch):
    svc = service
    result = DiscoveryResult(items=[], page=1, has_more=False, group_labels=[], using_tag_filter=True, qs=[])

    def fake_search(client, config, tag_map, page):
        return result

    monkeypatch.setattr(jobs, "search_page", fake_search)
    got = []
    svc.search_discovery_async(1, got.append, lambda e: got.append(e))
    assert wait_until(qapp, lambda: bool(got))
    assert got[0] is result


def test_import_discovery_item_with_favorite_and_set(service, qapp, monkeypatch):
    svc = service
    tmp_dir = svc.repo.tmp_dir

    def fake_download(client, item, passed_tmp_dir, detail=None):
        path = Path(passed_tmp_dir) / f"{item['id']}.part"
        Image.new("RGB", (320, 180), (80, 160, 200)).save(path, "JPEG")
        info = inspect_and_normalize_image(path)
        return jobs.DownloadPrepared(
            item=item,
            image=ImageInfo(info.path, 3840, 2160, info.extension, info.file_type, info.bytes),
            detail={
                "tags": [
                    {"id": 53281, "name": "black pantyhose"},
                    {"id": 1070, "name": "pantyhose"},
                ],
                "uploader": {"username": "discoverer"},
                "views": 99,
            },
        )

    monkeypatch.setattr(jobs, "download_specific", fake_download)
    item = {
        "id": "disc001",
        "url": "https://wallhaven.cc/w/disc001",
        "short_url": "https://whvn.cc/disc001",
        "category": "anime",
        "purity": "sketchy",
        "dimension_x": 3840,
        "dimension_y": 2160,
        "resolution": "3840x2160",
        "file_size": 1000,
        "file_type": "image/jpeg",
        "path": "https://w.wallhaven.cc/full/di/wallhaven-disc001.jpg",
        "colors": [], "views": 1, "favorites": 2,
        "thumbs": {"large": "https://th.wallhaven.cc/lg/di/disc001.jpg"},
    }
    svc.import_discovery_item(item, set_now=True, favorite=True)
    assert wait_until(qapp, lambda: not svc.busy and svc.db.get("disc001") is not None)
    wp = svc.db.get("disc001")
    assert wp is not None
    assert wp.favorite is True
    assert wp.tags_loaded is True
    assert wp.tag_names == ["black pantyhose", "pantyhose"]
    assert svc.current_id == "disc001"
    assert svc.db.count_normal() == 0 and svc.db.count_favorites() == 1
    assert svc.db.tag_id("black pantyhose") == 53281
    assert svc.repo.path_for(wp).is_file()
    # Clicking "仅入库" on an already-present item must not download again or unfavorite it.
    svc.import_discovery_item(item, set_now=False, favorite=False)
    assert svc.db.count_all() == 1
    assert svc.db.get("disc001").favorite is True


def test_local_import_keeps_originals_tags_and_eviction_safety(tmp_path, service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    wallhaven = svc.current
    wallhaven_tags = list(wallhaven.tag_names)
    assert wallhaven_tags, "the stubbed Wallhaven wallpaper should have tags"

    source = tmp_path / "我的 本地 猫猫.png"
    Image.new("RGB", (640, 480), (40, 120, 190)).save(source, "PNG")
    original_bytes = source.read_bytes()
    not_image = tmp_path / "not-an-image.jpg"
    not_image.write_text("definitely not an image", encoding="utf-8")

    notices: list[tuple[str, str]] = []
    svc.notice.connect(lambda text, level="info": notices.append((text, level)))
    svc.import_local_files([source, not_image])
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_local() == 1)

    local = next(w for w in svc.db.list_wallpapers() if w.origin == "local")
    assert local.title == "我的 本地 猫猫"
    assert local.category == "general" and local.purity == "local"
    assert local.tags == [] and local.tags_loaded is True
    assert local.resolution == "640x480"
    assert svc.repo.path_for(local).is_file()
    assert svc.repo.thumbnail_path(local.id).is_file()

    # The user's original is never moved or modified; the repo gets a copy.
    assert source.is_file() and source.read_bytes() == original_bytes
    assert svc.repo.path_for(local).read_bytes() == original_bytes

    # Existing Wallhaven tags and metadata are untouched; local items do not
    # count toward the normal cap and are never eviction candidates.
    assert svc.db.get(wallhaven.id).tag_names == wallhaven_tags
    assert svc.db.count_normal() == 1
    assert local.id not in {w.id for w in svc.db.eviction_candidates(svc.current_id)}
    assert svc.repo.enforce_limit(1, svc.current_id) == []

    # Re-importing the same file is a no-op (hash-based id).
    svc.import_local_files([source])
    assert wait_until(qapp, lambda: not svc.busy)
    assert svc.db.count_local() == 1
    assert any("已在库里" in text or "已经在仓库里" in text for text, _ in notices)
    assert any("没有" in text or "没导入" in text for text, _ in notices)

    # Deleting a local item removes only the managed copy / row.
    assert svc.delete_wallpaper(local.id) is True
    assert source.is_file() and source.read_bytes() == original_bytes
    assert svc.db.get(local.id) is None


def test_apply_schedule_config_is_light_and_persisted(service, qapp):
    svc = service
    schedule: list[int] = []
    configs: list[int] = []
    svc.schedule_changed.connect(lambda: schedule.append(1))
    svc.config_changed.connect(lambda: configs.append(1))
    cfg = svc.config.copy()
    cfg.fetch_interval_min = 7
    cfg.rotate_interval_min = 9
    cfg.interval_locked = True
    svc.apply_schedule_config(cfg, reset_schedule=True)
    # normalize() enforces equal intervals while locked; no heavy config signal fires.
    assert svc.config.fetch_interval_min == 7
    assert svc.config.rotate_interval_min == 7
    assert schedule == [1] and configs == []
    assert svc._next_fetch_at is not None and svc._next_rotate_at is not None
    # Regular config changes still use the existing full signal.
    cfg2 = svc.config.copy()
    cfg2.interval_locked = False
    cfg2.fetch_interval_min = 11
    svc.apply_config(cfg2, reset_schedule=False)
    assert len(configs) == 1


def test_harness_bridge_publishes_state_and_library(service, qapp, tmp_path):
    import json

    svc = service
    bridge = svc.bridge
    state = json.loads(bridge.state_path.read_text("utf-8"))
    library = json.loads(bridge.library_path.read_text("utf-8"))
    assert state["schema"] == 1 and state["current"] is None
    assert library["count"] == 0 and library["items"] == []

    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    state = json.loads(bridge.state_path.read_text("utf-8"))
    current = state["current"]
    assert current["id"] == svc.current.id
    assert current["filename"] == svc.current.filename
    assert current["token"].startswith(svc.current.id + "-")
    assert state["settings"]["backgroundDim"] == 60
    assert state["settings"]["backgroundBlur"] == 24

    cfg = svc.config.copy()
    cfg.background_dim = 42
    cfg.background_blur = 8
    svc.apply_config(cfg, reset_schedule=False)
    state2 = json.loads(bridge.state_path.read_text("utf-8"))
    assert state2["settings"]["backgroundDim"] == 42
    assert state2["settings"]["backgroundBlur"] == 8
    assert state2["revision"] != state["revision"]

    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    library = json.loads(bridge.library_path.read_text("utf-8"))
    assert library["count"] == 2
    assert {item["id"] for item in library["items"]} == {"aa0001", "bb0002"}
    assert all(item["filename"].startswith("wallhaven-") for item in library["items"])
    assert all(item["token"].startswith(item["id"] + "-") for item in library["items"])

    # Local imports are part of the same allowlisted library index.
    source = tmp_path / "dsh local pick.png"
    Image.new("RGB", (500, 300), (30, 90, 170)).save(source, "PNG")
    svc.import_local_files([source])
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_local() == 1)
    library = json.loads(bridge.library_path.read_text("utf-8"))
    local = next(item for item in library["items"] if item["origin"] == "local")
    assert local["title"] == "dsh local pick"
    assert (svc.repo.repo_dir / local["filename"]).is_file()


def test_bridge_publishes_current_entry_in_library_before_state(service, qapp):
    """Rotation must never advertise a current image missing from the library."""
    import json

    svc = service
    seen: list[tuple[str | None, set[str]]] = []

    def snapshot_at_current_changed() -> None:
        state = json.loads(svc.bridge.state_path.read_text("utf-8"))
        library = json.loads(svc.bridge.library_path.read_text("utf-8"))
        current_id = state["current"]["id"] if state.get("current") else None
        seen.append((current_id, {item["id"] for item in library["items"]}))

    svc.current_changed.connect(snapshot_at_current_changed)
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    assert seen, "manual_first_wallpaper must emit current_changed"
    assert seen[0][0] is not None and seen[0][0] in seen[0][1]


def test_dislike_current_deletes_old_and_rotates_to_unseen(service, qapp):
    svc = service
    svc.manual_first_wallpaper()
    assert wait_until(qapp, lambda: not svc.busy and svc.current is not None)
    svc.manual_fetch()
    assert wait_until(qapp, lambda: not svc.busy and svc.db.count_all() == 2)
    old = svc.current
    assert old.id == "aa0001"
    old_path = svc.repo.path_for(old)
    notices: list[tuple[str, str]] = []
    svc.notice.connect(lambda message, level: notices.append((message, level)))

    assert svc.dislike_current() is True
    assert wait_until(qapp, lambda: svc.current is not None and svc.current.id == "bb0002" and not svc.busy)
    assert svc.current.id == "bb0002"
    assert svc.db.get(old.id) is None
    assert not old_path.exists()
    assert svc.db.count_all() == 1
    assert svc.applied_paths[-1] == svc.repo.path_for(svc.current)
    assert any("请出图库" in message and "换到下一张" in message for message, _ in notices)
    # The disliked Wallhaven id stays in seen history so a fresh fetch won't
    # immediately hand the same image back.
    assert old.id in svc.db.seen_ids()
