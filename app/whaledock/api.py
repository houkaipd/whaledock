"""Wallhaven API v1 client with polite throttling and friendly errors."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import requests

from . import constants as C


class WallhavenError(RuntimeError):
    """Base error with a message safe to show in the UI."""


class NetworkError(WallhavenError):
    pass


class UnauthorizedError(WallhavenError):
    pass


class RateLimitError(WallhavenError):
    def __init__(self, retry_after: int = 65, message: str | None = None):
        self.retry_after = int(retry_after)
        super().__init__(message or f"Wallhaven 限速了，请约 {self.retry_after} 秒后再试。")


class ApiResponseError(WallhavenError):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class WallhavenClient:
    """Small synchronous client.

    All JSON endpoints are throttled through one lock to stay under the
    documented 45 requests/minute limit. UIs call it from background workers.
    """

    def __init__(
        self,
        api_key: str = "",
        min_interval: float = 1.4,
        timeout: float = 25.0,
        *,
        base_url: str = C.API_BASE,
    ):
        self.api_key = api_key
        self.min_interval = min_interval
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")
        self._lock = threading.Lock()
        self._last_request = 0.0

    # ------------------------------------------------------------- plumbing
    def _headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": C.USER_AGENT,
            "Accept": "application/json",
            "Referer": C.SITE_BASE + "/",
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _throttle(self) -> None:
        if self.min_interval <= 0:
            return
        with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self.base_url + "/" + path.lstrip("/")
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        self._throttle()
        try:
            response = requests.get(
                url,
                params=clean,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.Timeout as exc:
            raise NetworkError("连接 Wallhaven 超时了，稍后再试试。") from exc
        except requests.RequestException as exc:
            raise NetworkError("连不上 Wallhaven，检查一下网络或代理。") from exc

        if response.status_code == 429:
            retry_after = 65
            try:
                retry_after = int(float(response.headers.get("Retry-After", "65")))
            except (TypeError, ValueError):
                pass
            raise RateLimitError(retry_after=max(10, retry_after))
        if response.status_code == 401:
            raise UnauthorizedError("API 密钥无效，或这个账号没有该内容的访问权限。")
        if response.status_code >= 400:
            detail = ""
            try:
                payload = response.json()
                detail = str(payload.get("message") or payload.get("error") or "")
            except ValueError:
                pass
            if response.status_code == 403:
                detail = detail or "Wallhaven 暂时拒绝了这次请求（可能是 Cloudflare 校验）。"
            raise ApiResponseError(
                response.status_code,
                f"Wallhaven 返回 {response.status_code}" + (f"：{detail}" if detail else "。"),
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise NetworkError("Wallhaven 返回了看不懂的内容，稍后再试。") from exc
        if not isinstance(payload, dict):
            raise NetworkError("Wallhaven 返回格式异常。")
        return payload

    # ------------------------------------------------------------ API calls
    def search(self, params: dict[str, Any], page: int = 1, seed: str | None = None) -> dict[str, Any]:
        """Return the whole search payload (data + meta)."""
        request_params = dict(params)
        request_params["page"] = max(1, int(page))
        if seed:
            request_params["seed"] = seed
        payload = self._get_json("search", request_params)
        if "data" not in payload or "meta" not in payload:
            raise NetworkError("Wallhaven 搜索返回格式异常。")
        return payload

    def wallpaper(self, wallpaper_id: str) -> dict[str, Any]:
        payload = self._get_json(f"w/{wallpaper_id}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise NetworkError("Wallhaven 壁纸详情格式异常。")
        return data

    def account_settings(self) -> dict[str, Any]:
        if not self.api_key:
            raise UnauthorizedError("先在设置里填写 Wallhaven API 密钥。")
        payload = self._get_json("settings")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise NetworkError("Wallhaven 账号设置格式异常。")
        return data

    def validate_api_key(self, key: str | None = None) -> bool:
        old = self.api_key
        if key is not None:
            self.api_key = key.strip()
        try:
            self.account_settings()
            return True
        finally:
            if key is not None:
                self.api_key = old

    # -------------------------------------------------------------- download
    def download_to(self, url: str, destination: Path, max_bytes: int = 80 * 1024 * 1024) -> dict[str, Any]:
        """Stream an image to *destination*; caller owns validation/cleanup."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        headers = {
            "User-Agent": C.USER_AGENT,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Referer": C.SITE_BASE + "/",
        }
        try:
            with requests.get(
                url, headers=headers, timeout=(15, 90), stream=True, allow_redirects=True
            ) as response:
                if response.status_code == 429:
                    raise RateLimitError(65)
                if response.status_code >= 400:
                    raise ApiResponseError(
                        response.status_code, f"图片下载失败（HTTP {response.status_code}）。"
                    )
                content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if content_type and not content_type.startswith("image/"):
                    raise NetworkError("下载地址返回的不是图片，可能被 Wallhaven 拦截了。")
                expected = response.headers.get("Content-Length")
                expected_bytes = int(expected) if expected and expected.isdigit() else 0
                if expected_bytes > max_bytes:
                    raise NetworkError("这张原图太大，超过了 80 MB 的安全上限。")
                total = 0
                with open(destination, "wb") as fh:
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > max_bytes:
                            raise NetworkError("这张原图太大，超过了 80 MB 的安全上限。")
                        fh.write(chunk)
                    fh.flush()
                    import os

                    os.fsync(fh.fileno())
                return {
                    "bytes": total,
                    "content_type": content_type or "image/jpeg",
                    "expected_bytes": expected_bytes,
                }
        except (RateLimitError, ApiResponseError, NetworkError):
            raise
        except requests.Timeout as exc:
            raise NetworkError("下载原图超时了，晚点再试。") from exc
        except requests.RequestException as exc:
            raise NetworkError("原图下载失败，可能是网络波动。") from exc
