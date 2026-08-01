from __future__ import annotations

import ctypes
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from types import ModuleType
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

from legacy_app.logging_config import setup_logging
from legacy_app.main import app, queue_manager, shutdown_app_runtime


APP_NAME = "南信大选课助手"
APP_ID = "xsxk-nuist"
WEBVIEW2_APP_ID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
MUTEX_NAME = "Local\\xsxk-nuist-desktop"

logger = logging.getLogger("xsxk.desktop")


def app_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent


def desktop_log_path(environ: Optional[dict[str, str]] = None) -> Path:
    env = environ if environ is not None else os.environ
    base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_ID / "logs" / "desktop.log"


def configure_desktop_logging() -> Path:
    path = desktop_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("XSXK_LOG_FILE", str(path))
    setup_logging()
    return path


def _message_box(message: str, title: str = APP_NAME, flags: int = 0x10) -> int:
    if sys.platform != "win32":
        logger.error("%s: %s", title, message)
        return 0
    return int(ctypes.windll.user32.MessageBoxW(None, message, title, flags))


def webview2_runtime_version() -> Optional[str]:
    if sys.platform != "win32":
        return None
    import winreg

    subkey = rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_APP_ID}"
    locations = (
        (winreg.HKEY_CURRENT_USER, 0),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
    )
    for hive, view in locations:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
        except OSError:
            continue
        value = str(version or "").strip()
        if value and value != "0.0.0.0":
            return value
    return None


class SingleInstance:
    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.handle: Optional[int] = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise ctypes.WinError()
        self.handle = int(handle)
        if kernel32.GetLastError() == 183:
            self.release()
            return False
        return True

    def release(self) -> None:
        if self.handle and sys.platform == "win32":
            ctypes.windll.kernel32.CloseHandle(self.handle)
        self.handle = None


class LocalServer:
    def __init__(self, wsgi_app: Any, port: int = 0, threads: int = 4) -> None:
        self.wsgi_app = wsgi_app
        self.port = port
        self.threads = threads
        self.server: Any = None
        self.thread: Optional[threading.Thread] = None
        self._stopped = False

    @property
    def url(self) -> str:
        if self.server is None:
            raise RuntimeError("local server has not started")
        return f"http://127.0.0.1:{self.server.effective_port}/"

    def start(self, timeout: float = 10.0) -> str:
        from waitress.server import create_server

        self.server = create_server(
            self.wsgi_app,
            host="127.0.0.1",
            port=self.port,
            threads=self.threads,
        )
        self.thread = threading.Thread(
            target=self._run,
            name="xsxk-local-server",
            daemon=True,
        )
        self.thread.start()
        self._wait_until_ready(timeout)
        return self.url

    def _run(self) -> None:
        try:
            self.server.run()
        except OSError:
            if not self._stopped:
                logger.exception("local application server failed")

    def _wait_until_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(
                    ("127.0.0.1", int(self.server.effective_port)), timeout=0.25
                ):
                    return
            except OSError:
                time.sleep(0.05)
        raise TimeoutError("local application server did not become ready")

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self.server is not None:
            self.server.close()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
        if self.server is not None:
            self.server.task_dispatcher.shutdown(cancel_pending=True, timeout=2)


def official_url(base_url: str, relative_path: str) -> str:
    if not isinstance(relative_path, str) or any(
        char in relative_path for char in ("\\", "\r", "\n", "\x00")
    ):
        raise ValueError("invalid official page path")
    parsed = urlsplit(relative_path)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/official/"):
        raise ValueError("only local official page paths are allowed")
    base = urlsplit(base_url)
    return urlunsplit((base.scheme, base.netloc, parsed.path, parsed.query, ""))


class DesktopBridge:
    def __init__(self, base_url: str, webview_module: ModuleType) -> None:
        self.base_url = base_url
        self.webview = webview_module

    def open_official(self, relative_path: str) -> dict[str, Any]:
        try:
            url = official_url(self.base_url, relative_path)
            self.webview.create_window(
                "南信大官方选课页面",
                url=url,
                width=1180,
                height=800,
                min_size=(900, 600),
            )
            return {"success": True}
        except Exception as exc:
            logger.warning("official window open failed path=%r err=%s", relative_path, exc)
            return {"success": False, "error": str(exc)}


