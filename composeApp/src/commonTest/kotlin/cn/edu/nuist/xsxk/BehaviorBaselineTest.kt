package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.data.remote.FixtureTransport
import cn.edu.nuist.xsxk.data.remote.RawHttpResponse
import cn.edu.nuist.xsxk.data.remote.SchoolMessageParser
import cn.edu.nuist.xsxk.data.remote.XsxkApi
import cn.edu.nuist.xsxk.data.remote.XsxkResponseParser
import cn.edu.nuist.xsxk.data.remote.XsxkTransportConfig
import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.JobStateMachine
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.RemoteResultClassifier
import cn.edu.nuist.xsxk.domain.model.SelectionOptions
import cn.edu.nuist.xsxk.domain.usecase.QueueEngine
import cn.edu.nuist.xsxk.domain.usecase.ServerClock
import cn.edu.nuist.xsxk.platform.PlatformCrypto
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.test.runTest

class BehaviorBaselineTest {
    private val parser = XsxkResponseParser()

    @Test
    fun stateMachineMatchesPythonBaseline() {
        assertEquals(
            setOf(
                JobStatus.WAITING,
                JobStatus.PREPARING,
                JobStatus.SUBMITTING,
                JobStatus.RETRY_WAIT,
                JobStatus.SUBMITTED,
            ),
            JobStateMachine.active,
        )
        assertEquals(
            setOf(
                JobStatus.SELECTED,
                JobStatus.UNCONFIRMED,
                JobStatus.NEEDS_CONFIRMATION,
                JobStatus.AUTH_EXPIRED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
            ),
            JobStateMachine.terminal,
        )
        assertEquals(
            listOf("暂未开始", "系统繁忙", "稍后", "队列拥堵", "请求频繁", "超时"),
            BehaviorConstants.retryableMessages,
        )
    }

    @Test
    fun transportUrlsMatchPythonBaseline() {
        val direct = XsxkTransportConfig(useVpn = false)
        val vpn = XsxkTransportConfig(useVpn = true)
        assertEquals(
            "https://xsxk.nuist.edu.cn/xsxk/web/now",
            direct.url("/web/now"),
        )
        assertTrue(vpn.url("/web/now").endsWith("/xsxk/web/now?enlink-vpn"))
    }

    @Test
    fun fixtureTransportPreservesChannelConfiguration() = runTest {
        val transport = FixtureTransport(XsxkTransportConfig(useVpn = true)) { method, path, _, _ ->
            RawHttpResponse(200, "{\"method\":\"$method\",\"path\":\"$path\"}")
        }
        assertTrue(transport.config.useVpn)
        assertTrue(transport.postForm("/web/now").body.contains("POST"))
    }

    @Test
    fun remoteResultClassifiesBaselineMessages() {
        data class Case(
            val code: Int,
            val message: String,
            val submitted: Boolean,
            val retryable: Boolean,
            val authExpired: Boolean,
        )

        val cases = listOf(
            Case(200, "选课成功", true, false, false),
            Case(500, "本轮次选课暂未开始", false, true, false),
            Case(500, "系统繁忙，请稍后重试", false, true, false),
            Case(500, "登录失效，请重新登录", false, false, true),
            Case(301, "请完成志愿确认", false, false, false),
            Case(500, "教学班不存在", false, false, false),
        )
        cases.forEach { case ->
            val result = RemoteResultClassifier.classify(200, case.code, case.message)
            assertEquals(case.submitted, result.submitted, case.message)
            assertEquals(case.retryable, result.retryable, case.message)
            assertEquals(case.authExpired, result.authExpired, case.message)
        }
    }

