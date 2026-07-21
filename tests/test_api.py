import unittest
from unittest.mock import Mock, patch

import nuist_xsxk_api as api


def response(status=200, body=None, text=""):
    result = Mock(status_code=status, ok=200 <= status < 400, text=text)
    result.raise_for_status.return_value = None
    if body is None:
        result.json.side_effect = ValueError("not json")
    else:
        result.json.return_value = body
    return result


class ApiTests(unittest.TestCase):
    @patch("nuist_xsxk_api.requests.post")
    def test_get_list_forwards_page_and_filter(self, post):
        post.return_value = response(body={"code": 200, "data": {"rows": []}})
        result = api.getList("token", "batch", "XGKC", 3, 20, "clazz")
        self.assertEqual(result["code"], 200)
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["headers"]["batchid"], "batch")
        self.assertEqual(kwargs["json"]["pageNumber"], 3)
        self.assertEqual(kwargs["json"]["pageSize"], 20)
        self.assertEqual(kwargs["json"]["JXBID"], "clazz")

    @patch("nuist_xsxk_api.requests.post")
    def test_add_class_uses_batch_header_and_business_code(self, post):
        post.return_value = response(body={"code": 500, "msg": "本轮次选课暂未开始"})
        result = api.addClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["submitted"])
        self.assertTrue(result["retryable"])
        self.assertEqual(post.call_args.kwargs["headers"]["batchid"], "batch")
        self.assertNotIn("params", post.call_args.kwargs)

    @patch("nuist_xsxk_api.requests.post")
    def test_add_class_rejects_http_200_business_failure(self, post):
        post.return_value = response(body={"code": 500, "msg": "容量不足"})
        result = api.addClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["success"])
        self.assertFalse(result["retryable"])

    @patch("nuist_xsxk_api.requests.post")
    def test_delete_class_uses_expected_endpoint_and_payload(self, post):
        post.return_value = response(body={"code": 200, "msg": "已进入退选队列"})
        result = api.deleteClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertTrue(result["submitted"])
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/elective/clazz/del"))
        self.assertEqual(kwargs["headers"]["batchid"], "batch")
        self.assertEqual(
            kwargs["data"],
            {"clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"},
        )

    @patch("nuist_xsxk_api.requests.post")
    def test_delete_class_rejects_business_failure(self, post):
        post.return_value = response(body={"code": 500, "msg": "当前不可退选"})
        result = api.deleteClass("token", "batch", "XGKC", "clazz", "secret")
        self.assertFalse(result["success"])
        self.assertFalse(result["submitted"])
        self.assertEqual(result["message"], "当前不可退选")

    @patch("nuist_xsxk_api.requests.get")
    def test_teaching_class_types_parse_current_batch(self, get):
        html = '''<script>grablessonsVue.lcParam.currentBatch = {
          "code":"batch","menuList":[
            {"teachingClassType":"XGKC","displayName":"通识选修课"},
            {"teachingClassType":"UNSUPPORTED","displayName":"忽略"}
          ]};</script>'''
        get.return_value = response(body={}, text=html)
        result = api.getTeachingClassTypes("token", "batch")
        self.assertEqual(result, [{"teachingClassType": "XGKC", "displayName": "通识选修课"}])


if __name__ == "__main__":
    unittest.main()
