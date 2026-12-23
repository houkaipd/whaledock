"""Small, dependency-free Windows integration helpers.

Only the parts WhaleDock actually needs: set the desktop wallpaper, protect an
optional API key with Windows DPAPI, and the current-user autostart entry.
"""

from __future__ import annotations

import base64
import ctypes
import os
import sys
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Any

APP_NAME = "WhaleDock"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
DESKTOP_KEY_PATH = r"Control Panel\Desktop"

SPI_SETDESKWALLPAPER = 0x0014
SPI_GETDESKWALLPAPER = 0x0073
SPIF_UPDATEINIFILE = 0x0001
SPIF_SENDCHANGE = 0x0002
CRYPTPROTECT_UI_FORBIDDEN = 0x1

WALLPAPER_STYLE_REGISTRY = {
    # Windows registry values: (WallpaperStyle, TileWallpaper)
    "fit": ("6", "0"),      # Fit: scale to show the whole image
    "center": ("0", "0"),   # Center at original size
    "tile": ("0", "1"),     # Repeat at original size
}


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _blob_from_bytes(data: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(
        len(data),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )
    return blob, buffer


def _dpapi_libraries() -> tuple[Any, Any]:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    return crypt32, kernel32


def protect_secret(plain_text: str) -> bytes:
    """Encrypt text for the current Windows user (DPAPI)."""
    if not plain_text:
        return b""
    crypt32, kernel32 = _dpapi_libraries()
    in_blob, _keepalive = _blob_from_bytes(plain_text.encode("utf-8"))
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "WhaleDock Wallhaven API Key",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def unprotect_secret(cipher: bytes) -> str:
    """Decrypt a DPAPI blob created by protect_secret for this Windows user."""
    if not cipher:
        return ""
    crypt32, kernel32 = _dpapi_libraries()
    in_blob, _keepalive = _blob_from_bytes(cipher)
    out_blob = _DataBlob()
    description = wintypes.LPWSTR()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        ctypes.byref(description),
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return raw.decode("utf-8", errors="replace")
    finally:
        if description:
            kernel32.LocalFree(ctypes.cast(description, ctypes.c_void_p))
        kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


class SecretStore:
    """Stores the optional API key in a DPAPI-protected file.

    The ciphertext is also base64-wrapped so the file stays harmless ASCII.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> str:
        if not self.path.exists():
            return ""
        try:
            cipher = base64.b64decode(self.path.read_bytes())
            return unprotect_secret(cipher)
        except Exception:
            return ""

    def save(self, plain_text: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not plain_text:
            self.clear()
            return
        cipher = protect_secret(plain_text)
        self.path.write_bytes(base64.b64encode(cipher))

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def has_key(self) -> bool:
        return bool(self.load())


def get_screen_size() -> tuple[int, int]:
    """Return the primary display size in physical pixels.

    Called after QApplication exists, so the process is DPI aware and
    GetSystemMetrics reports the real desktop mode rather than the scaled size.
    """
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except Exception:
        return 0, 0


def resolve_wallpaper_fit(
    fit_mode: str,
    image_size: tuple[int, int] | None,
    screen_size: tuple[int, int] | None,
) -> str:
    """Resolve auto to fit/center/tile; never stretch or crop-to-fill.

    Auto rules:
      * portrait that fits on the screen -> center at original size
      * clearly small landscape (both sides < 75% of screen) -> tile
      * everything else -> fit (show the whole image, no distortion/cropping)
    """
    if fit_mode in {"fit", "center", "tile"}:
        return fit_mode
    if not image_size or not screen_size:
        return "fit"
    iw, ih = int(image_size[0]), int(image_size[1])
    sw, sh = int(screen_size[0]), int(screen_size[1])
    if iw <= 0 or ih <= 0 or sw <= 0 or sh <= 0:
        return "fit"
    if ih > iw and iw <= sw and ih <= sh:
        return "center"
    if iw < sw * 0.75 and ih < sh * 0.75:
        return "tile"
    return "fit"


def _image_dimensions(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:
        return 0, 0


def set_wallpaper(
    path: Path,
    fit_mode: str = "auto",
    image_size: tuple[int, int] | None = None,
) -> str:
    """Set the Windows desktop wallpaper using Fit/Center/Tile (never stretch/fill).

    This is the standard per-user SystemParametersInfo call; no admin rights
    are required. BMP/JPG/PNG are accepted by Windows 10/11.
    Returns the resolved display mode ("fit", "center" or "tile").
    """
    full_path = Path(path).expanduser().resolve()
    if not full_path.is_file():
        raise FileNotFoundError(f"壁纸文件不存在：{full_path}")

    if image_size is None:
        image_size = _image_dimensions(full_path)
    resolved = resolve_wallpaper_fit(fit_mode, image_size, get_screen_size())
    style, tile = WALLPAPER_STYLE_REGISTRY.get(resolved, WALLPAPER_STYLE_REGISTRY["fit"])

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, DESKTOP_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, style)
            winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, tile)
    except OSError:
        # The SPI call below is still worth trying; styling is best-effort.
        pass

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT,
        wintypes.UINT,
        wintypes.LPVOID,
        wintypes.UINT,
    ]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    ok = user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER,
        0,
        ctypes.c_wchar_p(str(full_path)),
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return resolved


def get_wallpaper() -> str:
    """Return the current wallpaper path according to Windows (for diagnostics)."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT,
        wintypes.UINT,
        wintypes.LPVOID,
        wintypes.UINT,
    ]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    buf = ctypes.create_unicode_buffer(32768)
    ok = user32.SystemParametersInfoW(SPI_GETDESKWALLPAPER, len(buf), buf, 0)
    if not ok:
        return ""
    return buf.value