    @Test
    fun responseParserHandlesBaselineShapes() {
        val coursePage = parser.parseCoursePage(
            """
            {
              "code": 200,
              "msg": "成功",
              "data": {
                "total": 1,
                "pageNumber": 1,
                "pageSize": 10,
                "rows": [
                  {
                    "KCH": "CS101",
                    "KCM": "测试课程A",
                    "JXBID": "clazz-001",
                    "SKJS": "教师甲",
                    "secretVal": "REDACTED_SECRET_A"
                  }
                ]
              }
            }
            """.trimIndent(),
        )
        assertEquals("clazz-001", coursePage.rows.single().clazzId)

        val groupedPage = parser.parseCoursePage(
            """
            {"code":200,"data":{"total":1,"rows":[{
              "KCH":"CS102","KCM":"分组课程","tcList":[
                {"JXBID":"clazz-102-a","SKJS":"教师乙"},
                {"JXBID":"clazz-102-b","SKJS":"教师丙"}
              ]
            }]}}
            """.trimIndent(),
        )
        assertEquals(1, groupedPage.total)
        assertEquals(listOf("clazz-102-a", "clazz-102-b"), groupedPage.rows.map { it.clazzId })
        assertTrue(groupedPage.rows.all { it.courseCode == "CS102" && it.courseName == "分组课程" })

        val html = """
            <script>
            grablessonsVue.lcParam.currentBatch = {
              "code": "202401",
              "menuList": [
                {"teachingClassType": "TJKC", "displayName": "推荐课程"},
                {"teachingClassType": "XGKC", "displayName": "选公课程"},
                {"teachingClassType": "UNSUPPORTED", "displayName": "不支持"}
              ]
            };
            </script>
        """.trimIndent()
        assertEquals(
            listOf("TJKC", "XGKC"),
            parser.parseTeachingClassTypes(html, "202401").map { it.teachingClassType },
        )
        assertNull(parser.parseProfileBatchId("no batch here"))
        assertEquals(
            "202401",
            parser.parseProfileBatchId("""<script>var batch = {"code":"202401"};</script>"""),
        )
    }

    @Test
    fun courseStatusFieldsMatchPythonBaseline() {
        val course = parser.parseCoursePage(
            """
            {"code":200,"data":{"rows":[{
              "JXBID":"clazz-selected-1","SFYX":"1","SFYM":"0","SFCT":"1","SFKT":"0",
              "BKXYY":"与已选课程时间冲突","SKJSZC":"教师甲","YPSJDD":"教1-101","YXRS":12,"KRL":40
            }]}}
            """.trimIndent(),
        ).rows.single()

        assertTrue(course.isSelected)
        assertEquals(false, course.fullFlag)
        assertTrue(course.isConflict)
        assertFalse(course.canWithdraw)
        assertEquals("教师甲", course.teacher)
        assertEquals("教1-101", course.teachingPlace)
        assertEquals(12, course.selectedCount)
        assertEquals(40, course.capacity)
    }

    @Test
    fun platformCryptoMatchesPythonBaseline() {
        assertEquals(
            "rmA8ZQEXu6eT2FIpXLr4yw==",
            PlatformCrypto.aesEcbPkcs7Base64("password", "1234567890abcdef"),
        )
        assertEquals(
            "YQk+IppJFk+ZQt46ZdcMsw==",
            PlatformCrypto.aesCbcPkcs7Base64(
                plaintext = "secret",
                key = "0123456789abcdef",
                iv = "fedcba9876543210",
            ),
        )
    }

    @Test
    fun apiLoginMatchesRequestAndResponseContract() = runTest {
        val requestBodies = mutableListOf<String>()
        val transport = FixtureTransport { _, path, _, body ->
            requestBodies += body.orEmpty()
            when (path) {
                "/profile/index.html" -> RawHttpResponse(
                    200,
                    "<script>loginVue.loginForm.aesKey = '1234567890abcdef';</script>",
                    "text/html",
                )
                "/auth/login" -> RawHttpResponse(
                    200,
                    """
                    {
                      "code": 200,
                      "data": {
                        "token": "REDACTED_TOKEN",
                        "student": {
                          "XM": "测试学生",
                          "XH": "20240001",
                          "electiveBatchList": []
                        }
                      }
                    }
                    """.trimIndent(),
                )
                else -> error("unexpected path: $path")
            }
        }
        val session = XsxkApi(transport).login(
            loginName = "20240001",
            password = "password",
            captcha = "Ab12",
            uuid = "captcha-uuid-001",
        )
        assertEquals("REDACTED_TOKEN", session.token)
        assertEquals("20240001", session.student.studentId)
        assertTrue(requestBodies.last().contains("password=rmA8ZQEXu6eT2FIpXLr4yw=="))
        assertFalse(requestBodies.last().contains("password=password"))
    }

