import unittest
from unittest.mock import Mock, patch

from legacy_app import main


STUDENT = {
    "XM": "测试", "XH": "0001", "YXMC": "学院", "ZYMC": "专业",
    "NJ": "2025", "major": "1334", "college": "12008", "gender": "1",
    "schoolClassName": "班级", "ZXF": 10, "YXXF": 2,
    "electiveBatchList": [{
        "code": "batch", "name": "批次", "canSelect": "1",
        "beginTime": "2099-01-01 00:00:00", "endTime": "2099-01-02 00:00:00",
        "tacticCode": "01", "tacticName": "可选可退"
    }],
}
CATEGORIES = [{"teachingClassType": "XGKC", "displayName": "通识选修课"}]


class MainTests(unittest.TestCase):
    def setUp(self):
        main.app.config.update(TESTING=True)
        main._auth_contexts.clear()
        self.client = main.app.test_client()

    def login(self):
        with patch.object(main, "getCaptcha", return_value=("img", "uuid")), \
             patch.object(main, "solve_captcha", return_value="abcd"), \
             patch.object(main, "login", return_value={"token": "token", "student": STUDENT}):
            result = self.client.post(
                "/api/login",
                json={"loginname": "user", "password": "pass"},
            )
        self.assertEqual(result.status_code, 200)

    def refresh(self):
        with patch.object(main, "refreshBatchList", return_value={"success": True, "data": {"student": STUDENT}}), patch.object(main, "getTeachingClassTypes", return_value=CATEGORIES):
            result = self.client.post("/api/refresh_batch", json={"batchId": "batch"})
        self.assertEqual(result.status_code, 200)

    def test_token_login_skips_password_flow(self):
        remote = {"token": "school-token", "student": STUDENT}
        with patch.object(main, "login_with_token", return_value=remote) as token_login, \
             patch.object(main, "login") as password_login:
            result = self.client.post(
                "/api/login_token",
                json={"token": "school-token", "useVpn": False},
            )
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["success"])
        self.assertEqual(result.json["student"]["XH"], "0001")
        self.assertEqual(result.json["student"]["gender"], "1")
        token_login.assert_called_once_with("school-token")
        password_login.assert_not_called()
        status = self.client.get("/api/status")
        self.assertTrue(status.json["logged_in"])
        self.assertFalse(status.json["websocket"]["connected"])
        self.assertEqual(status.json["websocket"]["channel"], "direct")
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context["token"], "school-token")

    def test_token_login_requires_token(self):
        result = self.client.post("/api/login_token", json={"useVpn": False})
        self.assertEqual(result.status_code, 400)

    def test_official_page_requires_login(self):
        result = self.client.get("/official/elective/grablessons?batchId=batch")
        self.assertEqual(result.status_code, 401)

    def test_official_page_reuses_server_token_without_exposing_it(self):
        self.login()
        context = next(iter(main._auth_contexts.values()))
        context["token"] = "sensitive-token-value"
        upstream = Mock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "text/html; charset=utf-8"}
        upstream.encoding = "utf-8"
        upstream.content = (
            b'<html><head></head><script src="https://xsxk.nuist.edu.cn/xsxk/profile/js/config.min.js"></script></html>'
        )
        with patch.object(main.XsxkTransport, "request", return_value=upstream) as request_fn:
            result = self.client.get(
                "/official/elective/grablessons?batchId=batch",
                headers={"batchId": "batch"},
            )
        self.assertEqual(result.status_code, 200)
        body = result.get_data(as_text=True)
        self.assertIn("sessionStorage.setItem('token','local-proxy')", body)
        self.assertIn('sessionStorage.setItem("user",JSON.stringify({"name":"测试"', body)
        self.assertIn('sessionStorage.setItem("currentBatch",JSON.stringify({"code":"batch"', body)
        self.assertIn('/official/profile/js/config.min.js', body)
        self.assertNotIn("sensitive-token-value", body)

        kwargs = request_fn.call_args.kwargs
        self.assertEqual(kwargs["headers"]["Authorization"], "sensitive-token-value")
        self.assertEqual(kwargs["cookies"]["Authorization"], "sensitive-token-value")
        self.assertEqual(kwargs["headers"]["batchId"], "batch")
        self.assertNotIn("Cookie", kwargs["headers"])

    def test_official_page_rewrites_javascript_escaped_service_urls(self):
        transport = main.XsxkTransport()
        html = r'''<html><head></head><script>
            window.baseServiceUrl = "https:\/\/xsxk.nuist.edu.cn\/xsxk\/profile";
            axios.defaults.baseURL = "https:\/\/xsxk.nuist.edu.cn\/xsxk";
        </script></html>'''

        rewritten = main._rewrite_official_text(html, "text/html", transport)

        self.assertIn('window.baseServiceUrl = "/official/profile"', rewritten)
        self.assertIn('axios.defaults.baseURL = "/official"', rewritten)
        self.assertNotIn("xsxk.nuist.edu.cn", rewritten)

    def test_official_page_adds_queue_button_to_supported_select_templates(self):
        transport = main.XsxkTransport()
        html = '''<html><head></head><body>
            <el-button size="mini" type="primary" @click="selectCourse(scope.row)">
                选择
            </el-button>
            <el-button size="mini" type="primary" @click="selectCourse(jxb)">选择</el-button>
            <el-button @click="deleteCourse(jxb)">退选</el-button>
        </body></html>'''

        rewritten = main._rewrite_official_text(
            html,
            "text/html",
            transport,
            queue_channels=["direct", "vpn"],
        )

        self.assertEqual(rewritten.count("xsxk-local-queue-button"), 2)
        self.assertIn("__xsxkCanQueue(scope.row, teachingClassType", rewritten)
        self.assertIn("__xsxkAddQueue(jxb, teachingClassType", rewritten)
        self.assertIn('var queueChannels = ["direct", "vpn"]', rewritten)
        self.assertIn("request.open('POST', '/api/queue', true)", rewritten)
        self.assertIn("ensureQueueBridge(app)", rewritten)
        self.assertIn("setQueueDialogLabel(context)", rewritten)
        self.assertIn("chooseQueueMode(context", rewritten)
        self.assertIn("request.open('GET', '/api/queue', true)", rewritten)
        self.assertIn("alternativeToJobId: value(context.alternativeToJobId)", rewritten)
        self.assertIn("chooseVolunteer: value(options.chooseVolunteer)", rewritten)
        self.assertNotIn("if (value(batch.typeCode) === '01'", rewritten)
        self.assertEqual(rewritten.count("deleteCourse(jxb)"), 1)

    def test_official_queue_controls_are_not_added_to_other_html(self):
        transport = main.XsxkTransport()
        html = '<html><head></head><el-button @click="selectCourse(jxb)">选择</el-button></html>'

        rewritten = main._rewrite_official_text(html, "text/html", transport)

        self.assertNotIn("xsxk-local-queue-button", rewritten)
        self.assertNotIn("__xsxkAddQueue", rewritten)

    def test_started_course_skips_alternative_dialog(self):
        page = self.client.get("/").get_data(as_text=True)

        self.assertIn("handleQueueCourse(JSON.parse", page)
        self.assertIn("if (courseStarted())", page)
        self.assertIn("createQueueJob(jobData);", page)
        self.assertIn("openQueueAddDialog(jobData);", page)
        self.assertIn("channels: state.channels", page)

    def test_official_page_rejects_unknown_batch_and_path(self):
        self.login()
        batch = self.client.get("/official/elective/grablessons?batchId=unknown")
        path = self.client.get("/official/admin/index.html")
        login = self.client.post("/official/auth/login")
        self.assertEqual(batch.status_code, 400)
        self.assertEqual(path.status_code, 404)
        self.assertEqual(login.status_code, 404)

    def test_official_page_proxies_volunteer_options(self):
        self.login()
        upstream = Mock()
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "application/json;charset=UTF-8"}
        upstream.encoding = "utf-8"
        upstream.content = b'{"code":200,"data":[{"grade":"1"}]}'
        with patch.object(main.XsxkTransport, "request", return_value=upstream) as request_fn:
            result = self.client.post(
                "/official/volunteer/list/choose",
                json={"clazzType": "XGKC", "clazzId": "clazz"},
                headers={"batchId": "batch"},
            )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["data"][0]["grade"], "1")
        self.assertEqual(request_fn.call_args.args[:2], ("POST", "/volunteer/list/choose"))
        self.assertEqual(request_fn.call_args.kwargs["headers"]["batchId"], "batch")

    def test_token_login_vpn_requires_credentials(self):
        with patch.object(main, "login_with_token") as token_login:
            result = self.client.post(
                "/api/login_token",
                json={"token": "t", "useVpn": True},
            )
        self.assertEqual(result.status_code, 401)
        self.assertIn("WebVPN", result.json["error"])
        token_login.assert_not_called()

    def test_token_login_vpn_establishes_tunnel(self):
        remote = {"token": "vpn-tok", "student": STUDENT}
        with patch.object(main, "login_with_token", return_value=remote) as token_login, \
             patch.object(main.XsxkTransport, "establish_vpn") as establish:
            result = self.client.post(
                "/api/login_token",
                json={
                    "token": "vpn-tok",
                    "useVpn": True,
                    "loginname": "0001",
                    "password": "pass",
                },
            )
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["use_vpn"])
        establish.assert_called_once_with("0001", "pass")
        token_login.assert_called_once_with("vpn-tok")

    def test_password_login_dual_channels_shared_token(self):
        with patch.object(main, "getCaptcha", return_value=("img", "uuid")), \
             patch.object(main, "solve_captcha", return_value="ab12"), \
             patch.object(main, "login", return_value={"token": "one-token", "student": STUDENT}) as login_fn, \
             patch.object(main.XsxkTransport, "establish_vpn") as establish:
            result = self.client.post(
                "/api/login",
                json={
                    "loginname": "0001",
                    "password": "pass",
                    "channels": ["direct", "vpn"],
                },
            )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["links"]["channels"], ["direct", "vpn"])
        self.assertTrue(result.json["links"]["dual"])
        login_fn.assert_called_once()  # single school login / single token
        establish.assert_called_once_with("0001", "pass")
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context["token"], "one-token")
        self.assertEqual(set(context["transports"]), {"direct", "vpn"})

    def test_queue_creates_job_per_channel_same_token(self):
        self.login(); self.refresh()
        context = next(iter(main._auth_contexts.values()))
        context["channels"] = ["direct", "vpn"]
        context["primary"] = "direct"
        direct = main.XsxkTransport(use_vpn=False)
        vpn = main.XsxkTransport(use_vpn=True)
        context["transports"] = {"direct": direct, "vpn": vpn}
        context["transport"] = direct
        context["token"] = "shared"
        fake = Mock()
        fake.add_job.side_effect = [
            {"id": "j1", "channel": "direct", "status": "waiting"},
            {"id": "j2", "channel": "vpn", "status": "waiting"},
        ]
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "maxAttempts": 3, "intervalMode": "fixed", "minIntervalMs": 50,
                "channels": ["direct", "vpn"],
            })
        self.assertEqual(result.status_code, 201)
        self.assertEqual(len(result.json["jobs"]), 2)
        self.assertEqual(fake.add_job.call_count, 2)
        tokens = {c.kwargs["auth_token"] for c in fake.add_job.call_args_list}
        self.assertEqual(tokens, {"shared"})
        channels = [c.kwargs["channel"] for c in fake.add_job.call_args_list]
        self.assertEqual(channels, ["direct", "vpn"])
        link_groups = {c.kwargs["link_group_id"] for c in fake.add_job.call_args_list}
        self.assertEqual(len(link_groups), 1)
        link_group = link_groups.pop()
        self.assertTrue(link_group)
        fake.finalize_link_group.assert_called_once_with("0001", link_group)

    def test_queue_loads_categories_for_official_page_batch_on_demand(self):
        self.login()
        fake = Mock()
        fake.add_job.return_value = {"id": "job", "status": "waiting"}
        with patch.object(main, "getTeachingClassTypes", return_value=CATEGORIES) as getter, \
             patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
            })

        self.assertEqual(result.status_code, 201)
        getter.assert_called_once_with("token", "batch")
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context["categories"]["batch"], CATEGORIES)

    def test_queue_accepts_and_forwards_selection_options(self):
        self.login(); self.refresh()
        fake = Mock()
        fake.add_job.return_value = {"id": "job", "status": "waiting"}
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "chooseVolunteer": 3, "testClazzId": "test", "needBook": "1",
            })

        self.assertEqual(result.status_code, 201)
        self.assertEqual(fake.add_job.call_args.kwargs["selection_options"], {
            "chooseVolunteer": "3",
            "testClazzId": "test",
            "needBook": "1",
        })

    def test_queue_accepts_and_forwards_alternative_target(self):
        self.login(); self.refresh()
        fake = Mock()
        fake.add_job.return_value = {"id": "job", "status": "waiting"}
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "alternativeToJobId": "existing-job",
            })

        self.assertEqual(result.status_code, 201)
        self.assertEqual(
            fake.add_job.call_args.kwargs["alternative_to_job_id"],
            "existing-job",
        )

    def test_queue_rejects_invalid_alternative_target(self):
        self.login(); self.refresh()
        result = self.client.post("/api/queue", json={
            "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
            "secretVal": "private", "alternativeToJobId": {"id": "job"},
        })
        self.assertEqual(result.status_code, 400)
        self.assertIn("备选任务参数无效", result.json["error"])

    def test_queue_rejects_invalid_selection_options(self):
        self.login(); self.refresh()
        invalid_book = self.client.post("/api/queue", json={
            "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
            "secretVal": "private", "needBook": "yes",
        })
        invalid_volunteer = self.client.post("/api/queue", json={
            "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
            "secretVal": "private", "chooseVolunteer": {"grade": 1},
        })
        self.assertEqual(invalid_book.status_code, 400)
        self.assertEqual(invalid_volunteer.status_code, 400)

    def test_password_login_auto_solves_captcha(self):

        with patch.object(main, "getCaptcha", return_value=("img", "uuid")) as getter, \
             patch.object(main, "solve_captcha", return_value="ab12") as solver, \
             patch.object(main, "login", return_value={"token": "token", "student": STUDENT}) as login_fn:
            result = self.client.post(
                "/api/login",
                json={"loginname": "0001", "password": "pass", "useVpn": False},
            )
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["success"])
        getter.assert_called_once()
        solver.assert_called_once()
        login_fn.assert_called_once_with("0001", "pass", "ab12", "uuid")

    def test_password_login_vpn_establishes_before_captcha(self):
        with patch.object(main.XsxkTransport, "establish_vpn") as establish, \
             patch.object(main, "getCaptcha", return_value=("img", "uuid")) as getter, \
             patch.object(main, "solve_captcha", return_value="ab12"), \
             patch.object(main, "login", return_value={"token": "token", "student": STUDENT}):
            result = self.client.post(
                "/api/login",
                json={"loginname": "0001", "password": "pass", "useVpn": True},
            )
        self.assertEqual(result.status_code, 200)
        establish.assert_called_once_with("0001", "pass")
        getter.assert_called_once()

    def test_password_login_retries_bad_captcha(self):
        login_side = [
            RuntimeError("验证码错误"),
            {"token": "token", "student": STUDENT},
        ]
        with patch.object(main, "getCaptcha", side_effect=[("i1", "u1"), ("i2", "u2")]), \
             patch.object(main, "solve_captcha", side_effect=["bad1", "good"]), \
             patch.object(main, "login", side_effect=login_side) as login_fn:
            result = self.client.post(
                "/api/login",
                json={"loginname": "0001", "password": "pass"},
            )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(login_fn.call_count, 2)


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

    def test_courses_falls_back_to_matching_cache(self):
        self.login(); self.refresh()
        payload = {
            "code": 200,
            "data": {"rows": [{"JXBID": "cached"}], "total": 1},
        }
        request_data = {
            "batchId": "batch",
            "teachingClassType": "XGKC",
            "pageNumber": 2,
            "pageSize": 20,
        }
        with patch.object(main, "getList", side_effect=[payload, None]):
            fresh = self.client.post("/api/courses", json=request_data)
            cached = self.client.post("/api/courses", json=request_data)

        self.assertEqual(fresh.status_code, 200)
        self.assertFalse(fresh.json["cached"])
        self.assertEqual(cached.status_code, 200)
        self.assertTrue(cached.json["cached"])
        self.assertEqual(cached.json["data"], payload)
        self.assertIsInstance(cached.json["cached_at"], int)

    def test_courses_cache_does_not_cross_pagination_keys(self):
        self.login(); self.refresh()
        payload = {"code": 200, "data": {"rows": [], "total": 0}}
        with patch.object(main, "getList", side_effect=[payload, None]):
            self.client.post("/api/courses", json={
                "batchId": "batch", "teachingClassType": "XGKC",
                "pageNumber": 1, "pageSize": 20,
            })
            result = self.client.post("/api/courses", json={
                "batchId": "batch", "teachingClassType": "XGKC",
                "pageNumber": 2, "pageSize": 20,
            })

        self.assertEqual(result.status_code, 502)
        self.assertFalse(result.json["success"])

    def test_courses_business_failure_uses_cache(self):
        self.login(); self.refresh()
        payload = {"code": 200, "data": {"rows": [], "total": 0}}
        request_data = {
            "batchId": "batch", "teachingClassType": "XGKC",
            "pageNumber": 1, "pageSize": 50,
        }
        with patch.object(
            main,
            "getList",
            side_effect=[payload, {"code": 500, "msg": "系统繁忙"}],
        ):
            self.client.post("/api/courses", json=request_data)
            result = self.client.post("/api/courses", json=request_data)

        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["cached"])

    def test_business_failure_is_not_success(self):
        self.login()
        with patch.object(main, "addClass", return_value={"success": False, "submitted": False, "code": 500, "message": "失败"}):
            result = self.client.post("/api/add_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 409)
        self.assertFalse(result.json["success"])

    def test_delete_course_forwards_validated_parameters(self):
        self.login(); self.refresh()
        remote_result = {"success": True, "submitted": True, "code": 200, "message": "已进入退选队列"}
        with patch.object(main, "deleteClass", return_value=remote_result) as deleter:
            result = self.client.post("/api/delete_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["submitted"])
        deleter.assert_called_once_with("token", "batch", "XGKC", "clazz", "secret")

    def test_delete_course_rejects_incomplete_payload(self):
        self.login(); self.refresh()
        with patch.object(main, "deleteClass") as deleter:
            result = self.client.post("/api/delete_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz"
            })
        self.assertEqual(result.status_code, 400)
        self.assertIn("退选参数不完整", result.json["error"])
        deleter.assert_not_called()

    def test_delete_course_rejects_unknown_category(self):
        self.login(); self.refresh()
        with patch.object(main, "deleteClass") as deleter:
            result = self.client.post("/api/delete_course", json={
                "batchId": "batch", "clazzType": "UNKNOWN", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 400)
        self.assertIn("课程类别不可用", result.json["error"])
        deleter.assert_not_called()

    def test_delete_course_rejects_unsupported_tactic(self):
        self.login()
        student = {
            **STUDENT,
            "electiveBatchList": [{
                **STUDENT["electiveBatchList"][0],
                "tacticCode": "02",
                "tacticName": "只选不退",
            }],
        }
        with patch.object(main, "refreshBatchList", return_value={"success": True, "data": {"student": student}}), patch.object(main, "getTeachingClassTypes", return_value=CATEGORIES):
            self.assertEqual(self.client.post("/api/refresh_batch", json={"batchId": "batch"}).status_code, 200)
        with patch.object(main, "deleteClass") as deleter:
            result = self.client.post("/api/delete_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 400)
        self.assertIn("不支持退选", result.json["error"])
        deleter.assert_not_called()

    def test_delete_course_business_failure_is_409(self):
        self.login(); self.refresh()
        with patch.object(main, "deleteClass", return_value={
            "success": False, "submitted": False, "code": 500, "message": "当前不可退选"
        }):
            result = self.client.post("/api/delete_course", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz", "secretVal": "secret"
            })
        self.assertEqual(result.status_code, 409)
        self.assertFalse(result.json["submitted"])

    def test_queue_accepts_fixed_interval_and_offset(self):
        self.login(); self.refresh()
        fake = Mock()
        fake.add_job.return_value = {
            "id": "job", "status": "waiting", "intervalMode": "fixed",
            "firstOffsetMs": 100, "minIntervalMs": 80, "maxIntervalMs": 80,
        }
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "maxAttempts": 5, "intervalMode": "fixed",
                "minIntervalMs": 80, "maxIntervalMs": 999, "firstOffsetMs": 100,
            })
        self.assertEqual(result.status_code, 201)
        kwargs = fake.add_job.call_args.kwargs
        self.assertEqual(kwargs["interval_mode"], "fixed")
        self.assertEqual(kwargs["min_interval_ms"], 80)
        self.assertEqual(kwargs["max_interval_ms"], 80)
        self.assertEqual(kwargs["first_offset_ms"], 100)

    def test_queue_accepts_negative_first_offset(self):
        self.login(); self.refresh()
        fake = Mock()
        fake.add_job.return_value = {
            "id": "job", "status": "waiting", "intervalMode": "fixed",
            "firstOffsetMs": -50, "minIntervalMs": 80, "maxIntervalMs": 80,
        }
        with patch.object(main, "queue_manager", fake):
            result = self.client.post("/api/queue", json={
                "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
                "secretVal": "private", "courseName": "course", "teacher": "teacher",
                "maxAttempts": 5, "intervalMode": "fixed",
                "minIntervalMs": 80, "firstOffsetMs": -50,
            })
        self.assertEqual(result.status_code, 201)
        self.assertEqual(fake.add_job.call_args.kwargs["first_offset_ms"], -50)

    def test_queue_updates_retry_configuration(self):
        self.login()
        fake = Mock()
        fake.update_job_config.return_value = {
            "id": "job", "status": "waiting", "maxAttempts": 5,
            "intervalMode": "fixed", "minIntervalMs": 80,
            "maxIntervalMs": 80, "firstOffsetMs": -50,
        }
        with patch.object(main, "queue_manager", fake):
            result = self.client.patch("/api/queue/job", json={
                "maxAttempts": 5, "intervalMode": "fixed",
                "minIntervalMs": 80, "maxIntervalMs": 999,
                "firstOffsetMs": -50,
            })

        self.assertEqual(result.status_code, 200)
        fake.update_job_config.assert_called_once_with(
            "0001", "job", max_attempts=5, interval_mode="fixed",
            min_interval_ms=80, max_interval_ms=80, first_offset_ms=-50,
        )

    def test_queue_update_rejects_invalid_values_and_state(self):
        self.login()
        invalid = self.client.patch("/api/queue/job", json={
            "maxAttempts": 5, "intervalMode": "random",
            "minIntervalMs": 500, "maxIntervalMs": 100,
        })
        self.assertEqual(invalid.status_code, 400)

        fake = Mock()
        fake.update_job_config.side_effect = ValueError("任务当前状态不可修改")
        with patch.object(main, "queue_manager", fake):
            conflict = self.client.patch("/api/queue/job", json={
                "maxAttempts": 5, "intervalMode": "fixed", "minIntervalMs": 80,
            })
        self.assertEqual(conflict.status_code, 409)
        self.assertIn("当前状态不可修改", conflict.json["error"])

    def test_queue_rejects_bad_offset(self):

        self.login(); self.refresh()
        result = self.client.post("/api/queue", json={
            "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
            "secretVal": "private", "courseName": "course", "teacher": "teacher",
            "maxAttempts": 5, "minIntervalMs": 50, "maxIntervalMs": 100,
            "firstOffsetMs": 999999,
        })
        self.assertEqual(result.status_code, 400)
        too_neg = self.client.post("/api/queue", json={
            "batchId": "batch", "clazzType": "XGKC", "clazzId": "clazz",
            "secretVal": "private", "courseName": "course", "teacher": "teacher",
            "maxAttempts": 5, "minIntervalMs": 50, "maxIntervalMs": 100,
            "firstOffsetMs": -999999,
        })
        self.assertEqual(too_neg.status_code, 400)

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


    def test_switch_transport_to_vpn_shares_token(self):
        self.login()
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context.get("channels"), ["direct"])
        self.assertEqual(context.get("token"), "token")
        with patch.object(main, "login") as relogin, \
             patch.object(main, "login_with_token", return_value={"token": "token", "student": STUDENT}) as probe, \
             patch.object(main.XsxkTransport, "establish_vpn") as establish:
            result = self.client.post("/api/switch_transport", json={
                "useVpn": True, "password": "pass"
            })
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json["success"])
        self.assertTrue(result.json["use_vpn"])
        establish.assert_called_once()
        probe.assert_called_once_with("token")
        relogin.assert_not_called()
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context.get("token"), "token")
        self.assertEqual(context.get("channels"), ["vpn"])
        self.assertEqual(context.get("primary"), "vpn")

    def test_switch_transport_add_dual_channels(self):
        self.login()
        with patch.object(main, "login") as relogin, \
             patch.object(main, "login_with_token", return_value={"token": "token", "student": STUDENT}), \
             patch.object(main.XsxkTransport, "establish_vpn") as establish:
            result = self.client.post(
                "/api/switch_transport",
                json={"channels": ["direct", "vpn"], "password": "pass"},
            )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["links"]["channels"], ["direct", "vpn"])
        establish.assert_called_once()
        relogin.assert_not_called()
        context = next(iter(main._auth_contexts.values()))
        self.assertEqual(context["token"], "token")
        self.assertEqual(sorted(context["channels"]), ["direct", "vpn"])
        self.assertIn("direct", context["transports"])
        self.assertIn("vpn", context["transports"])

    def test_switch_transport_add_vpn_requires_password(self):
        self.login()
        result = self.client.post("/api/switch_transport", json={"channels": ["direct", "vpn"]})
        self.assertEqual(result.status_code, 400)
        self.assertTrue(result.json.get("need_password") or "密码" in result.json.get("error", ""))

    def test_school_websocket_lifecycle_and_success_callback(self):
        transport = main.XsxkTransport()
        context = {
            "token": "school-token",
            "student": STUDENT,
            "transport": transport,
            "primary": "direct",
        }
        client = Mock()
        client.status.return_value = {
            "enabled": True,
            "connected": True,
            "channel": "direct",
            "last_error": None,
            "last_message_at": 123,
        }
        queue = Mock()
        with patch.object(main, "SchoolWebSocketClient", return_value=client) as constructor, \
             patch.object(main, "queue_manager", queue):
            main._start_context_websocket(context, force=True)
            callback = constructor.call_args.kwargs["on_success"]
            callback("clazz", "course", "选课成功:course", {})
            self.assertEqual(main._context_websocket_status(context)["connected"], True)
            main._stop_context_websocket(context)

        client.start.assert_called_once_with()
        queue.confirm_from_websocket.assert_called_once_with(
            "0001", "clazz", "选课成功:course"
        )
        client.stop.assert_called_once_with()

    def test_switch_transport_reconnects_school_websocket(self):
        self.login()
        context = next(iter(main._auth_contexts.values()))
        websocket_client = Mock(spec=main.SchoolWebSocketClient)
        context["websocket"] = websocket_client
        with patch.object(main, "login_with_token", return_value={"token": "token", "student": STUDENT}), \
             patch.object(main.XsxkTransport, "establish_vpn"):
            result = self.client.post(
                "/api/switch_transport",
                json={"useVpn": True, "password": "pass"},
            )

        self.assertEqual(result.status_code, 200)
        websocket_client.update_connection.assert_called_once_with(
            "token", context["transport"]
        )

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
