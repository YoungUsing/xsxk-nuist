import unittest
from unittest.mock import Mock, patch

from legacy_app import nuist_xsxk_api as api
from legacy_app.nuist_xsxk_api import XsxkTransport, use_transport, reset_transport
from legacy_app.vpnlogin import NuistVPNClient


def response(status=200, body=None, text=""):
    result = Mock(status_code=status, ok=200 <= status < 400, text=text)
    result.raise_for_status.return_value = None
    if body is None:
        result.json.side_effect = ValueError("not json")
    else:
        result.json.return_value = body
    return result


class ApiTests(unittest.TestCase):
    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_server_time_uses_short_timeout(self, request):
        request.return_value = response(
            body={"code": 200, "data": {"currentTime": 1_000, "onlineCount": 2}}
        )

        self.assertEqual(api.getSRVTime(), (1_000, 2))
        self.assertEqual(request.call_args.kwargs["timeout"], api.TIME_SYNC_TIMEOUT)

    def test_parse_profile_batch_id(self):
        html = '<script>var batch = {"code":"B1","name":"x"};</script>'
        self.assertEqual(api._parse_profile_batch_id(html), "B1")
        self.assertIsNone(api._parse_profile_batch_id("no batch"))

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_login_with_token_fetches_user(self, request):
        profile_html = 'var batch = {"code":"batch-1"};'
        user_body = {
            "code": 200,
            "data": {"student": {"XM": "测", "XH": "1", "electiveBatchList": []}},
        }
        request.side_effect = [
            response(text=profile_html, body=None),
            response(body=user_body),
        ]
        result = api.login_with_token("  tok  ")
        self.assertEqual(result["token"], "tok")
        self.assertEqual(result["student"]["XH"], "1")
        self.assertEqual(request.call_count, 2)
        post_args, post_kwargs = request.call_args_list[1]
        self.assertEqual(post_args[0], "POST")
        self.assertTrue(post_args[1].endswith("/elective/user"))
        self.assertEqual(post_kwargs["headers"]["Authorization"], "tok")
        self.assertEqual(post_kwargs["data"], {"batchId": "batch-1"})

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_login_with_token_rejects_invalid(self, request):
        request.return_value = response(body={"code": 500, "msg": "未登录"})
        with self.assertRaises(RuntimeError):
            api.login_with_token("bad")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_get_list_forwards_page_and_filter(self, request):
        request.return_value = response(body={"code": 200, "data": {"rows": []}})
        result = api.getList("token", "batch", "XGKC", 3, 20, "clazz")
        self.assertEqual(result["code"], 200)
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("/elective/clazz/list"))
        self.assertEqual(kwargs["headers"]["batchid"], "batch")
        self.assertEqual(kwargs["json"]["pageNumber"], 3)
        self.assertEqual(kwargs["json"]["pageSize"], 20)
        self.assertEqual(kwargs["json"]["JXBID"], "clazz")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_add_class_uses_batch_header_and_business_code(self, post):
        post.return_value = response(body={"code": 500, "msg": "本轮次选课暂未开始"})
        result = api.addClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["submitted"])
        self.assertTrue(result["retryable"])
        self.assertEqual(post.call_args.kwargs["headers"]["batchid"], "batch")
        self.assertTrue(post.call_args.args[1].endswith("/elective/clazz/add"))
        self.assertNotIn("params", post.call_args.kwargs)

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_add_class_rejects_http_200_business_failure(self, post):
        post.return_value = response(body={"code": 500, "msg": "容量不足"})
        result = api.addClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["success"])
        self.assertFalse(result["retryable"])

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_add_class_forwards_selection_options(self, post):
        post.return_value = response(body={"code": 200, "msg": "已进入队列"})

        result = api.addClass(
            "token",
            "batch",
            "XGKC",
            "clazz",
            "secret",
            {"chooseVolunteer": "3", "testClazzId": "test", "needBook": "1"},
        )

        self.assertTrue(result["submitted"])
        self.assertEqual(post.call_args.kwargs["data"], {
            "clazzType": "XGKC",
            "clazzId": "clazz",
            "secretVal": "secret",
            "chooseVolunteer": "3",
            "testClazzId": "test",
            "needBook": "1",
        })

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_delete_class_uses_expected_endpoint_and_payload(self, post):
        post.return_value = response(body={"code": 200, "msg": "已进入退选队列"})
        result = api.deleteClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertTrue(result["submitted"])
        args, kwargs = post.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("/elective/clazz/del"))
        self.assertEqual(kwargs["headers"]["batchid"], "batch")
        self.assertEqual(
            kwargs["data"],
            {"clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"},
        )

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_delete_class_rejects_business_failure(self, post):
        post.return_value = response(body={"code": 500, "msg": "当前不可退选"})
        result = api.deleteClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["success"])
        self.assertFalse(result["submitted"])
        self.assertEqual(result["message"], "当前不可退选")

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_teaching_class_types_parse_current_batch(self, get):
        html = '''<script>grablessonsVue.lcParam.currentBatch = {
          "code":"batch","menuList":[
            {"teachingClassType":"XGKC","displayName":"通识选修课"},
            {"teachingClassType":"UNSUPPORTED","displayName":"忽略"}
          ]};</script>'''
        get.return_value = response(body={}, text=html)
        result = api.getTeachingClassTypes("token", "batch")
        self.assertEqual(get.call_args.args[0], "GET")
        self.assertEqual(result, [{"teachingClassType": "XGKC", "displayName": "通识选修课"}])


    def test_transport_webvpn_url_and_headers(self):
        transport = XsxkTransport(use_vpn=True)
        self.assertTrue(transport.url("/auth/captcha").endswith("/auth/captcha?enlink-vpn"))
        self.assertIn("client.vpn.nuist.edu.cn", transport.url("/auth/login"))
        token = use_transport(transport)
        try:
            headers = api._browser_headers()
            self.assertIn("client.vpn.nuist.edu.cn", headers["Origin"])
            self.assertIn("/elective/index.html", headers["Referer"])
        finally:
            reset_transport(token)


    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_get_captcha_rejects_html(self, request):
        request.return_value = response(
            body=None,
            text="<!DOCTYPE html><html>vpn login</html>",
            status=200,
        )
        request.return_value.headers = {"Content-Type": "text/html"}
        with self.assertRaises(ValueError):
            api.getCaptcha()

    def test_transport_direct_url(self):
        transport = XsxkTransport(use_vpn=False)
        self.assertEqual(transport.url("/web/now"), "https://xsxk.nuist.edu.cn/xsxk/web/now")

    @patch("legacy_app.vpnlogin.NuistVPNClient.login_and_get_cookies", return_value={"sid": "vpn"})
    def test_establish_vpn_sets_cookies(self, login_cookies):
        transport = XsxkTransport(use_vpn=True)
        with patch.object(transport.session, "get", return_value=response(body={})) as get:
            transport.establish_vpn("user", "pass")
        login_cookies.assert_called_once()
        self.assertEqual(transport.session.cookies.get("sid"), "vpn")
        get.assert_called_once()

    @patch("legacy_app.nuist_xsxk_api.requests.Session.request")
    def test_delete_class_uses_active_transport_url(self, request):
        request.return_value = response(body={"code": 200, "msg": "已进入退选队列"})
        transport = XsxkTransport(use_vpn=True)
        token = use_transport(transport)
        try:
            result = api.deleteClass("token", "batch", "XGKC", "clazz", "secret")
        finally:
            reset_transport(token)
        self.assertTrue(result["submitted"])
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("/elective/clazz/del?enlink-vpn"))


if __name__ == "__main__":
    unittest.main()