    @Test
    fun apiForwardsCourseAndSelectionContracts() = runTest {
        val requests = mutableListOf<Pair<String, String>>()
        val transport = FixtureTransport { _, path, _, body ->
            requests += path to body.orEmpty()
            when (path) {
                "/elective/clazz/list" -> RawHttpResponse(
                    200,
                    """
                    {"code":200,"data":{"total":1,"rows":[
                      {"KCH":"CS101","KCM":"测试课程A","JXBID":"clazz-001","SKJS":"教师甲"}
                    ]}}
                    """.trimIndent(),
                )
                "/elective/clazz/add" -> RawHttpResponse(
                    200,
                    "{" + "\"code\":500,\"msg\":\"本轮次选课暂未开始\"" + "}",
                )
                else -> error("unexpected path: $path")
            }
        }
        val api = XsxkApi(transport)
        val page = api.getCourses(
            token = "REDACTED_TOKEN",
            batchId = "202401",
            teachingClassType = "XGKC",
            pageNumber = 3,
            pageSize = 20,
            clazzId = "clazz-001",
        )
        assertEquals("clazz-001", page.rows.single().clazzId)
        val courseBody = requests.first().second
        assertTrue(courseBody.contains("\"pageNumber\":3"))
        assertTrue(courseBody.contains("\"pageSize\":20"))
        assertTrue(courseBody.contains("\"JXBID\":\"clazz-001\""))

        val result = api.addClass(
            token = "REDACTED_TOKEN",
            batchId = "202401",
            clazzType = "XGKC",
            clazzId = "clazz-001",
            secretVal = "REDACTED_SECRET",
            options = SelectionOptions(
                chooseVolunteer = "2",
                testClazzId = "clazz-test",
                needBook = "1",
            ),
        )
        assertTrue(result.retryable)
        val selectionBody = requests.last().second
        assertTrue(selectionBody.contains("chooseVolunteer=2"))
        assertTrue(selectionBody.contains("testClazzId=clazz-test"))
        assertTrue(selectionBody.contains("needBook=1"))
    }

    @Test
    fun apiForwardsWithdrawalContract() = runTest {
        var requestBody = ""
        var batchId = ""
        val api = XsxkApi(FixtureTransport { _, path, headers, body ->
            assertEquals("/elective/clazz/del", path)
            requestBody = body.orEmpty()
            batchId = headers["batchid"].orEmpty()
            RawHttpResponse(200, """{"code":200,"msg":"退选成功"}""")
        })

        val result = api.deleteClass(
            token = "REDACTED_TOKEN",
            batchId = "202401",
            clazzType = "XGKC",
            clazzId = "clazz-selected-1",
            secretVal = "REDACTED_SECRET",
        )

        assertTrue(result.submitted)
        assertEquals("202401", batchId)
        assertEquals("clazzType=XGKC&clazzId=clazz-selected-1&secretVal=REDACTED_SECRET", requestBody)
    }

    @Test
    fun webVpnKeyParserMatchesBaseline() {
        val html = """
            <script>
            var indexConfig = {"key":"0123456789abcdef","title":"WebVPN SSO"};
            </script>
        """.trimIndent()
        assertEquals("0123456789abcdef", parser.parseWebVpnKey(html))
    }

    @Test
    fun serverClockUsesLowestUncertaintySampleAndExpires() = runTest {
        val wallTimes = ArrayDeque(listOf(1_000L, 1_100L, 2_000L, 2_020L, 3_000L, 3_060L, 4_000L))
        val serverTimes = ArrayDeque(listOf(1_150L, 2_110L, 3_130L))
        var monotonicMs = 0L
        val clock = ServerClock(
            timeGetter = { serverTimes.removeFirst() to 128 },
            wallNowMs = { wallTimes.removeFirst() },
            monotonicNowMs = { monotonicMs },
            defaultSamples = 3,
            sampleDelayMs = 0,
        )
        assertTrue(clock.sync(force = true))
        assertEquals(10, clock.estimate.value?.uncertaintyMs)
        assertEquals(100.0, clock.estimate.value?.offsetMs)
        assertEquals(4_100L, clock.nowMs())
        monotonicMs = 120_001L
        assertFalse(clock.ready())
        assertNull(clock.nowMs())
    }

