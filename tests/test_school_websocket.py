import json
import unittest
from unittest.mock import Mock

from legacy_app.nuist_xsxk_api import XsxkTransport
from legacy_app.school_websocket import SchoolWebSocketClient, extract_clazz_id


class SchoolWebSocketTests(unittest.TestCase):
    def make_client(self, *, use_vpn=False, callback=None):
        transport = XsxkTransport(use_vpn=use_vpn)
        transport.session.cookies.set("vpn_sid", "cookie-value")
        return SchoolWebSocketClient(
            "20240001",
            "secret-token",
            transport,
            callback or Mock(),
        )

    def test_direct_and_vpn_urls(self):
        self.assertEqual(
            self.make_client().ws_url,
            "wss://xsxk.nuist.edu.cn/xsxk/websocket/20240001",
        )
        self.assertIn("client.vpn.nuist.edu.cn", self.make_client(use_vpn=True).ws_url)

    def test_cookie_header_includes_transport_and_authorization(self):
        header = self.make_client()._cookie_header()
        self.assertIn("vpn_sid=cookie-value", header)
        self.assertIn("Authorization=secret-token", header)

    def test_success_message_invokes_callback(self):
        callback = Mock()
        client = self.make_client(callback=callback)
        client._on_message(
            None,
            json.dumps(
                {
                    "code": 200,
                    "msg": "选课成功:大学英语",
                    "data": {
                        "clazzId": "clazz-1",
                        "xkjgList": [
                            {"teachingClassID": "clazz-1", "KCM": "大学英语"}
                        ],
                    },
                },
                ensure_ascii=False,
            ),
        )
        callback.assert_called_once_with(
            "clazz-1",
            "大学英语",
            "选课成功:大学英语",
            {
                "clazzId": "clazz-1",
                "xkjgList": [{"teachingClassID": "clazz-1", "KCM": "大学英语"}],
            },
        )

    def test_heartbeat_and_empty_id_do_not_notify(self):
        callback = Mock()
        client = self.make_client(callback=callback)
        client._on_message(None, json.dumps({"code": 200, "msg": "操作成功", "data": "heart"}))
        client._on_message(None, json.dumps({"code": 200, "msg": "选课成功:未知", "data": {}}))
        callback.assert_not_called()

    def test_extract_clazz_id_falls_back_to_result_list(self):
        self.assertEqual(
            extract_clazz_id({"xkjgList": [{"teachingClassID": "fallback"}]}),
            "fallback",
        )

    def test_heartbeat_sends_hi_on_connected_socket(self):
        client = self.make_client()
        socket = Mock()
        client._ws = socket
        client._connected.set()
        socket.send.side_effect = lambda _message: client._stop_event.set()

        client._heartbeat_loop()

        socket.send.assert_called_once_with("hi")


if __name__ == "__main__":
    unittest.main()