class DesktopApplication:
    def __init__(self, webview_module: ModuleType, server: LocalServer) -> None:
        self.webview = webview_module
        self.server = server
        self.main_window: Any = None
        self._shutdown_lock = threading.Lock()
        self._shutdown_complete = False

    def on_closing(self) -> bool:
        if not queue_manager.has_any_active_jobs():
            return True
        return bool(
            self.main_window.create_confirmation_dialog(
                "确认退出",
                "仍有选课任务正在等待或执行。退出将取消这些任务，是否继续？",
            )
        )

    def on_closed(self) -> None:
        for window in list(self.webview.windows):
            if window is not self.main_window:
                try:
                    window.destroy()
                except Exception:
                    logger.debug("secondary window already closed", exc_info=True)
        self.shutdown()

    def shutdown(self) -> None:
        with self._shutdown_lock:
            if self._shutdown_complete:
                return
            self._shutdown_complete = True
        shutdown_app_runtime()
        self.server.stop()

    def run(self) -> None:
        base_url = self.server.start()
        bridge = DesktopBridge(base_url, self.webview)
        self.main_window = self.webview.create_window(
            APP_NAME,
            url=base_url,
            js_api=bridge,
            width=1180,
            height=800,
            min_size=(900, 600),
        )
        self.main_window.events.closing += self.on_closing
        self.main_window.events.closed += self.on_closed
        # A shared temporary profile keeps the Flask session available to secondary
        # windows without retaining cookies after the application exits.
        with tempfile.TemporaryDirectory(
            prefix="xsxk-nuist-webview-", ignore_cleanup_errors=True
        ) as storage_path:
            self.webview.start(
                gui="edgechromium",
                debug=False,
                private_mode=False,
                storage_path=storage_path,
                icon=str(app_root() / "assets" / "app-icon.ico"),
            )


def _desktop_port() -> int:
    raw = (os.environ.get("FLASK_PORT") or "0").strip()
    port = int(raw)
    if not 0 <= port <= 65535:
        raise ValueError("FLASK_PORT must be between 0 and 65535")
    return port


def run_smoke_test() -> None:
    os.environ.setdefault("XSXK_ACCESS_LOG", "0")
    server = LocalServer(app, port=_desktop_port(), threads=1)
    try:
        base_url = server.start()
        with urlopen(base_url, timeout=5) as response:
            page = response.read().decode("utf-8")
        if "南信大选课助手" not in page:
            raise RuntimeError("application page was not bundled correctly")
        with urlopen(
            f"{base_url}assets/vendor/bootstrap/bootstrap.min.css", timeout=5
        ) as response:
            if len(response.read()) < 100_000:
                raise RuntimeError("Bootstrap assets were not bundled correctly")
    finally:
        server.stop()


def main() -> int:
    log_path = desktop_log_path()
    instance = SingleInstance()
    desktop_app: Optional[DesktopApplication] = None
    try:
        configure_desktop_logging()
        if not instance.acquire():
            _message_box("应用已经在运行。", flags=0x40)
            return 0
        if sys.platform != "win32":
            raise RuntimeError("桌面入口当前仅支持 Windows")
        if "--smoke-test" in sys.argv:
            run_smoke_test()
            return 0
        if not webview2_runtime_version():
            answer = _message_box(
                "未检测到 Microsoft Edge WebView2 Runtime。是否打开官方安装程序？",
                flags=0x24,
            )
            if answer == 6:
                webbrowser.open(WEBVIEW2_DOWNLOAD_URL)
            return 1

        import webview

        desktop_app = DesktopApplication(
            webview,
            LocalServer(
                app,
                port=_desktop_port(),
                threads=int(os.environ.get("WAITRESS_THREADS", "4")),
            ),
        )
        desktop_app.run()
        return 0
    except Exception as exc:
        logger.exception("desktop startup failed")
        _message_box(f"应用启动失败：{exc}\n\n日志：{log_path}")
        return 1
    finally:
        if desktop_app is not None:
            desktop_app.shutdown()
        instance.release()


if __name__ == "__main__":
    raise SystemExit(main())