def startup_command() -> str:
    """Command written to the current-user Run key for autostart."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --minimized'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else exe
    entry = Path(sys.argv[0]).resolve()
    return f'"{launcher}" "{entry}" --minimized'


def set_autostart(enabled: bool) -> None:
    """Enable/disable launching WhaleDock at user logon (HKCU only)."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ
        ) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def set_dark_titlebar(hwnd: int) -> None:
    """Ask DWM for a dark window title bar on Windows 10/11 (best effort)."""
    try:
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
        value = ctypes.c_int(1)
        # 20 is DWMWA_USE_IMMERSIVE_DARK_MODE on current Windows 10/11;
        # 19 works on some early Windows 10 builds.
        for attribute in (20, 19):
            result = dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(attribute),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if result == 0:
                return
    except Exception:
        pass


def _set_window_insert_after(hwnd: int, insert_after: int) -> None:
    """Reposition a non-topmost window in the z-order without activating it."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        flags = 0x0002 | 0x0001 | 0x0010 | 0x0200  # NOMOVE | NOSIZE | NOACTIVATE | NOOWNERZORDER
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(insert_after), 0, 0, 0, 0, flags)
    except Exception:
        pass


def send_window_to_bottom(hwnd: int) -> None:
    """Put a non-topmost window at the bottom of the z-order without activating it.

    Used by the desktop bubble so normal application windows cover it while it
    remains above the desktop. The bubble's watchdog calls this again when the
    desktop WorkerW is hidden after Show Desktop.
    """
    _set_window_insert_after(hwnd, 1)  # HWND_BOTTOM


def set_window_topmost(hwnd: int, enabled: bool) -> bool:
    """Temporarily toggle WS_EX_TOPMOST on one of our own windows."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        flags = 0x0002 | 0x0001 | 0x0010 | 0x0200  # NOMOVE | NOSIZE | NOACTIVATE | NOOWNERZORDER
        insert_after = -1 if enabled else -2  # HWND_TOPMOST / HWND_NOTOPMOST
        return bool(user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(insert_after), 0, 0, 0, 0, flags))
    except Exception:
        return False


def is_window_topmost(hwnd: int) -> bool:
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        return bool(user32.GetWindowLongPtrW(wintypes.HWND(hwnd), -20) & 0x00000008)
    except Exception:
        return False


def is_window_visible(hwnd: int) -> bool:
    try:
        return bool(ctypes.WinDLL("user32", use_last_error=True).IsWindowVisible(wintypes.HWND(hwnd)))
    except Exception:
        return False


def desktop_window_at(x: int, y: int) -> int:
    """Return the desktop root window covering screen point (x, y), or 0.

    Windows' Show Desktop raises a visible WorkerW (or Progman) above ordinary
    non-topmost windows instead of minimizing every window on all builds. This
    lets the bubble recognize that state without guessing from window styles.
    """
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if not hwnd:
            return 0
        root = user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
        name = ctypes.create_unicode_buffer(128)
        if not user32.GetClassNameW(root, name, len(name)):
            return 0
        return int(root) if name.value in {"WorkerW", "Progman"} else 0
    except Exception:
        return 0


def foreground_root_window() -> int:
    """Return the root top-level window that currently owns the foreground."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return 0
        root = user32.GetAncestor(wintypes.HWND(hwnd), 2) or hwnd  # GA_ROOT
        return int(root)
    except Exception:
        return 0


def window_class_name(hwnd: int) -> str:
    try:
        if not hwnd:
            return ""
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(wintypes.HWND(hwnd), name, len(name))
        return name.value
    except Exception:
        return ""
