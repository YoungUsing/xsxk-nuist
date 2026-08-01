"""School WebSocket integration.

Portions derived from airline233/Nuist-xsxk.
Copyright 2025-2026 airline233. Licensed under Apache-2.0.
Modified in 2026 by YoungUsing for lifecycle management, transport switching,
message parsing, callbacks, and tests. See LICENSES/Apache-2.0.txt and
THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable, Optional
from urllib.parse import quote

import websocket

from legacy_app.vpnlogin import DEFAULT_WEBVPN_PREFIX


DIRECT_WS_BASE = "wss://xsxk.nuist.edu.cn/xsxk"
VPN_WS_BASE = DEFAULT_WEBVPN_PREFIX.replace("https://", "wss://", 1)

logger = logging.getLogger("xsxk.websocket")


def extract_clazz_id(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    clazz_id = data.get("clazzId") or data.get("teachingClassID") or data.get("JXBID")
    if clazz_id:
        return str(clazz_id)
    for course in data.get("xkjgList") or []:
        if not isinstance(course, dict):
            continue
        clazz_id = course.get("teachingClassID") or course.get("JXBID")
        if clazz_id:
            return str(clazz_id)
    return ""


def extract_course_name(data: Any, clazz_id: str, message: str) -> str:
    if isinstance(data, dict):
        for course in data.get("xkjgList") or []:
            if not isinstance(course, dict):
                continue
            candidate = course.get("teachingClassID") or course.get("JXBID")
            if str(candidate or "") == clazz_id:
                name = course.get("KCM") or course.get("courseName")
                if name:
                    return str(name)
    return message.split(":", 1)[1].strip() if ":" in message else message


class SchoolWebSocketClient:
    """Listen for the school's final course-selection result."""

    def __init__(
        self,
        student_id: str,
        auth_token: str,
        transport: Any,
        on_success: Callable[[str, str, str, Any], None],
        *,
        app_factory: Callable[..., Any] = websocket.WebSocketApp,
        heartbeat_interval: float = 5.0,
        reconnect_delay: float = 2.0,
    ) -> None:
        self.student_id = str(student_id).strip()
        self._auth_token = auth_token
        self._transport = transport
        self._on_success_callback = on_success
        self._app_factory = app_factory
        self._heartbeat_interval = heartbeat_interval
        self._reconnect_delay = reconnect_delay
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._connected = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self._last_error: Optional[str] = None
        self._last_message_at: Optional[int] = None

    @property
    def use_vpn(self) -> bool:
        with self._lock:
            return bool(getattr(self._transport, "use_vpn", False))

    @property
    def ws_url(self) -> str:
        base = VPN_WS_BASE if self.use_vpn else DIRECT_WS_BASE
        return f"{base}/websocket/{quote(self.student_id, safe='')}"

    def _cookie_header(self) -> str:
        with self._lock:
            transport = self._transport
            token = self._auth_token
        cookies: dict[str, str] = {}
        session = getattr(transport, "session", None)
        jar = getattr(session, "cookies", None)
        if jar is not None:
            try:
                cookies.update({str(key): str(value) for key, value in jar.get_dict().items()})
            except (AttributeError, TypeError):
                pass
        cookies["Authorization"] = token
        return "; ".join(f"{key}={value}" for key, value in cookies.items())

    def status(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "connected": self._connected.is_set(),
            "channel": "vpn" if self.use_vpn else "direct",
            "last_error": self._last_error,
            "last_message_at": self._last_message_at,
        }

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._connection_loop,
                name=f"xsxk-ws-{self.student_id}",
                daemon=True,
            )
            self._heartbeat_thread = threading.Thread(
                target=self._heartbeat_loop,
                name=f"xsxk-ws-heartbeat-{self.student_id}",
                daemon=True,
            )
            self._thread.start()
            self._heartbeat_thread.start()

    def stop(self, wait: bool = False) -> None:
        self._stop_event.set()
        self._connected.clear()
        with self._lock:
            ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if wait:
            if self._thread:
                self._thread.join(timeout=2)
            if self._heartbeat_thread:
                self._heartbeat_thread.join(timeout=2)

    def update_connection(self, auth_token: str, transport: Any) -> None:
        with self._lock:
            self._auth_token = auth_token
            self._transport = transport
            ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def _connection_loop(self) -> None:
        while not self._stop_event.is_set():
            url = self.ws_url
            try:
                ws = self._app_factory(
                    url,
                    cookie=self._cookie_header(),
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )
                with self._lock:
                    self._ws = ws
                ws.run_forever()
            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("school websocket connection failed channel=%s err=%s", self.status()["channel"], exc)
            finally:
                self._connected.clear()
                with self._lock:
                    self._ws = None
            if self._stop_event.wait(self._reconnect_delay):
                break

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._connected.is_set():
                with self._lock:
                    ws = self._ws
                try:
                    if ws is not None:
                        ws.send("hi")
                except Exception as exc:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    logger.warning("school websocket heartbeat failed err=%s", exc)
                    try:
                        ws.close()
                    except Exception:
                        pass
            self._stop_event.wait(self._heartbeat_interval)

    def _on_open(self, _ws: Any) -> None:
        self._last_error = None
        self._connected.set()
        logger.info("school websocket connected channel=%s", self.status()["channel"])

    def _on_message(self, _ws: Any, message: Any) -> None:
        self._last_message_at = int(time.time() * 1000)
        try:
            payload = json.loads(message)
        except (TypeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        code = payload.get("code")
        detail = payload.get("data")
        message_text = str(payload.get("msg") or "")
        if code == 200 and detail == "heart":
            return
        if code != 200 or "选课成功" not in message_text:
            return
        clazz_id = extract_clazz_id(detail)
        if not clazz_id:
            logger.warning("school websocket success ignored: missing clazz id")
            return
        course_name = extract_course_name(detail, clazz_id, message_text)
        logger.info("school websocket success clazz=%s course=%s", clazz_id, course_name)
        try:
            self._on_success_callback(clazz_id, course_name, message_text, detail)
        except Exception:
            logger.exception("school websocket success callback failed clazz=%s", clazz_id)

    def _on_error(self, _ws: Any, error: Any) -> None:
        self._last_error = str(error)
        logger.warning("school websocket error channel=%s err=%s", self.status()["channel"], error)

    def _on_close(self, _ws: Any, status_code: Any, message: Any) -> None:
        self._connected.clear()
        logger.info("school websocket closed code=%s msg=%s", status_code, message)
