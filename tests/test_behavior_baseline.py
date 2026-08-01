"""Behavior baseline tests backed by redacted fixtures.

These tests freeze the Python implementation's public business rules so the
Kotlin Multiplatform rewrite can compare against the same offline inputs.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from legacy_app import nuist_xsxk_api as api
from legacy_app.queue_manager import (
    ACTIVE_STATES,
    ALTERNATIVE_FAILURE_STATES,
    CANCELABLE_STATES,
    TERMINAL_STATES,
    QueueManager,
)
from legacy_app.vpnlogin import NuistVPNClient


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_json(relative: str):
    return json.loads((FIXTURES / relative).read_text(encoding="utf-8-sig"))


def load_text(relative: str) -> str:
    return (FIXTURES / relative).read_text(encoding="utf-8-sig")


def mock_response(status: int = 200, body=None, text: str = "", content_type: str = "application/json"):
    result = Mock(status_code=status, ok=200 <= status < 400, text=text)
    result.headers = {"Content-Type": content_type}
    result.raise_for_status.return_value = None
    if body is None and not text:
        result.json.side_effect = ValueError("not json")
    elif body is None:
        result.json.side_effect = ValueError("not json")
    else:
        result.json.return_value = body
        if not text:
            result.text = json.dumps(body, ensure_ascii=False)
    return result


class BehaviorBaselineContractTests(unittest.TestCase):
    def test_state_machine_contract_matches_queue_manager(self):
        baseline = load_json("state/behavior_baseline.json")
        self.assertEqual(set(baseline["active_states"]), ACTIVE_STATES)
        self.assertEqual(set(baseline["terminal_states"]), TERMINAL_STATES)
        self.assertEqual(set(baseline["cancelable_states"]), CANCELABLE_STATES)
        self.assertEqual(
            set(baseline["alternative_failure_states"]), ALTERNATIVE_FAILURE_STATES
        )
        self.assertEqual(
            tuple(baseline["retryable_messages"]), api.RETRYABLE_MESSAGES
        )
        self.assertEqual(tuple(baseline["auth_messages"]), api.AUTH_MESSAGES)
        self.assertEqual(
            set(baseline["supported_teaching_class_types"]),
            api.SUPPORTED_TEACHING_CLASS_TYPES,
        )
        self.assertEqual(baseline["clock"]["freeze_window_ms"], 10_000)
        self.assertEqual(baseline["clock"]["prepare_lead_ms"], 30_000)
        self.assertEqual(api.DIRECT_BASE_URL, baseline["transport"]["direct_base_url"])
        self.assertEqual(api.REQUEST_TIMEOUT, baseline["transport"]["request_timeout_s"])
        self.assertEqual(
            api.TIME_SYNC_TIMEOUT, baseline["transport"]["time_sync_timeout_s"]
        )


class FixtureDrivenApiTests(unittest.TestCase):
    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_server_time_from_fixture(self, request):
        body = load_json("http/web_now_success.json")
        request.return_value = mock_response(body=body)
        self.assertEqual(api.getSRVTime(), (1_754_035_200_000, 128))
        self.assertEqual(request.call_args.kwargs["timeout"], api.TIME_SYNC_TIMEOUT)

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_captcha_from_fixture(self, request):
        body = load_json("http/captcha_success.json")
        request.return_value = mock_response(body=body)
        captcha, uuid = api.getCaptcha()
        self.assertTrue(captcha.startswith("data:image/png;base64,"))
        self.assertEqual(uuid, "captcha-uuid-001")

    def test_aes_key_from_profile_fixture(self):
        html = load_text("html/profile_index.html")
        with patch("legacy_app.nuist_xsxk_api.requests.Session.request") as request:
            request.return_value = mock_response(text=html, content_type="text/html")
            self.assertEqual(api.get_aes_key(), "1234567890abcdef")

    def test_parse_profile_batch_id_from_fixture(self):
        html = load_text("html/profile_index.html")
        self.assertEqual(api._parse_profile_batch_id(html), "202401")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_login_success_fixture_shape(self, request):
        login_body = load_json("http/login_success.json")
        request.return_value = mock_response(body=login_body)
        with patch.object(api, "get_aes_key", return_value="1234567890abcdef"):
            result = api.login("20240001", "password", "Ab12", "captcha-uuid-001")
        self.assertEqual(result["token"], "REDACTED_TOKEN")
        self.assertEqual(result["student"]["XH"], "20240001")
        self.assertEqual(result["student"]["electiveBatchList"][0]["code"], "202401")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_login_with_token_uses_user_fixture(self, request):
        profile = load_text("html/profile_index.html")
        user_body = load_json("http/user_success.json")
        request.side_effect = [
            mock_response(text=profile, content_type="text/html"),
            mock_response(body=user_body),
        ]
        result = api.login_with_token("REDACTED_TOKEN")
        self.assertEqual(result["token"], "REDACTED_TOKEN")
        self.assertEqual(result["student"]["XH"], "20240001")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_course_list_fixture(self, request):
        body = load_json("http/course_list_page1.json")
        request.return_value = mock_response(body=body)
        result = api.getList("REDACTED_TOKEN", "202401", "XGKC", 1, 10)
        self.assertEqual(result["code"], 200)
        rows = result["data"]["rows"]
        self.assertEqual(rows[0]["JXBID"], "clazz-001")
        self.assertEqual(rows[0]["secretVal"], "REDACTED_SECRET_A")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_teaching_class_types_from_html_fixture(self, request):
        html = load_text("html/grablessons_batch.html")
        request.return_value = mock_response(text=html, content_type="text/html")
        types = api.getTeachingClassTypes("REDACTED_TOKEN", "202401")
        self.assertEqual(
            [item["teachingClassType"] for item in types],
            ["TJKC", "XGKC", "FAWKC"],
        )

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_selected_classes_fixture(self, request):
        body = load_json("http/selected_classes_success.json")
        request.return_value = mock_response(body=body)
        result = api.getSelectedClasses("REDACTED_TOKEN", "202401")
        self.assertTrue(result["success"])
        self.assertEqual(result["data"][0]["JXBID"], "clazz-selected-1")

    def test_remote_result_classifies_fixture_messages(self):
        cases = [
            ("http/add_class_success.json", True, False, False),
            ("http/add_class_not_started.json", False, True, False),
            ("http/add_class_busy.json", False, True, False),
            ("http/add_class_auth_expired.json", False, False, True),
            ("http/add_class_needs_confirmation.json", False, False, False),
            ("http/add_class_invalid.json", False, False, False),
        ]
        for path, submitted, retryable, auth_expired in cases:
            with self.subTest(path=path):
                body = load_json(path)
                response = mock_response(body=body)
                result = api._remote_result(response)
                self.assertEqual(result["submitted"], submitted)
                self.assertEqual(result["retryable"], retryable)
                self.assertEqual(result["auth_expired"], auth_expired)
                self.assertEqual(result["code"], body["code"])
                self.assertEqual(result["message"], body["msg"])

    def test_find_class_by_id_on_selected_fixture(self):
        body = load_json("http/selected_classes_success.json")
        match = api.findClassById(body["data"], "clazz-selected-1")
        self.assertIsNotNone(match)
        self.assertEqual(match["KCM"], "已选课程")
        self.assertIsNone(api.findClassById(body["data"], "missing"))

    def test_transport_urls_follow_baseline(self):
        baseline = load_json("state/behavior_baseline.json")
        direct = api.XsxkTransport(use_vpn=False)
        vpn = api.XsxkTransport(use_vpn=True)
        self.assertEqual(direct.base_url, baseline["transport"]["direct_base_url"])
        self.assertTrue(
            direct.url("/web/now").endswith("/xsxk/web/now")
        )
        self.assertTrue(
            vpn.url("/web/now").endswith(
                f"/xsxk/web/now?{baseline['transport']['webvpn_query']}"
            )
        )

    def test_webvpn_key_extraction_from_fixture(self):
        html = load_text("html/webvpn_sso_login.html")
        key = NuistVPNClient._extract_key_from_html(html)
        self.assertEqual(key, "0123456789abcdef")
        encrypted = NuistVPNClient._encrypt_password("secret", key)
        self.assertTrue(isinstance(encrypted, str) and encrypted)


class FixtureDrivenQueueTests(unittest.TestCase):
    def make_manager(self, submitter, selected=None):
        class FixedClock:
            def now_ms(self):
                return 1_000_000

            def sync(self, force=False, samples=None):
                return True

        return QueueManager(
            submitter=submitter,
            course_getter=lambda *args: {
                "code": 200,
                "data": {
                    "rows": [
                        {
                            "JXBID": "clazz-001",
                            "secretVal": "REDACTED_SECRET_A",
                            "KCM": "测试课程A",
                            "SKJS": "教师甲",
                        }
                    ]
                },
            },
            selected_getter=selected
            or (
                lambda *args: {
                    "success": True,
                    "data": load_json("http/selected_classes_success.json")["data"],
                }
            ),
            clock=FixedClock(),
            autostart=False,
        )

    def add_job(self, manager: QueueManager, **overrides):
        payload = {
            "owner": "20240001",
            "auth_token": "REDACTED_TOKEN",
            "batch_id": "202401",
            "batch_begin_time": "2099-01-01 00:00:00",
            "clazz_type": "XGKC",
            "clazz_id": "clazz-001",
            "secret_val": "REDACTED_SECRET_OLD",
            "course_name": "测试课程A",
            "teacher": "教师甲",
            "max_attempts": 3,
            "min_interval_ms": 50,
            "max_interval_ms": 50,
        }
        payload.update(overrides)
        return manager.add_job(**payload)

    def test_submit_classifies_success_and_clears_secret(self):
        manager = self.make_manager(
            lambda *args: {
                "submitted": True,
                "retryable": False,
                "auth_expired": False,
                "code": 200,
                "message": "选课成功",
            }
        )
        job = self.add_job(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "submitted")
        self.assertIsNone(internal["secret_val"])
        manager.shutdown()

    def test_submit_retryable_fixture_message(self):
        busy = load_json("http/add_class_busy.json")
        manager = self.make_manager(
            lambda *args: {
                "submitted": False,
                "retryable": True,
                "auth_expired": False,
                "code": busy["code"],
                "message": busy["msg"],
            }
        )
        job = self.add_job(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "retry_wait")
        self.assertIn("系统繁忙", internal["message"])
        manager.shutdown()

    def test_submit_auth_expired_fixture_message(self):
        body = load_json("http/add_class_auth_expired.json")
        manager = self.make_manager(
            lambda *args: {
                "submitted": False,
                "retryable": False,
                "auth_expired": True,
                "code": body["code"],
                "message": body["msg"],
            }
        )
        job = self.add_job(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "auth_expired")
        manager.shutdown()

    def test_submit_needs_confirmation_fixture(self):
        body = load_json("http/add_class_needs_confirmation.json")
        manager = self.make_manager(
            lambda *args: {
                "submitted": False,
                "retryable": False,
                "auth_expired": False,
                "code": body["code"],
                "message": body["msg"],
            }
        )
        job = self.add_job(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "needs_confirmation")
        manager.shutdown()

    def test_confirm_selected_using_fixture_payload(self):
        selected = load_json("http/selected_classes_success.json")
        manager = self.make_manager(
            lambda *args: {
                "submitted": True,
                "retryable": False,
                "auth_expired": False,
                "code": 200,
                "message": "选课成功",
            },
            selected=lambda *args: {
                "success": True,
                "data": selected["data"] + [{"JXBID": "clazz-001", "KCM": "测试课程A"}],
            },
        )
        job = self.add_job(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitted"
        internal["confirmDeadline"] = 2_000_000
        manager._confirm_job(job["id"])
        self.assertEqual(internal["status"], "selected")
        self.assertEqual(internal["confirmationSource"], "polling")
        public = manager.list_jobs("20240001")[0]
        self.assertNotIn("auth_token", public)
        self.assertNotIn("secret_val", public)
        manager.shutdown()


if __name__ == "__main__":
    unittest.main()