    @Test
    fun schoolWebSocketParserMatchesHeartbeatAndSuccessContracts() {
        val websocketParser = SchoolMessageParser()
        assertNull(websocketParser.parse("""{"code":200,"data":"heart","msg":""}"""))
        val success = websocketParser.parse(
            """
            {
              "code": 200,
              "msg": "选课成功: 测试课程A",
              "data": {
                "xkjgList": [
                  {"teachingClassID":"clazz-001","KCM":"测试课程A"}
                ]
              }
            }
            """.trimIndent(),
        )
        assertEquals("clazz-001", success?.clazzId)
        assertEquals("测试课程A", success?.courseName)
        assertNull(
            websocketParser.parse(
                """{"code":500,"msg":"选课失败","data":{"clazzId":"clazz-001"}}""",
            ),
        )
    }

    @Test
    fun queueEngineRetriesSubmitsAndConfirms() = runTest {
        var submitCount = 0
        var prepareCount = 0
        var currentTime = 1_970_000L
        val engine = QueueEngine(
            submitter = { _, _, _, _, _, _, _ ->
                submitCount += 1
                if (submitCount == 1) {
                    RemoteResultClassifier.classify(200, 500, "系统繁忙，请稍后重试")
                } else {
                    RemoteResultClassifier.classify(200, 200, "选课成功")
                }
            },
            selectedChecker = { _, _, _, _ -> true },
            nowMs = { currentTime },
        )
        val job = engine.addJob(
            id = "job-1",
            owner = "20240001",
            authToken = "REDACTED_TOKEN",
            batchId = "202401",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = 2_000_000L,
            clazzType = "XGKC",
            clazzId = "clazz-001",
            secretVal = "REDACTED_SECRET_OLD",
            courseName = "测试课程A",
            teacher = "教师甲",
            maxAttempts = 3,
            minIntervalMs = 50,
            maxIntervalMs = 50,
        )

        engine.processDueJobs { _, _, _, _ ->
            prepareCount += 1
            "REDACTED_SECRET_A"
        }
        assertEquals(1, prepareCount)
        assertTrue(engine.listJobs("20240001").single().prepared)

        currentTime = 2_000_000L
        engine.processDueJobs { _, _, _, _ -> error("should not prepare twice") }
        assertEquals(JobStatus.RETRY_WAIT, engine.listJobs("20240001").single().status)

        currentTime += 50
        engine.processDueJobs { _, _, _, _ -> error("should not prepare twice") }
        assertEquals(JobStatus.SUBMITTED, engine.listJobs("20240001").single().status)

        engine.processDueJobs { _, _, _, _ -> error("should not prepare twice") }
        val final = engine.listJobs("20240001").single()
        assertEquals(JobStatus.SELECTED, final.status)
        assertEquals("polling", final.confirmationSource)
        assertFalse(engine.hasActiveJobs())
    }

    @Test
    fun queueRecoveryNeverRepeatsAnInFlightSubmission() = runTest {
        var currentTime = 2_000_000L
        var submissions = 0
        val original = QueueEngine(
            submitter = { _, _, _, _, _, _, _ ->
                submissions += 1
                RemoteResultClassifier.classify(200, 200, "选课成功")
            },
            selectedChecker = { _, _, _, _ -> false },
            nowMs = { currentTime },
        )
        val job = original.addJob(
            id = "recover-1",
            owner = "20240001",
            authToken = "REDACTED_TOKEN_OLD",
            batchId = "202401",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime,
            clazzType = "XGKC",
            clazzId = "clazz-001",
            secretVal = "REDACTED_SECRET",
            courseName = "测试课程A",
            teacher = "教师甲",
            maxAttempts = 3,
            minIntervalMs = 50,
            maxIntervalMs = 50,
        )
        original.markPreparing(job.id)
        original.markPrepared(job.id, "REDACTED_SECRET_FRESH")
        original.markSubmitting(job.id)

        val snapshot = original.snapshots("20240001").single()
        val recovered = QueueEngine(
            submitter = { _, _, _, _, _, _, _ ->
                submissions += 1
                RemoteResultClassifier.classify(200, 200, "选课成功")
            },
            selectedChecker = { _, _, _, _ -> true },
            nowMs = { currentTime },
        )
        val restored = recovered.restore(snapshot, "REDACTED_TOKEN_NEW")
        assertEquals(JobStatus.SUBMITTED, restored.status)

        recovered.processDueJobs { _, _, _, _ -> error("submitted job must not prepare again") }
        assertEquals(0, submissions)
        assertEquals(JobStatus.SELECTED, recovered.listJobs("20240001").single().status)
    }
}
