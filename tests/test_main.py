import unittest
from unittest.mock import Mock, patch

import main


STUDENT = {
    "XM": "测试", "XH": "0001", "YXMC": "学院", "ZYMC": "专业",
    "schoolClassName": "班级", "ZXF": 10, "YXXF": 2,
    "electiveBatchList": [{
        "code": "batch", "name": "批次", "canSelect": "1",
        "beginTime": "2099-01-01 00:00:00", "endTime": "2099-01-02 00:00:00"
    }],
}
CATEGORIES = [{"teachingClassType": "XGKC", "displayName": "通识选修课"}]


class MainTests(unittest.TestCase):
    def setUp(self):
        main.app.config.update(TESTING=True)
        main._auth_contexts.clear()
        self.client = main.app.test_client()

    def login(self):
        with self.client.session_transaction() as sess:
            sess["captcha_uuid"] = "uuid"
        with patch.object(main, "login", return_value={"token": "token", "student": STUDENT}):
            result = self.client.post(
                "/api/login",
                json={"loginname": "user", "password": "pass", "captcha": "abcd"},
            )
        self.assertEqual(result.status_code, 200)

    def refresh(self):
        with patch.object(main, "refreshBatchList", return_value={"success": True, "data": {"student": STUDENT}}), patch.object(main, "getTeachingClassTypes", return_value=CATEGORIES):
            result = self.client.post("/api/refresh_batch", json={"batchId": "batch"})
        self.assertEqual(result.status_code, 200)

    def test_invalid_json_is_400(self):
        result = self.client.post("/api/login", data="null", content_type="application/json")
        self.assertEqual(result.status_code, 400)

    def test_login_refresh_and_pagination(self):
        self.login(); self.refresh()
        with patch.object(main, "getList", return_value={"code": 200, "data": {"rows": [], "total": 0}}) as getter:
            result = self.client.post("/api/courses", json={
                "batchId": "batch", "teachingClassType": "XGKC", "pageNumber": 3, "pageSize": 20
            })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(getter.call_args.args[3:], (3, 20))

    def test_business_failure_is_not_success(self):
        self.login()
        with patch.object(main, "addClass", return_value={"success": False, "submitted": False, "code": 500, "message": "失败"}):
            result = self.client.post("/api/add_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 409)
        self.assertFalse(result.json["success"])

    def test_queue_response_cannot_expose_secrets(self):
        self.login(); self.refresh()
        fake = Mock()
        fake.add_job.return_value = {"id": "job", "status": "waiting"}
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "maxAttempts": 10, "minIntervalMs": 10, "maxIntervalMs": 500
            })
        self.assertEqual(result.status_code, 201)
        self.assertNotIn("private", result.get_data(as_text=True))
        self.assertNotIn("token", result.get_data(as_text=True))

    def test_logout_requires_queue_choice(self):
        self.login()
        fake = Mock()
        fake.has_active_jobs.return_value = True
        fake.cancel_all.return_value = 2
        with patch.object(main, "queue_manager", fake):
            missing = self.client.post("/api/logout", json={})
            self.assertEqual(missing.status_code, 409)
            self.assertTrue(missing.json["requires_queue_action"])
            cancelled = self.client.post("/api/logout", json={"queueAction": "cancel"})
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json["cancelled"], 2)
        self.assertFalse(self.client.get("/api/status").json["logged_in"])


if __name__ == "__main__":
    unittest.main()
