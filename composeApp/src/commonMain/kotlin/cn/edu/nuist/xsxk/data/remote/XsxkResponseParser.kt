package cn.edu.nuist.xsxk.data.remote

import cn.edu.nuist.xsxk.domain.model.BatchInfo
import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.CourseClass
import cn.edu.nuist.xsxk.domain.model.CoursePage
import cn.edu.nuist.xsxk.domain.model.LoginSession
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.model.RemoteResultClassifier
import cn.edu.nuist.xsxk.domain.model.StudentProfile
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull

class XsxkResponseParser(
    private val json: Json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    },
) {
    fun parseServerTime(body: String): Pair<Long?, Int?> {
        val root = parseObject(body) ?: return null to null
        if (root.code() != 200) return null to null
        val data = root["data"].asObject() ?: return null to null
        return data["currentTime"]?.jsonPrimitive?.longOrNull to
            data["onlineCount"]?.jsonPrimitive?.intOrNull
    }

    fun parseCaptcha(response: RawHttpResponse, useVpn: Boolean): Pair<String, String> {
        val prefix = response.body.trimStart().take(80).lowercase()
        if ("text/html" in response.contentType.lowercase() ||
            prefix.startsWith("<!doctype") ||
            prefix.startsWith("<html")
        ) {
            val hint = if (useVpn) "（若使用 WebVPN，请先完成 VPN 登录再获取验证码）" else ""
            error("验证码接口返回了网页而非 JSON$hint")
        }
        val root = parseObject(response.body) ?: error("验证码响应不是有效 JSON")
        if (root.code() != 200) error(root.message() ?: "获取验证码失败")
        val data = root["data"].asObject() ?: error("验证码响应缺少图片或 UUID")
        val captcha = data["captcha"]?.jsonPrimitive?.contentOrNull
        val uuid = data["uuid"]?.jsonPrimitive?.contentOrNull
        if (captcha.isNullOrBlank() || uuid.isNullOrBlank()) {
            error("验证码响应缺少图片或 UUID")
        }
        if ("base64" !in captcha.lowercase() && captcha.length < 32) {
            error("验证码图片数据异常")
        }
        return captcha to uuid
    }

    fun parseProfileBatchId(html: String): String? {
        if (html.isBlank()) return null
        val markerIndex = html.indexOf("var batch").takeIf { it >= 0 }
            ?: Regex("""var\s+batch\s*=""").find(html)?.range?.first
            ?: return null
        val objectIndex = html.indexOf('{', markerIndex).takeIf { it >= 0 } ?: return null
        return parseLeadingObject(html.substring(objectIndex))
            ?.get("code")
            ?.jsonPrimitive
            ?.contentOrNull
            ?.takeIf(String::isNotBlank)
    }

    fun parseAesKey(html: String): String {
        val key = Regex("""loginVue\.loginForm\.aesKey\s*=\s*['\"]([^'\"]+)['\"]""")
            .find(html)
            ?.groupValues
            ?.get(1)
            ?: error("未在登录页面找到 AES 密钥")
        if (key.encodeToByteArray().size !in setOf(16, 24, 32)) {
            error("登录页面返回的 AES 密钥长度无效")
        }
        return key
    }

    fun parseTeachingClassTypes(html: String, batchId: String): List<TeachingClassType> {
        val markerIndex = html.indexOf("grablessonsVue.lcParam.currentBatch")
            .takeIf { it >= 0 }
            ?: error("选课页面缺少当前批次配置")
        val objectIndex = html.indexOf('{', markerIndex).takeIf { it >= 0 }
            ?: error("当前批次配置格式无效")
        val batch = parseLeadingObject(html.substring(objectIndex))
            ?: error("无法解析当前批次配置")
        if (batch["code"]?.jsonPrimitive?.contentOrNull != batchId) {
            error("校方页面返回的当前批次与请求不一致")
        }
        val menu = batch["menuList"] as? JsonArray ?: error("当前批次缺少课程类别")
        return menu.mapNotNull { item ->
            val type = item.asObject()
                ?.get("teachingClassType")
                ?.jsonPrimitive
                ?.contentOrNull
            val name = item.asObject()
                ?.get("displayName")
                ?.jsonPrimitive
                ?.contentOrNull
            if (type in BehaviorConstants.supportedTeachingClassTypes && !name.isNullOrBlank()) {
                TeachingClassType(type.orEmpty(), name)
            } else {
                null
            }
        }.ifEmpty { error("当前批次没有本应用支持的课程类别") }
    }

    fun parseLoginSession(body: String): LoginSession {
        val root = parseObject(body) ?: error("登录响应不是有效 JSON")
        if (root.code() != 200) error(root.message() ?: "登录失败")
        val data = root["data"].asObject() ?: error("登录响应缺少令牌")
        val token = data["token"]?.jsonPrimitive?.contentOrNull?.takeIf(String::isNotBlank)
            ?: error("登录响应缺少令牌")
        return LoginSession(
            token = token,
            student = parseStudent(data["student"].asObject() ?: JsonObject(emptyMap())),
        )
    }

    fun parseTokenSession(
        body: String,
        token: String,
        channel: ChannelKind,
    ): LoginSession {
        val root = parseObject(body) ?: error("令牌登录响应不是有效 JSON")
        if (root.code() != 200) error(root.message() ?: "令牌无效或已过期")
        val payload = root["data"].asObject() ?: error("令牌登录响应缺少用户数据")
        val student = payload["student"].asObject() ?: error("令牌登录响应缺少学生信息")
        val profile = parseStudent(student)
        if (profile.studentId.isBlank()) error("令牌登录响应缺少学号")
        return LoginSession(token = token, student = profile, channel = channel)
    }

    fun parseWebVpnKey(html: String): String {
        val config = Regex("""indexConfig\s*=\s*\{.*?\}""", RegexOption.DOT_MATCHES_ALL)
            .find(html)
            ?.value
            ?: error("未在 WebVPN 登录页找到配置")
        return Regex("""['\"]key['\"]\s*:\s*['\"]([^'\"\\]+)['\"]""")
            .find(config)
            ?.groupValues
            ?.get(1)
            ?: error("未在 WebVPN 登录页找到 SSO 密钥")
    }

    fun parseStudent(student: JsonObject): StudentProfile {
        val batches = (student["electiveBatchList"] as? JsonArray).orEmpty().mapNotNull { item ->
            val batch = item.asObject() ?: return@mapNotNull null
            val code = batch["code"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            BatchInfo(
                code = code,
                name = batch["name"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                canSelect = batch["canSelect"]?.jsonPrimitive?.contentOrNull == "1",
                tacticCode = batch["tacticCode"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                beginTime = batch["beginTime"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                endTime = batch["endTime"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            )
        }
        return StudentProfile(
            studentId = student["XH"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            name = student["XM"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            batches = batches,
        )
    }

    fun parseCoursePage(body: String): CoursePage {
        val root = parseObject(body) ?: error("课程列表响应不是有效 JSON")
        if (root.code() != 200) error(root.message() ?: "课程列表失败")
        val data = root["data"].asObject() ?: JsonObject(emptyMap())
        val rows = (data["rows"] as? JsonArray).orEmpty().flatMap(::parseCourseRows)
        return CoursePage(
            total = data["total"]?.jsonPrimitive?.intOrNull ?: rows.size,
            pageNumber = data["pageNumber"]?.jsonPrimitive?.intOrNull ?: 1,
            pageSize = data["pageSize"]?.jsonPrimitive?.intOrNull ?: rows.size,
            rows = rows,
        )
    }

    fun parseRemoteResult(response: RawHttpResponse): RemoteResult {
        val root = parseObject(response.body)
        return RemoteResultClassifier.classify(
            httpStatus = response.status,
            code = root?.code(),
            message = root?.message(),
            dataJson = root?.get("data")?.toString(),
            bodyIsJson = root != null,
        )
    }

    fun findClassById(dataJson: String?, clazzId: String): Boolean {
        if (dataJson.isNullOrBlank()) return false
        val root = runCatching { json.parseToJsonElement(dataJson) }.getOrNull() ?: return false
        return findClass(root, clazzId) != null
    }

    fun parseSelectedCourses(dataJson: String?): List<CourseClass> {
        if (dataJson.isNullOrBlank()) return emptyList()
        val element = runCatching { json.parseToJsonElement(dataJson) }.getOrNull() ?: return emptyList()
        return when (element) {
            is JsonArray -> element.flatMap(::parseCourseRows)
            is JsonObject -> {
                val nested = element["data"] ?: element["rows"] ?: element["tcList"]
                parseSelectedCourses(nested?.toString())
            }
            else -> emptyList()
        }
    }

    private fun parseCourseRows(element: JsonElement): List<CourseClass> {
        val course = element.asObject() ?: return emptyList()
        val teachingClasses = course["tcList"] as? JsonArray
        return if (teachingClasses.isNullOrEmpty()) {
            listOfNotNull(parseCourse(element))
        } else {
            teachingClasses.mapNotNull { teachingClass -> parseCourse(teachingClass, course) }
        }
    }

    private fun parseCourse(element: JsonElement, parent: JsonObject? = null): CourseClass? {
        val course = element.asObject() ?: return null
        val clazzId = course["JXBID"]?.jsonPrimitive?.contentOrNull ?: return null
        return CourseClass(
            courseCode = course.content("KCH", parent).orEmpty(),
            courseName = course.content("KCM", parent).orEmpty(),
            clazzId = clazzId,
            teacher = course["SKJS"]?.jsonPrimitive?.contentOrNull
                ?: course["SKJSZC"]?.jsonPrimitive?.contentOrNull
                ?: "",
            secretVal = course["secretVal"]?.jsonPrimitive?.contentOrNull,
            teachingPlace = course["YPSJDD"]?.jsonPrimitive?.contentOrNull
                ?: course["teachingPlace"]?.jsonPrimitive?.contentOrNull
                ?: course["JASMC"]?.jsonPrimitive?.contentOrNull
                ?: course["CDMC"]?.jsonPrimitive?.contentOrNull
                ?: course["SKDD"]?.jsonPrimitive?.contentOrNull
                ?: "",
            selectedCount = course["numberOfSelected"]?.jsonPrimitive?.intOrNull
                ?: course["YXRS"]?.jsonPrimitive?.intOrNull,
            capacity = course["classCapacity"]?.jsonPrimitive?.intOrNull
                ?: course["KRL"]?.jsonPrimitive?.intOrNull,
            isSelected = course.statusValue("SFYX") == true,
            fullFlag = course.statusValue("SFYM"),
            isConflict = course.isConflict(),
            canWithdraw = course.statusValue("SFKT") != false,
        )
    }

    private fun JsonObject.content(key: String, parent: JsonObject?): String? =
        this[key]?.jsonPrimitive?.contentOrNull ?: parent?.get(key)?.jsonPrimitive?.contentOrNull

    private fun JsonObject.statusValue(key: String): Boolean? = this[key]
        ?.jsonPrimitive
        ?.contentOrNull
        ?.trim()
        ?.takeIf(String::isNotEmpty)
        ?.let { value ->
            value == "1" || value.equals("true", ignoreCase = true) ||
                value.equals("yes", ignoreCase = true) || value == "是" || value == "冲突"
        }

    private fun JsonObject.isConflict(): Boolean {
        if (listOf("SFCT", "isConflict", "timeConflict", "hasConflict", "courseConflict")
                .any { statusValue(it) == true }
        ) {
            return true
        }
        return listOf("BKXYY", "BZXKYY", "noSelectReason", "XKTS", "conflictReason", "reason", "message")
            .mapNotNull { this[it]?.jsonPrimitive?.contentOrNull }
            .any { reason ->
                reason.contains("冲突") &&
                    !listOf("无冲突", "不冲突", "允许冲突", "可冲突").any(reason::contains)
            }
    }

    private fun findClass(element: JsonElement?, clazzId: String): JsonObject? = when (element) {
        null, JsonNull -> null
        is JsonObject -> {
            if (element["JXBID"]?.jsonPrimitive?.contentOrNull == clazzId) {
                element
            } else {
                listOf("data", "rows", "tcList").firstNotNullOfOrNull { key ->
                    findClass(element[key], clazzId)
                }
            }
        }
        is JsonArray -> element.firstNotNullOfOrNull { findClass(it, clazzId) }
        else -> null
    }

    private fun parseObject(text: String): JsonObject? = runCatching {
        json.parseToJsonElement(text) as? JsonObject
    }.getOrNull()

    private fun parseLeadingObject(text: String): JsonObject? {
        var depth = 0
        var inString = false
        var escaped = false
        text.forEachIndexed { index, character ->
            if (inString) {
                when {
                    escaped -> escaped = false
                    character == '\\' -> escaped = true
                    character == '"' -> inString = false
                }
            } else {
                when (character) {
                    '"' -> inString = true
                    '{' -> depth += 1
                    '}' -> {
                        depth -= 1
                        if (depth == 0) {
                            return parseObject(text.substring(0, index + 1))
                        }
                    }
                }
            }
        }
        return null
    }

    private fun JsonElement?.asObject(): JsonObject? = this as? JsonObject
    private fun JsonObject.code(): Int? = this["code"]?.jsonPrimitive?.intOrNull
    private fun JsonObject.message(): String? = this["msg"]?.jsonPrimitive?.contentOrNull
}
