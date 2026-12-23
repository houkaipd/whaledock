"""Application service: state, scheduler, background jobs and rotation policy."""

from __future__ import annotations

import logging
import math
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from . import constants as C
from . import harness_bridge, jobs, win_utils
from .api import (
    ApiResponseError,
    NetworkError,
    RateLimitError,
    UnauthorizedError,
    WallhavenClient,
    WallhavenError,
)
from .config import (
    Config,
    ConfigError,
    load_config,
    normalize_tag,
    normalize_tags,
    save_config,
)
from .database import Database, Wallpaper
from .repository import Repository, RepositoryError, format_bytes
from .selection import pick_next
from .sourcing import DiscoveryResult, group_preview_text

log = logging.getLogger(__name__)


class ServiceError(RuntimeError):
    pass


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, (RateLimitError, UnauthorizedError, NetworkError, ApiResponseError, WallhavenError)):
        return str(exc)
    if isinstance(exc, (RepositoryError, ConfigError, ServiceError)):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "没有写入权限，检查一下仓库目录的位置。"
    if isinstance(exc, FileNotFoundError):
        return "找不到壁纸文件，可能被移动或删除了。"
    return f"出了点小问题：{exc}"


class AsyncJobRunner(QObject):
    """Deliver thread-pool results back on the Qt main thread."""

    job_finished = Signal(str, object, object)

    def __init__(self, parent: QObject | None = None, max_workers: int = 4):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="whaledock")
        self._callbacks: dict[str, tuple[Callable[[Any], None] | None, Callable[[BaseException], None] | None]] = {}
        self._lock = threading.Lock()
        self._closed = False
        self.job_finished.connect(self._deliver)

    def submit(
        self,
        key: str,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        if self._closed:
            raise RuntimeError("task runner is closed")
        with self._lock:
            self._callbacks[key] = (on_done, on_error)
        self._pool.submit(self._run, key, fn)

    def _run(self, key: str, fn: Callable[[], Any]) -> None:
        result: Any = None
        error: BaseException | None = None
        try:
            result = fn()
        except BaseException as exc:  # noqa: BLE001 - delivered to UI
            error = exc
        if not self._closed:
            self.job_finished.emit(key, result, error)

    @Slot(str, object, object)
    def _deliver(self, key: str, result: Any, error: BaseException | None) -> None:
        with self._lock:
            callbacks = self._callbacks.pop(key, None)
        if callbacks is None:
            return
        on_done, on_error = callbacks
        try:
            if error is not None:
                if on_error is not None:
                    on_error(error)
            elif on_done is not None:
                on_done(result)
        except Exception:
            log.exception("task callback failed for %s", key)

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)


