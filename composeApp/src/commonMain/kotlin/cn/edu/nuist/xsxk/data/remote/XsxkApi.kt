package cn.edu.nuist.xsxk.data.remote

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.CoursePage
import cn.edu.nuist.xsxk.domain.model.LoginSession
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.model.SelectionOptions
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import cn.edu.nuist.xsxk.platform.PlatformCrypto
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

class XsxkApi(
    private val transport: HttpTransport,
    private val parser: XsxkResponseParser = XsxkResponseParser(),
    private val json: Json = Json { ignoreUnknownKeys = true },
) {
    fun browserHeaders(extra: Map<String, String> = emptyMap()): Map<String, String> {
        val origin = transport.config.baseUrl.substringBeforeLast("/xsxk")
        return mapOf(
            "User-Agent" to (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
            "Accept" to "application/json, text/plain, */*",
            "Accept-Language" to "zh-CN,zh;q=0.9,en;q=0.8",
            "Origin" to origin,
            "Referer" to "${transport.config.baseUrl}/elective/index.html",
        ) + extra
    }

    suspend fun getServerTime(): Pair<Long?, Int?> = runCatching {
        val response = transport.postForm(
            path = "/web/now",
            headers = browserHeaders(),
            timeoutMs = BehaviorConstants.timeSyncTimeoutMs,
        )
        if (!response.ok) null to null else parser.parseServerTime(response.body)
    }.getOrDefault(null to null)

    suspend fun getCaptcha(): Pair<String, String> {
        val response = transport.postForm("/auth/captcha", browserHeaders())
        if (!response.ok) error("获取验证码失败: HTTP ${response.status}")
        return parser.parseCaptcha(response, transport.config.useVpn)
    }

    suspend fun getAesKey(): String {
        val response = transport.get(
            path = "/profile/index.html",
            headers = browserHeaders(
                mapOf("Accept" to "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"),
            ),
        )
        if (!response.ok) error("获取 AES 密钥失败: HTTP ${response.status}")
        return parser.parseAesKey(response.body)
    }

    suspend fun login(
        loginName: String,
        password: String,
        captcha: String,
        uuid: String,
    ): LoginSession {
        require(listOf(loginName, password, captcha, uuid).all(String::isNotBlank)) {
            "登录参数不完整"
        }
        val encryptedPassword = PlatformCrypto.aesEcbPkcs7Base64(password, getAesKey())
        val response = transport.postForm(
            path = "/auth/login",
            headers = browserHeaders(
                mapOf(
                    "Content-Type" to "application/x-www-form-urlencoded",
                    "Referer" to "${transport.config.baseUrl}/profile/index.html",
                ),
            ),
            form = mapOf(
                "loginname" to loginName,
                "password" to encryptedPassword,
                "captcha" to captcha,
                "uuid" to uuid,
            ),
        )
        if (!response.ok) error("登录请求失败: HTTP ${response.status}")
        return parser.parseLoginSession(response.body).copy(channel = transport.config.channel)
    }

    suspend fun loginWithToken(rawToken: String): LoginSession {
        val token = rawToken.trim()
        require(token.isNotEmpty()) { "令牌不能为空" }
        val htmlHeaders = browserHeaders(
            mapOf("Accept" to "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"),
        )
        val batchId = runCatching {
            val profile = transport.get("/profile/index.html", htmlHeaders)
            if (profile.ok) parser.parseProfileBatchId(profile.body) else null
        }.getOrNull()
        val response = transport.postForm(
            path = "/elective/user",
            headers = authenticatedHeaders(token),
            form = batchId?.let { mapOf("batchId" to it) }.orEmpty(),
        )
        if (!response.ok) error("令牌登录失败: HTTP ${response.status}")
        return parser.parseTokenSession(response.body, token, transport.config.channel)
    }

    suspend fun refreshBatch(token: String, batchId: String): RemoteResult = runCatching {
        parser.parseRemoteResult(
            transport.postForm(
                path = "/elective/user",
                headers = authenticatedHeaders(token),
                form = mapOf("batchId" to batchId),
            ),
        ).copy(submitted = false)
    }.getOrElse { failure("刷新批次失败: ${it.message}") }

    suspend fun getCourses(
        token: String,
        batchId: String,
        teachingClassType: String,
        pageNumber: Int = 1,
        pageSize: Int = 100,
        clazzId: String? = null,
    ): CoursePage {
        val payload = buildJsonObject {
            put("teachingClassType", teachingClassType)
            put("pageNumber", pageNumber)
            put("pageSize", pageSize)
            put("orderBy", "")
            put("campus", "01")
            put("SFYX", "2")
            clazzId?.takeIf(String::isNotBlank)?.let { put("JXBID", it) }
        }
        val response = transport.postJson(
            path = "/elective/clazz/list",
            headers = authenticatedHeaders(
                token,
                batchId,
                mapOf("Content-Type" to "application/json"),
            ),
            body = json.encodeToString(kotlinx.serialization.json.JsonObject.serializer(), payload),
        )
        if (!response.ok) error("获取课程失败: HTTP ${response.status}")
        return parser.parseCoursePage(response.body)
    }

    suspend fun getTeachingClassTypes(
        token: String,
        batchId: String,
    ): List<TeachingClassType> {
        val response = transport.get(
            path = "/elective/grablessons",
            headers = browserHeaders(
                mapOf(
                    "Authorization" to token,
                    "Cookie" to "Authorization=$token",
                    "Accept" to "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                ),
            ),
            params = mapOf("batchId" to batchId),
        )
        if (!response.ok) error("获取课程类别失败: HTTP ${response.status}")
        return parser.parseTeachingClassTypes(response.body, batchId)
    }

    suspend fun addClass(
        token: String,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
        options: SelectionOptions? = null,
    ): RemoteResult = submitClassMutation(
        path = "/elective/clazz/add",
        failurePrefix = "选课请求失败",
        token = token,
        batchId = batchId,
        clazzType = clazzType,
        clazzId = clazzId,
        secretVal = secretVal,
        options = options,
    )

    suspend fun deleteClass(
        token: String,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
    ): RemoteResult = submitClassMutation(
        path = "/elective/clazz/del",
        failurePrefix = "退选请求失败",
        token = token,
        batchId = batchId,
        clazzType = clazzType,
        clazzId = clazzId,
        secretVal = secretVal,
    )

    suspend fun getSelectedClasses(token: String, batchId: String): RemoteResult = runCatching {
        parser.parseRemoteResult(
            transport.postForm(
                path = "/elective/select",
                headers = authenticatedHeaders(token, batchId),
            ),
        ).copy(submitted = false)
    }.getOrElse { failure("查询已选课程失败: ${it.message}") }

    private suspend fun submitClassMutation(
        path: String,
        failurePrefix: String,
        token: String,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
        options: SelectionOptions? = null,
    ): RemoteResult = runCatching {
        val form = linkedMapOf(
            "clazzType" to clazzType,
            "clazzId" to clazzId,
            "secretVal" to secretVal,
        )
        options?.chooseVolunteer?.takeIf(String::isNotBlank)?.let { form["chooseVolunteer"] = it }
        options?.testClazzId?.takeIf(String::isNotBlank)?.let { form["testClazzId"] = it }
        options?.needBook?.takeIf(String::isNotBlank)?.let { form["needBook"] = it }
        parser.parseRemoteResult(
            transport.postForm(
                path = path,
                headers = authenticatedHeaders(token, batchId),
                form = form,
            ),
        )
    }.getOrElse { failure("$failurePrefix: ${it.message}") }

    private fun authenticatedHeaders(
        token: String,
        batchId: String? = null,
        extra: Map<String, String> = emptyMap(),
    ): Map<String, String> = browserHeaders(
        mapOf(
            "Authorization" to token,
            "Content-Type" to "application/x-www-form-urlencoded",
        ) + (batchId?.let { mapOf("batchid" to it) }.orEmpty()) + extra,
    )

    private fun failure(message: String): RemoteResult = RemoteResult(
        success = false,
        submitted = false,
        retryable = true,
        authExpired = false,
        message = message,
    )
}
