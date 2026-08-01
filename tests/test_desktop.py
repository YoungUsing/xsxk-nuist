import sys
import types
import unittest
from unittest.mock import Mock, patch
from urllib.request import urlopen

from legacy_app import desktop
from legacy_app.main import app


class LocalServerTests(unittest.TestCase):
    def test_random_port_serves_page_and_stops_idempotently(self):
        server = desktop.LocalServer(app, port=0, threads=1)
        try:
            url = server.start()
            self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/$")
            with urlopen(url, timeout=2) as response:
                self.assertIn("南信大选课助手", response.read().decode("utf-8"))
        finally:
            server.stop()
            server.stop()


class DesktopBridgeTests(unittest.TestCase):
    def test_shared_page_contains_desktop_bridge_and_browser_fallback(self):
        with app.test_client() as client:
            page = client.get("/").get_data(as_text=True)
        self.assertIn("window.pywebview?.api?.open_official", page)
        self.assertIn("window.open(path, '_blank', 'noopener')", page)

    def test_official_url_accepts_only_local_official_paths(self):
        base = "http://127.0.0.1:54321/"
        self.assertEqual(
            desktop.official_url(base, "/official/elective/page?batchId=abc"),
            "http://127.0.0.1:54321/official/elective/page?batchId=abc",
        )
        for path in (
            "https://example.com/official/page",
            "//example.com/official/page",
            "/api/status",
            "/official\\..\\api/status",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                desktop.official_url(base, path)

    def test_bridge_opens_a_secondary_window(self):
        webview = types.SimpleNamespace(create_window=Mock())
        bridge = desktop.DesktopBridge("http://127.0.0.1:54321/", webview)

        result = bridge.open_official("/official/elective/page?batchId=abc")

        self.assertEqual(result, {"success": True})
        webview.create_window.assert_called_once_with(
            "南信大官方选课页面",
            url="http://127.0.0.1:54321/official/elective/page?batchId=abc",
            width=1180,
            height=800,
            min_size=(900, 600),
        )

    def test_bridge_rejects_external_url(self):
        webview = types.SimpleNamespace(create_window=Mock())
        bridge = desktop.DesktopBridge("http://127.0.0.1:54321/", webview)

        with patch.object(desktop.logger, "warning"):
            result = bridge.open_official("https://example.com/official/page")

        self.assertFalse(result["success"])
        webview.create_window.assert_not_called()


class DesktopLifecycleTests(unittest.TestCase):
    def make_application(self):
        server = Mock()
        secondary = Mock()
        webview = types.SimpleNamespace(windows=[], create_window=Mock())
        application = desktop.DesktopApplication(webview, server)
        application.main_window = Mock()
        webview.windows = [application.main_window, secondary]
        return application, server, secondary

    def test_close_without_active_jobs_does_not_prompt(self):
        application, _, _ = self.make_application()
        with patch.object(desktop.queue_manager, "has_any_active_jobs", return_value=False):
            self.assertTrue(application.on_closing())
        application.main_window.create_confirmation_dialog.assert_not_called()

    def test_active_jobs_can_cancel_or_confirm_close(self):
        application, _, _ = self.make_application()
        with patch.object(desktop.queue_manager, "has_any_active_jobs", return_value=True):
            application.main_window.create_confirmation_dialog.return_value = False
            self.assertFalse(application.on_closing())
            application.main_window.create_confirmation_dialog.return_value = True
            self.assertTrue(application.on_closing())

    def test_closed_destroys_secondary_windows_and_shutdown_is_idempotent(self):
        application, server, secondary = self.make_application()
        with patch.object(desktop, "shutdown_app_runtime") as shutdown:
            application.on_closed()
            application.shutdown()
        secondary.destroy.assert_called_once_with()
        shutdown.assert_called_once_with()
        server.stop.assert_called_once_with()

    def test_run_uses_a_shared_ephemeral_webview_profile(self):
        class Event:
            def __iadd__(self, _handler):
                return self

        window = types.SimpleNamespace(
            events=types.SimpleNamespace(closing=Event(), closed=Event())
        )
        webview = types.SimpleNamespace(
            windows=[window], create_window=Mock(return_value=window), start=Mock()
        )
        server = Mock()
        server.start.return_value = "http://127.0.0.1:54321/"
        application = desktop.DesktopApplication(webview, server)

        application.run()

        options = webview.start.call_args.kwargs
        self.assertFalse(options["private_mode"])
        self.assertFalse(desktop.Path(options["storage_path"]).exists())
        self.assertEqual(options["gui"], "edgechromium")


class WindowsIntegrationHelpersTests(unittest.TestCase):
    def test_desktop_log_path_uses_local_app_data(self):
        self.assertEqual(
            desktop.desktop_log_path({"LOCALAPPDATA": r"C:\Local"}),
            desktop.Path(r"C:\Local") / "xsxk-nuist" / "logs" / "desktop.log",
        )

    def test_webview2_registry_detection(self):
        class FakeKey:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        fake_winreg = types.SimpleNamespace(
            HKEY_CURRENT_USER=1,
            HKEY_LOCAL_MACHINE=2,
            KEY_WOW64_32KEY=4,
            KEY_WOW64_64KEY=8,
            KEY_READ=16,
            OpenKey=lambda *_args: FakeKey(),
            QueryValueEx=lambda *_args: ("123.0.0.1", 1),
        )
        with patch.object(desktop.sys, "platform", "win32"), patch.dict(
            sys.modules, {"winreg": fake_winreg}
        ):
            self.assertEqual(desktop.webview2_runtime_version(), "123.0.0.1")

    def test_single_instance_rejects_existing_mutex(self):
        class Kernel32:
            closed = []

            @staticmethod
            def CreateMutexW(*_args):
                return 42

            @staticmethod
            def GetLastError():
                return 183

            @classmethod
            def CloseHandle(cls, handle):
                cls.closed.append(handle)

        windll = types.SimpleNamespace(kernel32=Kernel32())
        with patch.object(desktop.sys, "platform", "win32"), patch.object(
            desktop.ctypes, "windll", windll, create=True
        ):
            instance = desktop.SingleInstance()
            self.assertFalse(instance.acquire())
            self.assertIsNone(instance.handle)
            self.assertEqual(Kernel32.closed, [42])

    def test_logging_initialization_failure_uses_native_error_dialog(self):
        log_path = desktop.Path(r"C:\Local\xsxk-nuist\logs\desktop.log")
        with patch.object(desktop, "desktop_log_path", return_value=log_path), patch.object(
            desktop, "configure_desktop_logging", side_effect=OSError("read only")
        ), patch.object(desktop, "_message_box") as message_box, patch.object(
            desktop.logger, "exception"
        ):
            self.assertEqual(desktop.main(), 1)
        message = message_box.call_args.args[0]
        self.assertIn("read only", message)
        self.assertIn(str(log_path), message)


if __name__ == "__main__":
    unittest.main()