class AppService(QObject):
    library_changed = Signal()
    current_changed = Signal()
    config_changed = Signal()
    schedule_changed = Signal()  # interval / auto / rotation-mode only; no full-page reload
    busy_changed = Signal(bool)
    paused_changed = Signal(bool)
    notice = Signal(str, str)  # message, level ("info" | "success" | "error")
    api_key_changed = Signal(bool)

    def __init__(
        self,
        data_dir: Path | str | None = None,
        *,
        now_fn: Callable[[], float] | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.data_dir = Path(data_dir).expanduser() if data_dir else C.data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._now = now_fn or time.time
        self.config: Config = load_config(self.data_dir)
        self.db = Database(self.data_dir / "library.db")
        self.repo = Repository(self.db, self.config.repo_dir, self.data_dir / "thumbs")
        self.secret_store = win_utils.SecretStore(self.data_dir / "api_key.dat")
        self.api_key = self.secret_store.load().strip()
        self.client = WallhavenClient(self.api_key)
        self.runner = AsyncJobRunner(parent=self)

        self.current_id: str | None = self.db.get_meta("current_id")
        if self.current_id:
            current = self.db.get(self.current_id)
            if current is None or not self.repo.path_for(current).is_file():
                self.current_id = None
                self.db.delete_meta("current_id")

        self._scheduler_running = False
        self._tick_timer: QTimer | None = None
        self._paused = False
        self._busy = False
        self._busy_reason = ""
        self._next_fetch_at: float | None = None
        self._next_rotate_at: float | None = None
        self._notified: set[str] = set()
        self._closing = False
        self.repo.clean_temp_files()
        self.bridge = harness_bridge.HarnessBridge(self.data_dir, self.repo, self.db)
        self.current_changed.connect(self._sync_harness_bridge_state)
        self.config_changed.connect(self._sync_harness_bridge_state)
        self.library_changed.connect(self._sync_harness_bridge_state)
        self.library_changed.connect(self._sync_harness_bridge_library)
        self._sync_harness_bridge_library()
        self._sync_harness_bridge_state()

    # ------------------------------------------------------------ properties
    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def busy_reason(self) -> str:
        return self._busy_reason

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def scheduler_running(self) -> bool:
        return self._scheduler_running

    @property
    def current(self) -> Wallpaper | None:
        if not self.current_id:
            return None
        return self.db.get(self.current_id)

    def counts(self) -> tuple[int, int]:
        return self.db.count_normal(), self.db.count_favorites()

    def total_size_label(self) -> str:
        return format_bytes(self.db.total_bytes())

    def available_wallpapers(self) -> list[Wallpaper]:
        return [w for w in self.db.list_wallpapers() if self.repo.path_for(w).is_file()]

    def tag_summary(self) -> str:
        tag_map = self.db.tag_id_map()
        return group_preview_text(self.config, tag_map)

    def countdown_seconds(self) -> int | None:
        if self._paused or not self._scheduler_running:
            return None
        if not self.config.auto_rotate or self._next_rotate_at is None:
            return None
        return max(0, int(math.ceil(self._next_rotate_at - self._now())))

    def fetch_countdown_seconds(self) -> int | None:
        if self._paused or not self._scheduler_running:
            return None
        if not self.config.auto_fetch or self._next_fetch_at is None:
            return None
        return max(0, int(math.ceil(self._next_fetch_at - self._now())))

    def refresh_counts(self) -> None:
        self.library_changed.emit()

    # -------------------------------------------------------------- scheduler
    def start_scheduler(self) -> None:
        if self._scheduler_running:
            return
        self._scheduler_running = True
        if self._tick_timer is None:
            self._tick_timer = QTimer(self)
            self._tick_timer.setInterval(1000)
            self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start()
        self._restore_schedule()
        QTimer.singleShot(250, self._tick)

    def stop_scheduler(self) -> None:
        self._scheduler_running = False
        if self._tick_timer is not None:
            self._tick_timer.stop()

    def _restore_schedule(self) -> None:
        now = self._now()
        last_fetch = self.db.get_meta("last_fetch_at")
        last_rotate = self.db.get_meta("last_rotate_at")
        if self.config.auto_fetch:
            self._next_fetch_at = (
                now if last_fetch is None else max(now, float(last_fetch) + self.config.fetch_interval_min * 60)
            )
        else:
            self._next_fetch_at = None
        if self.config.auto_rotate:
            self._next_rotate_at = (
                now if last_rotate is None else max(now, float(last_rotate) + self.config.rotate_interval_min * 60)
            )
        else:
            self._next_rotate_at = None

    def _reset_schedule(self, *, immediate_if_empty: bool = True) -> None:
        now = self._now()
        empty = self.db.count_all() == 0
        if self.config.auto_fetch:
            self._next_fetch_at = now if (immediate_if_empty and empty) else now + self.config.fetch_interval_min * 60
        else:
            self._next_fetch_at = None
        if self.config.auto_rotate:
            self._next_rotate_at = now if (immediate_if_empty and empty) else now + self.config.rotate_interval_min * 60
        else:
            self._next_rotate_at = None

    def _mark_fetch_attempt(self, when: float | None = None) -> None:
        stamp = self._now() if when is None else when
        self.db.set_meta("last_fetch_at", stamp)
        self._next_fetch_at = (
            stamp + self.config.fetch_interval_min * 60 if self.config.auto_fetch else None
        )

    def _mark_rotate_attempt(self, when: float | None = None) -> None:
        stamp = self._now() if when is None else when
        self.db.set_meta("last_rotate_at", stamp)
        self._next_rotate_at = (
            stamp + self.config.rotate_interval_min * 60 if self.config.auto_rotate else None
        )

    def _tick(self) -> None:
        if self._closing or not self._scheduler_running or self._paused or self._busy:
            return
        now = self._now()
        rotate_due = bool(
            self.config.auto_rotate and self._next_rotate_at is not None and now >= self._next_rotate_at
        )
        fetch_due = bool(
            self.config.auto_fetch and self._next_fetch_at is not None and now >= self._next_fetch_at
        )
        if rotate_due and self.config.rotation_mode == "fresh":
            unseen = self._newest_unseen()
            if unseen is not None:
                self._set_specific_current(unseen, from_auto=True)
                rotate_due = False
            elif self.config.auto_fetch:
                self._start_fresh_rotate(manual=False)
                return
            else:
                self._auto_rotate_once(manual=False)
                rotate_due = False
        elif rotate_due:
            self._auto_rotate_once(manual=False)
            rotate_due = False

        if fetch_due and self.config.auto_fetch and not self._busy:
            self._start_auto_fetch(manual=False)

    def set_paused(self, paused: bool) -> None:
        if self._paused == paused:
            return
        self._paused = bool(paused)
        if not self._paused:
            self._reset_schedule(immediate_if_empty=True)
        self.paused_changed.emit(self._paused)

    def toggle_paused(self) -> None:
        self.set_paused(not self._paused)

    # ------------------------------------------------------------- core actions
    def _newest_unseen(self) -> Wallpaper | None:
        current = self.current_id
        items = [
            w
            for w in self.db.list_wallpapers()
            if w.id != current and w.last_shown_at is None and self.repo.path_for(w).is_file()
        ]
        if not items:
            return None
        return max(items, key=lambda w: (w.added_at, w.id))

    def _set_busy(self, busy: bool, reason: str = "") -> None:
        self._busy = busy
        self._busy_reason = reason if busy else ""
        self.busy_changed.emit(busy)

    # --------------------------------------------------------------- harness bridge
    def _sync_harness_bridge_state(self, *_args) -> None:
        try:
            self.bridge.sync_state(self.current_id, self.config)
        except Exception:
            log.exception("WhaleDock bridge state sync failed")

    def _sync_harness_bridge_library(self, *_args) -> None:
        try:
            self.bridge.sync_library()
        except Exception:
            log.exception("WhaleDock bridge library sync failed")

    def _task_key(self, prefix: str) -> str:
        return f"{prefix}:{uuid.uuid4().hex}"

    def _notify_once(self, key: str, message: str, level: str = "info") -> None:
        if key in self._notified:
            return
        self._notified.add(key)
        self.notice.emit(message, level)

    def _apply_wallpaper(self, wp: Wallpaper) -> None:
        path = self.repo.path_for(wp)
        if not path.is_file():
            raise ServiceError("壁纸文件不见了，可能被移动或删除了。")
        cfg = self.config
        try:
            resolved = win_utils.set_wallpaper(
                path,
                fit_mode=cfg.wallpaper_fit,
                image_size=(wp.width, wp.height),
            )
        except PermissionError as exc:
            raise ServiceError("系统拒绝了壁纸切换（没有桌面写入权限）。") from exc
        except OSError as exc:
            raise ServiceError(f"设置桌面壁纸失败：{exc}") from exc
        self.db.set_meta("last_wallpaper_fit", resolved)
        self.db.set_meta("last_wallpaper_fit_mode", cfg.wallpaper_fit)
        self.current_id = wp.id
        self.db.set_meta("current_id", wp.id)
        self.db.mark_shown(wp.id, self._now())
        self.current_changed.emit()

    def reapply_current_wallpaper(self, *, notify: bool = True) -> bool:
        """Re-apply the current wallpaper so a display-mode change takes effect."""
        if self._busy:
            if notify:
                self.notice.emit("正在忙呢，等这次操作完成再改显示方式。", "info")
            return False
        wp = self.current
        if wp is None:
            if notify:
                self.notice.emit("还没有当前壁纸——先换一张，显示方式会在设壁纸时生效。", "info")
            return False
        try:
            self._apply_wallpaper(wp)
        except Exception as exc:
            log.exception("reapply wallpaper failed")
            if notify:
                self.notice.emit("重新应用当前壁纸失败：" + friendly_error(exc), "error")
            return False
        if notify:
            self.notice.emit("已按新的显示方式重新应用当前壁纸。", "success")
        return True

    def _mark_rotation_done(self) -> None:
        self._mark_rotate_attempt()
        self.library_changed.emit()

    def _set_specific_current(
        self,
        wp_or_id: Wallpaper | str,
        *,
        from_auto: bool = False,
        reset_timer: bool = True,
    ) -> bool:
        wp = self.db.get(wp_or_id) if isinstance(wp_or_id, str) else wp_or_id
        if wp is None:
            if not from_auto:
                self.notice.emit("这张壁纸已经不在仓库里了。", "error")
            return False
        try:
            self._apply_wallpaper(wp)
        except Exception as exc:
            log.exception("set wallpaper failed")
            self.notice.emit("壁纸设置失败：" + friendly_error(exc), "error")
            if from_auto:
                self._mark_rotate_attempt()
            return False
        if reset_timer:
            self._mark_rotate_attempt()
        self.library_changed.emit()
        return True

    def _auto_rotate_once(self, *, manual: bool) -> bool:
        items = self.available_wallpapers()
        if not items:
            self._mark_rotate_attempt()
            message = "仓库还是空的。先点「抓取一张」吧。" if not self.config.include_tags else "当前筛选下还没有壁纸，先抓一张吧。"
            if manual:
                self.notice.emit(message, "info")
            else:
                self._notify_once("rotate_empty", message, "info")
            return False
        mode = self.config.rotation_mode
        rng = __import__("random").Random()
        candidate = pick_next(items, mode, self.current_id, rng)
        if candidate is None:
            self._mark_rotate_attempt()
            if mode in C.FAVORITE_MODES:
                message = "收藏夹还没有壁纸。先在壁纸库里收藏几张吧。"
            elif mode == "category":
                message = "当前分类筛选下还没有可轮播的壁纸。"
            else:
                message = "暂时没有可轮播的壁纸。"
            if manual:
                self.notice.emit(message, "info")
            else:
                self._notify_once("rotate_empty_" + mode, message, "info")
            return False
        # If the current wallpaper was deleted / is stale, refreshing the row is useful.
        try:
            self._apply_wallpaper(candidate)
        except Exception as exc:
            log.exception("rotation failed")
            self.notice.emit("换壁纸失败：" + friendly_error(exc), "error")
            self._mark_rotate_attempt()
            return False
        self._mark_rotate_attempt()
        self.library_changed.emit()
        if manual:
            self.notice.emit(f"已换上《{candidate.title}》。", "success")
        return True

    # ------------------------------------------------------------- fetch jobs
    def _ingest_prepared(
        self,
        prepared: jobs.PreparedFetch,
        *,
        set_now: bool,
        favorite: bool = False,
    ) -> tuple[Wallpaper, list[Wallpaper]]:
        wp = self.repo.add_downloaded(
            prepared.item,
            prepared.image,
            prepared.detail,
            favorite=favorite,
        )
        if prepared.detail:
            self.db.upsert_tags(prepared.detail.get("tags") or [])
        if set_now:
            self._apply_wallpaper(wp)
        removed = self.repo.enforce_limit(self.config.max_normal, self.current_id)
        self.library_changed.emit()
        if set_now:
            self.current_changed.emit()
        return wp, removed

    def _start_auto_fetch(self, *, manual: bool) -> None:
        if self._busy:
            if manual:
                self.notice.emit("正在忙呢，等这次下载完成再来。", "info")
            return
        config = self.config.copy()
        tag_map = self.db.tag_id_map()
        seen_ids = self.db.seen_ids()
        self._set_busy(True, "正在抓取新壁纸…")

        def job() -> jobs.PreparedFetch | None:
            return jobs.fetch_new_wallpaper(self.client, config, tag_map, seen_ids, self.repo.tmp_dir)

        def done(prepared: jobs.PreparedFetch | None) -> None:
            try:
                if self._closing:
                    return
                now = self._now()
                if prepared is None:
                    message = "当前筛选下没有可抓的新壁纸了，可以放宽筛选或换换标签。"
                    if manual:
                        self.notice.emit(message, "info")
                    else:
                        self._notify_once("fetch_empty", message, "info")
                else:
                    try:
                        wp, removed = self._ingest_prepared(prepared, set_now=False, favorite=False)
                        if manual:
                            extra = f"，按上限清理了 {len(removed)} 张旧图" if removed else ""
                            self.notice.emit(f"已抓取《{wp.title}》入仓{extra}。", "success")
                    except Exception as exc:
                        log.exception("ingest failed")
                        self.notice.emit("壁纸入库失败：" + friendly_error(exc), "error")
                self._mark_fetch_attempt(now)
                self._notified.discard("fetch_empty")
            finally:
                self._set_busy(False)

        def fail(error: BaseException) -> None:
            try:
                if self._closing:
                    return
                self._mark_fetch_attempt()
                message = "抓取新壁纸失败：" + friendly_error(error)
                if manual:
                    self.notice.emit(message, "error")
                else:
                    self._notify_once("fetch_error", message, "error")
                log.warning("auto fetch failed: %s", friendly_error(error))
            finally:
                self._set_busy(False)

        self.runner.submit(self._task_key("fetch"), job, done, fail)

    def _start_fresh_rotate(self, *, manual: bool) -> None:
        """Fetch a brand-new candidate, download it and set it as wallpaper."""
        if self._busy:
            if manual:
                self.notice.emit("正在忙呢，等这次下载完成再来。", "info")
            return
        config = self.config.copy()
        tag_map = self.db.tag_id_map()
        seen_ids = self.db.seen_ids()
        self._set_busy(True, "正在抓取并更换壁纸…")

        def job() -> jobs.PreparedFetch | None:
            return jobs.fetch_new_wallpaper(self.client, config, tag_map, seen_ids, self.repo.tmp_dir)

        def done(prepared: jobs.PreparedFetch | None) -> None:
            try:
                if self._closing:
                    return
                now = self._now()
                self._mark_fetch_attempt(now)
                self._mark_rotate_attempt(now)
                if prepared is None:
                    message = "当前筛选下没有可抓的新壁纸了，先换一张仓库里的。"
                    if manual:
                        self.notice.emit(message, "info")
                    else:
                        self._notify_once("fresh_empty", message, "info")
                    self._fallback_local_rotation()
                    return
                try:
                    wp, removed = self._ingest_prepared(prepared, set_now=True, favorite=False)
                    if manual:
                        extra = f"，按上限清理了 {len(removed)} 张旧图" if removed else ""
                        self.notice.emit(f"已换上《{wp.title}》{extra}。", "success")
                except Exception as exc:
                    log.exception("fresh ingest failed")
                    self.notice.emit("抓图或设置壁纸失败：" + friendly_error(exc), "error")
                    self._fallback_local_rotation()
            finally:
                self._set_busy(False)

        def fail(error: BaseException) -> None:
            try:
                if self._closing:
                    return
                self._mark_fetch_attempt()
                self._mark_rotate_attempt()
                message = "抓取新壁纸失败：" + friendly_error(error)
                if manual:
                    self.notice.emit(message, "error")
                else:
                    self._notify_once("fresh_error", message, "error")
                log.warning("fresh rotate failed: %s", friendly_error(error))
                self._fallback_local_rotation()
            finally:
                self._set_busy(False)

        self.runner.submit(self._task_key("fresh_rotate"), job, done, fail)

    def _fallback_local_rotation(self) -> None:
        """If a fresh fetch failed, still give the user a different local image."""
        items = self.available_wallpapers()
        if not items:
            return
        candidate = pick_next(items, self.config.rotation_mode, self.current_id)
        if candidate is None:
            candidate = pick_next(items, "random", self.current_id)
        if candidate is None or candidate.id == self.current_id:
            return
        try:
            self._apply_wallpaper(candidate)
            self.library_changed.emit()
        except Exception:
            log.exception("fallback local rotation failed")

    # ---------------------------------------------------------- public actions
    def manual_next(self) -> None:
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再来。", "info")
            return
        if self.config.rotation_mode == "fresh":
            unseen = self._newest_unseen()
            if unseen is not None:
                if self._set_specific_current(unseen):
                    self.current_changed.emit()
                return
            self._start_fresh_rotate(manual=True)
            return
        self._auto_rotate_once(manual=True)

    def manual_fetch(self) -> None:
        self._start_auto_fetch(manual=True)

    def manual_first_wallpaper(self) -> None:
        """Empty-state CTA: fetch one and put it on the desktop regardless of mode."""
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再来。", "info")
            return
        if self.current is None and self.db.count_all() == 0:
            self._start_fresh_rotate(manual=True)
            return
        self.manual_next()

    def manual_set(self, wallpaper_id: str) -> None:
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再换。", "info")
            return
        self._set_specific_current(wallpaper_id)

    def dislike_current(self) -> bool:
        """Hide the current wallpaper and advance straight to the next one.

        "Dislike" is a real delete, not just a skip: the file and library row
        are removed, and for Wallhaven images the id stays in seen history so
        a fresh fetch won't immediately download it again. We ask the existing
        rotation rules for the next candidate after removing the disliked one;
        in fresh mode that means the newest unseen local image, or one new
        download when the local pool has no unseen image left.
        """
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再来。", "info")
            return False
        current = self.current
        if current is None:
            self.notice.emit("当前没有可以拉黑的壁纸。", "info")
            return False
        current_id = current.id
        title = current.title
        try:
            self.repo.delete(current_id)
        except Exception as exc:
            self.notice.emit("拉黑删除失败：" + friendly_error(exc), "error")
            return False

        mode = self.config.rotation_mode
        if mode == "fresh":
            candidate = self._newest_unseen()
            if candidate is not None and self._set_specific_current(candidate):
                self._mark_rotate_attempt()
                self.notice.emit(f"已把《{title}》请出图库，换到下一张《{candidate.title}》。", "success")
                return True
        elif self._auto_rotate_once(manual=False):
            self._mark_rotate_attempt()
            nxt = self.current
            suffix = f"《{nxt.title}》" if nxt is not None else ""
            self.notice.emit(f"已把《{title}》请出图库，换到下一张{suffix}。", "success")
            return True

        # The disliked row is already gone. Never leave current_id pointing at
        # a deleted wallpaper; clear it, tell the bridge, then try to fetch.
        self.current_id = None
        self.db.delete_meta("current_id")
        self.current_changed.emit()
        self.library_changed.emit()
        if mode == "fresh":
            self.notice.emit(f"已把《{title}》请出图库，正在换下一张…", "info")
            self._start_fresh_rotate(manual=True)
        else:
            self.notice.emit(f"已把《{title}》请出图库，暂时没有下一张了。", "info")
        return True

    def _collect_local_paths(self, paths: list[Path | str]) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()
        for raw in paths:
            p = Path(raw).expanduser()
            if p.is_file():
                candidates = [p]
            elif p.is_dir():
                try:
                    candidates = [
                        child
                        for child in sorted(p.iterdir())
                        if child.is_file() and child.suffix.lower() in jobs.LOCAL_IMAGE_SUFFIXES
                    ]
                except OSError:
                    continue
            else:
                continue
            for child in candidates:
                try:
                    key = str(child.resolve()).lower()
                except OSError:
                    key = str(child).lower()
                if key in seen:
                    continue
                seen.add(key)
                files.append(child)
                if len(files) >= 200:
                    return files
        return files

    def import_local_files(self, paths: list[Path | str]) -> None:
        """Add user-provided local images to the library and rotation.

        Originals are copied (never moved or changed); local items carry no
        Wallhaven tags, don't count toward the normal cap and are never
        auto-evicted. Existing Wallhaven rows/tags are left untouched.
        """
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再导入图片。", "info")
            return
        files = self._collect_local_paths(paths)
        if not files:
            self.notice.emit("没有找到可导入的图片（支持 JPG / PNG / WebP / BMP / GIF / TIFF）。", "info")
            return
        self._set_busy(True, f"正在导入 {len(files)} 张本地图片…")
        tmp_dir = self.repo.tmp_dir

        def job() -> dict[str, Any]:
            prepared: list[jobs.LocalPrepared] = []
            errors: list[tuple[str, str]] = []
            for source in files:
                try:
                    prepared.append(jobs.prepare_local_image(source, tmp_dir))
                except Exception as exc:
                    errors.append((source.name, friendly_error(exc)))
            return {"prepared": prepared, "errors": errors}

        def done(result: dict[str, Any]) -> None:
            try:
                if self._closing:
                    return
                added = 0
                skipped = 0
                errors = list(result.get("errors") or [])
                for prepared in result.get("prepared") or []:
                    try:
                        _wp, created = self.repo.add_local(prepared)
                        if created:
                            added += 1
                        else:
                            skipped += 1
                    except Exception as exc:
                        errors.append((Path(prepared.source).name, friendly_error(exc)))
                        try:
                            prepared.image.path.unlink(missing_ok=True)
                        except OSError:
                            pass
                for name, message in errors:
                    log.warning("local import skipped %s: %s", name, message)
                if added:
                    self.library_changed.emit()
                    msg = f"已导入 {added} 张本地图片"
                    if skipped:
                        msg += f"（{skipped} 张已在库里）"
                    if errors:
                        msg += f"，{len(errors)} 个文件没导入"
                    self.notice.emit(
                        msg + "。本地图片没有 Wallhaven 标签，不占普通库上限、不会被自动清理。",
                        "success",
                    )
                elif skipped and not errors:
                    self.notice.emit(f"这 {skipped} 张图已经在仓库里了，没有重复导入。", "info")
                else:
                    detail = errors[0][1] if errors else "没有可导入的图片。"
                    self.notice.emit("本地图片没导入：" + detail, "error")
            except Exception as exc:
                log.exception("local import callback failed")
                self.notice.emit("本地图片导入失败：" + friendly_error(exc), "error")
            finally:
                self._set_busy(False)

        def fail(error: BaseException) -> None:
            try:
                log.exception("local import job failed", exc_info=error)
                self.notice.emit("本地图片导入失败：" + friendly_error(error), "error")
            finally:
                self._set_busy(False)

        self.runner.submit(self._task_key("local_import"), job, done, fail)

    def toggle_favorite(self, wallpaper_id: str) -> bool | None:
        try:
            new_value = self.repo.toggle_favorite(wallpaper_id)
        except KeyError:
            return None
        self.library_changed.emit()
        if self.current_id == wallpaper_id:
            self.current_changed.emit()
        return new_value

    def delete_wallpaper(self, wallpaper_id: str) -> bool:
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再删。", "info")
            return False
        wp = self.db.get(wallpaper_id)
        if wp is None:
            return False
        try:
            self.repo.delete(wallpaper_id)
        except Exception as exc:
            self.notice.emit("删除失败：" + friendly_error(exc), "error")
            return False
        was_current = self.current_id == wallpaper_id
        if was_current:
            self.current_id = None
            self.db.delete_meta("current_id")
        self.library_changed.emit()
        if was_current:
            self.current_changed.emit()
        return True

    def trim_to_limit(self) -> list[Wallpaper]:
        removed = self.repo.enforce_limit(self.config.max_normal, self.current_id)
        if removed:
            self.library_changed.emit()
        return removed

    # ----------------------------------------------------------- discovery/UI
    def search_discovery_async(
        self,
        page: int,
        on_done: Callable[[DiscoveryResult], None],
        on_error: Callable[[BaseException], None],
    ) -> None:
        config = self.config.copy()
        tag_map = self.db.tag_id_map()

        def job() -> DiscoveryResult:
            return jobs.search_page(self.client, config, tag_map, page)

        self.runner.submit(self._task_key("discover"), job, on_done, on_error)

    def load_detail_async(
        self,
        wallpaper_id: str,
        on_done: Callable[[dict[str, Any]], None],
        on_error: Callable[[BaseException], None],
    ) -> None:
        def job() -> dict[str, Any]:
            return jobs.fetch_detail(self.client, wallpaper_id)

        def done(detail: dict[str, Any]) -> None:
            tags = detail.get("tags")
            if isinstance(tags, list):
                self.db.upsert_tags([t for t in tags if isinstance(t, dict)])
            existing = self.db.get(wallpaper_id)
            if existing is not None:
                self.repo.attach_detail(wallpaper_id, detail)
                self.library_changed.emit()
            on_done(detail)

        self.runner.submit(self._task_key("detail"), job, done, on_error)

    def import_discovery_item(
        self,
        item: dict[str, Any],
        *,
        detail: dict[str, Any] | None = None,
        set_now: bool = False,
        favorite: bool = False,
        on_done: Callable[[Wallpaper | None], None] | None = None,
    ) -> None:
        """Download + add one search result, optionally set it / favorite it."""
        wallpaper_id = str(item.get("id") or "").strip()
        if not wallpaper_id:
            return
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再来。", "info")
            if on_done:
                on_done(None)
            return

        existing = self.db.get(wallpaper_id)
        if existing is not None:
            changed = False
            if favorite and not existing.favorite:
                self.db.set_favorite(wallpaper_id, True)
                changed = True
            if set_now:
                self._set_specific_current(existing)
            if changed:
                self.library_changed.emit()
                if self.current_id == wallpaper_id:
                    self.current_changed.emit()
            if on_done:
                on_done(self.db.get(wallpaper_id))
            return

        snapshot = self.config.copy()
        tmp_dir = self.repo.tmp_dir
        self._set_busy(True, "正在下载并入库…")

        def job() -> jobs.DownloadPrepared:
            return jobs.download_specific(self.client, item, tmp_dir, detail)

        def done(prepared: jobs.DownloadPrepared) -> None:
            try:
                if self._closing:
                    return
                wp = self.repo.add_downloaded(
                    prepared.item,
                    prepared.image,
                    prepared.detail,
                    favorite=favorite,
                )
                self.db.upsert_tags((prepared.detail or {}).get("tags") or [])
                if set_now:
                    try:
                        self._apply_wallpaper(wp)
                        self._mark_rotate_attempt()
                    except Exception as exc:
                        log.exception("set after discovery add failed")
                        self.notice.emit("壁纸入库了，但设置桌面失败：" + friendly_error(exc), "error")
                removed = self.repo.enforce_limit(snapshot.max_normal, self.current_id)
                self.library_changed.emit()
                if set_now:
                    self.current_changed.emit()
                labels = []
                if set_now:
                    labels.append("已设为壁纸")
                if favorite:
                    labels.append("已收藏")
                if not labels:
                    labels.append("已加入仓库")
                extra = f"，按上限清理了 {len(removed)} 张旧图" if removed else ""
                self.notice.emit("《" + wp.title + "》" + "，".join(labels) + extra + "。", "success")
                if on_done:
                    on_done(wp)
            except Exception as exc:
                log.exception("direct import failed")
                self.notice.emit("下载入库失败：" + friendly_error(exc), "error")
                if on_done:
                    on_done(None)
            finally:
                self._set_busy(False)

        def fail(error: BaseException) -> None:
            try:
                if self._closing:
                    return
                self.notice.emit("下载失败：" + friendly_error(error), "error")
                if on_done:
                    on_done(None)
            finally:
                self._set_busy(False)

        self.runner.submit(self._task_key("import"), job, done, fail)

    # ------------------------------------------------------------- configuration
    def apply_config(self, new_config: Config, *, reset_schedule: bool = True) -> None:
        new_config.normalize()
        if Path(new_config.repo_dir).expanduser().resolve() != self.repo.repo_dir:
            raise ServiceError("仓库目录请通过“更改目录”来迁移，避免旧文件找不到。")
        self.config = new_config
        save_config(self.config, self.data_dir)
        if reset_schedule:
            self._notified.clear()
            self._reset_schedule(immediate_if_empty=True)
        self.config_changed.emit()

    def apply_schedule_config(
        self, new_config: Config, *, reset_schedule: bool = True
    ) -> None:
        """Persist scheduling-only changes with a light signal.

        Interval selectors, auto switches, the equal-interval lock and rotation
        mode changes do not affect filters/library/background/theme, so they
        must not trigger the expensive full config_changed refresh chain.
        """
        new_config.normalize()
        if Path(new_config.repo_dir).expanduser().resolve() != self.repo.repo_dir:
            raise ServiceError("仓库目录请通过“更改目录”来迁移，避免旧文件找不到。")
        self.config = new_config
        save_config(self.config, self.data_dir)
        if reset_schedule:
            self._notified.clear()
            self._reset_schedule(immediate_if_empty=True)
        self.schedule_changed.emit()

    def set_autostart(self, enabled: bool) -> bool:
        try:
            win_utils.set_autostart(enabled)
        except OSError as exc:
            self.notice.emit("修改开机自启失败：" + friendly_error(exc), "error")
            return False
        cfg = self.config.copy()
        cfg.launch_at_login = enabled
        try:
            self.apply_config(cfg, reset_schedule=False)
        except Exception as exc:
            self.notice.emit("保存开机自启设置失败：" + friendly_error(exc), "error")
            return False
        return True

    def change_repo_dir(self, new_dir: Path | str) -> None:
        if self._busy:
            self.notice.emit("正在忙呢，等这次操作完成再迁移仓库。", "info")
            return
        target = Path(new_dir).expanduser().resolve()
        if target == self.repo.repo_dir:
            return
        self._set_busy(True, "正在迁移仓库…")
        key = self._task_key("repo_move")

        def job() -> dict[str, Any]:
            return self.repo.move_repository(target)

        def done(result: dict[str, Any]) -> None:
            try:
                if self._closing:
                    return
                cfg = self.config.copy()
                cfg.repo_dir = result["repo_dir"]
                self.config = cfg
                save_config(self.config, self.data_dir)
                self.config_changed.emit()
                self.library_changed.emit()
                self.notice.emit(f"仓库已迁移到 {cfg.repo_dir}，共移动 {result['moved']} 张壁纸。", "success")
            except Exception as exc:
                log.exception("repo path save failed")
                self.notice.emit("文件迁移了，但保存设置失败：" + friendly_error(exc), "error")
            finally:
                self._set_busy(False)

        def fail(error: BaseException) -> None:
            try:
                if self._closing:
                    return
                self.notice.emit("迁移仓库失败：" + friendly_error(error), "error")
            finally:
                self._set_busy(False)

        self.runner.submit(key, job, done, fail)

    def reset_seen(self) -> int:
        count = self.db.clear_seen(keep_library=True)
        self.notice.emit(f"已重置抓取历史，清掉了 {count} 条‘看过’记录。", "success")
        return count

    # ----------------------------------------------------------------- API key
    def _store_api_key(self, key: str) -> None:
        key = (key or "").strip()
        self.secret_store.save(key)
        self.api_key = key
        self.client.api_key = key
        self.api_key_changed.emit(bool(key))

    def validate_and_save_api_key(
        self,
        key: str,
        on_done: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        cleaned = (key or "").strip()
        if not cleaned:
            self.notice.emit("先把 API 密钥填进来。", "info")
            if on_error:
                on_error(ServiceError("empty key"))
            return

        def job() -> dict[str, Any]:
            client = WallhavenClient(api_key=cleaned, min_interval=0.0)
            return client.account_settings()

        def done(settings: dict[str, Any]) -> None:
            self._store_api_key(cleaned)
            self.notice.emit("API 密钥验证通过，已用 Windows DPAPI 加密保存。", "success")
            if on_done:
                on_done(settings)

        def fail(error: BaseException) -> None:
            if on_error:
                on_error(error)

        self.runner.submit(self._task_key("validate_key"), job, done, fail)

    def clear_api_key(self) -> bool:
        if "nsfw" in self.config.purity:
            self.notice.emit("先把筛选里的「仅限成人」关掉，再清除 API 密钥。", "error")
            return False
        self.secret_store.clear()
        self.api_key = ""
        self.client.api_key = ""
        self.api_key_changed.emit(False)
        self.notice.emit("已清除 API 密钥。", "success")
        return True

    # ------------------------------------------------------------- account sync
    def sync_account_async(
        self,
        on_done: Callable[[dict[str, Any]], None],
        on_error: Callable[[BaseException], None],
    ) -> None:
        if not self.api_key:
            self.notice.emit("先在设置里填好 API 密钥，再同步账号筛选。", "info")
            on_error(UnauthorizedError("没有 API 密钥"))
            return

        def job() -> dict[str, Any]:
            return jobs.sync_account_settings(self.client)

        self.runner.submit(self._task_key("account_sync"), job, on_done, on_error)

    def apply_account_settings(self, data: dict[str, Any]) -> str:
        """Merge account browsing defaults into local config, return a short summary."""
        cfg = self.config.copy()
        cats = [c for c in (data.get("categories") or []) if c in C.CATEGORIES]
        purs = [p for p in (data.get("purity") or []) if p in C.PURITIES]
        if cats:
            cfg.categories = cats
        if purs:
            if "nsfw" in purs and not self.api_key:
                purs = [p for p in purs if p != "nsfw"]
            if purs:
                cfg.purity = purs
        top = data.get("toplist_range")
        if top in {v for v, _ in C.TOP_RANGE_OPTIONS}:
            cfg.top_range = top
        blacklist = normalize_tags([str(t) for t in (data.get("tag_blacklist") or []) if str(t).strip()])
        if blacklist:
            cfg.exclude_tags = normalize_tags(cfg.exclude_tags + blacklist)
        self.apply_config(cfg)
        summary = "已同步账号的分类、内容尺度和标签黑名单；分辨率、比例与排序保留本地设置。"
        self.notice.emit(summary, "success")
        return summary

    # ------------------------------------------------------------- lifecycle
    def shutdown(self) -> None:
        self._closing = True
        self.stop_scheduler()
        self.runner.shutdown()
        self.db.close()
