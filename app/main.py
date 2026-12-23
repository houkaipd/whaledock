"""WhaleDock entry point."""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import sys
import ctypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from whaledock import constants as C
from whaledock.resources import app_icon
from whaledock.service import AppService, friendly_error
from whaledock.ui.main_window import MainWindow
from whaledock.ui.theme import apply_theme

log = logging.getLogger("whaledock")


def _configure_logging() -> None:
    directory = C.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = []
    try:
        handler = RotatingFileHandler(
            directory / "whaledock.log", maxBytes=1_500_000, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(handler)
    except OSError:
        pass
    if not getattr(sys, "frozen", False) and sys.stderr is not None:
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        handlers.append(console)
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)


def _instance_name(data_dir: Path) -> str:
    key = hashlib.sha1(str(data_dir.resolve()).encode("utf-8")).hexdigest()[:12]
    return f"WhaleDock-{key}"


def _show_running_instance_notice() -> None:
    QMessageBox.information(
        None,
        C.APP_TITLE,
        "检测到鲸坞已经在运行，但没有回应新版的握手——多半是旧版还用管理员权限开着。\n\n"
        "请右键 Windows 任务栏通知区域的鲸坞托盘图标 →「退出鲸坞」，"
        "等它完全退出后，再双击桌面上的「鲸坞」快捷方式。\n\n"
        "新版不需要管理员权限，直接双击就行。",
    )


def _show_version_mismatch_notice(version: str) -> None:
    QMessageBox.information(
        None,
        C.APP_TITLE,
        f"检测到旧版鲸坞 {version} 正在运行，而新版是 {C.APP_VERSION}。\n\n"
        "请右键 Windows 任务栏通知区域的鲸坞托盘图标 →「退出鲸坞」，"
        "等它完全退出后，再双击桌面上的「鲸坞」快捷方式打开新版。",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--minimized", action="store_true", help="启动后直接缩到系统托盘")
    parser.add_argument("--data-dir", default=None, help="覆盖数据目录（开发/测试用）")
    parser.add_argument("--no-single-instance", action="store_true", help=argparse.SUPPRESS)
    args, _unknown = parser.parse_known_args(argv if argv is not None else sys.argv[1:])
    if args.data_dir:
        os.environ["WHALEDOCK_DATA_DIR"] = str(Path(args.data_dir).expanduser())

    try:
        _configure_logging()
    except Exception:
        # The app may still work with an unwritable log folder; keep going.
        logging.basicConfig(level=logging.INFO)

    app = QApplication(sys.argv[:1])
    app.setApplicationName(C.APP_NAME)
    app.setApplicationDisplayName(C.APP_TITLE)
    app.setOrganizationName(C.APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    apply_theme(app)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WhaleDock.Desktop.1")
    except Exception:
        pass

    data_dir = C.data_dir()
    server: QLocalServer | None = None
    window: MainWindow | None = None

    if not args.no_single_instance:
        name = _instance_name(data_dir)
        probe = QLocalSocket()
        probe.connectToServer(name)
        if probe.waitForConnected(350):
            # Versioned handshake: 1.1's server replies with its version before
            # the client asks to show the window. A 1.0 server never replies
            # (its payload handling only recognises "show"), so we can warn
            # the user to quit that elevated legacy instance instead of
            # silently waking the old UI.
            probe.write(b"hello\n")
            probe.flush()
            greeting = b""
            if probe.waitForReadyRead(500):
                greeting = bytes(probe.readAll())
            if b"WhaleDock/" in greeting:
                running_version = (
                    greeting.decode("ascii", errors="ignore").split("WhaleDock/", 1)[1].split()
                )
                running_version = running_version[0] if running_version else "unknown"
                if running_version != C.APP_VERSION:
                    probe.disconnectFromServer()
                    _show_version_mismatch_notice(running_version)
                    return 0
                # A normal second launch should reveal the existing window; an
                # autostart invocation with --minimized only wakes the backend.
                probe.write(b"wake" if args.minimized else b"show")
                probe.flush()
                probe.waitForBytesWritten(350)
                probe.disconnectFromServer()
                return 0
            probe.disconnectFromServer()
            _show_running_instance_notice()
            return 0
        server = QLocalServer()
        if not server.listen(name):
            QLocalServer.removeServer(name)
            if not server.listen(name):
                log.warning("could not claim single-instance server: %s", server.errorString())
                _show_running_instance_notice()
                return 0

    try:
        service = AppService(data_dir)
    except Exception as exc:
        log.exception("startup failed")
        extra = ""
        if isinstance(exc, PermissionError) or "unable to open database" in str(exc).lower():
            extra = (
                "\n\n鲸坞当前像是被沙箱或低权限环境启动了，所以写不了自己的本地数据目录。"
                "请退出受限终端/沙箱，改从桌面「鲸坞」快捷方式启动，或在 Windows 资源管理器里双击 "
                f"{sys.executable}。"
            )
        QMessageBox.critical(
            None,
            C.APP_TITLE,
            "鲸坞启动失败。\n\n" + friendly_error(exc) + f"\n\n数据目录：{data_dir}" + extra,
        )
        return 1

    window = MainWindow(service)

    def on_new_connection() -> None:
        if server is None or window is None:
            return
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            if connection is None:
                continue
            connection.waitForReadyRead(250)
            payload = bytes(connection.readAll())
            if payload.startswith(b"hello"):
                connection.write(f"WhaleDock/{C.APP_VERSION}\n".encode("ascii"))
                connection.flush()
                if connection.waitForReadyRead(400):
                    followup = bytes(connection.readAll())
                    if b"show" in followup:
                        QTimer.singleShot(0, window.show_from_tray)
                connection.disconnectFromServer()
                continue
            # Compatible with a 1.0 client (or a plain wake payload).
            if b"show" in payload:
                QTimer.singleShot(0, window.show_from_tray)
            connection.disconnectFromServer()

    if server is not None:
        server.newConnection.connect(on_new_connection)

    def cleanup() -> None:
        try:
            if server is not None:
                server.close()
        except Exception:
            pass
        try:
            service.shutdown()
        except Exception:
            pass

    app.aboutToQuit.connect(cleanup)
    service.start_scheduler()

    if not args.minimized:
        window.show()
        QTimer.singleShot(80, window.raise_)
    else:
        # Keep the tray icon present and the scheduler running silently.
        log.info("started minimized")

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
