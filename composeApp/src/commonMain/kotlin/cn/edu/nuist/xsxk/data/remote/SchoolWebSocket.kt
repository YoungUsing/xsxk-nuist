package cn.edu.nuist.xsxk.data.remote

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import io.ktor.client.HttpClient
import io.ktor.client.plugins.cookies.cookies
import io.ktor.client.plugins.websocket.webSocket
import io.ktor.client.request.header
import io.ktor.http.HttpHeaders
import io.ktor.http.Url
import io.ktor.websocket.Frame
import io.ktor.websocket.readText
import io.ktor.websocket.send
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.datetime.Clock
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

data class SchoolSelectionSuccess(
    val clazzId: String,
    val courseName: String,
    val message: String,
    val rawData: JsonElement?,
)

data class SchoolWebSocketStatus(
    val enabled: Boolean = true,
    val connected: Boolean = false,
    val channel: String = "direct",
    val lastError: String? = null,
    val lastMessageAt: Long? = null,
)

class SchoolMessageParser(
    private val json: Json = Json { ignoreUnknownKeys = true },
) {
    fun parse(message: String): SchoolSelectionSuccess? {
        val payload = runCatching { json.parseToJsonElement(message) as? JsonObject }.getOrNull()
            ?: return null
        val code = payload["code"]?.jsonPrimitive?.intOrNull
        val data = payload["data"]
        val messageText = payload["msg"]?.jsonPrimitive?.contentOrNull.orEmpty()
        if (code == 200 && (data as? JsonPrimitive)?.contentOrNull == "heart") return null
        if (code != 200 || "选课成功" !in messageText) return null
        val clazzId = extractClazzId(data)
        if (clazzId.isBlank()) return null
        return SchoolSelectionSuccess(
            clazzId = clazzId,
            courseName = extractCourseName(data, clazzId, messageText),
            message = messageText,
            rawData = data,
        )
    }

    private fun extractClazzId(data: JsonElement?): String {
        val objectData = data as? JsonObject ?: return ""
        listOf("clazzId", "teachingClassID", "JXBID").forEach { key ->
            objectData[key]?.jsonPrimitive?.contentOrNull?.takeIf(String::isNotBlank)?.let { return it }
        }
        val results = objectData["xkjgList"] as? JsonArray ?: return ""
        results.forEach { course ->
            val item = course as? JsonObject ?: return@forEach
            listOf("teachingClassID", "JXBID").forEach { key ->
                item[key]?.jsonPrimitive?.contentOrNull?.takeIf(String::isNotBlank)?.let { return it }
            }
        }
        return ""
    }

    private fun extractCourseName(data: JsonElement?, clazzId: String, message: String): String {
        val results = (data as? JsonObject)?.get("xkjgList") as? JsonArray
        results?.forEach { course ->
            val item = course as? JsonObject ?: return@forEach
            val candidate = item["teachingClassID"]?.jsonPrimitive?.contentOrNull
                ?: item["JXBID"]?.jsonPrimitive?.contentOrNull
            if (candidate == clazzId) {
                return item["KCM"]?.jsonPrimitive?.contentOrNull
                    ?: item["courseName"]?.jsonPrimitive?.contentOrNull
                    ?: message.substringAfter(':', message).trim()
            }
        }
        return message.substringAfter(':', message).trim()
    }
}

class SchoolWebSocketClient(
    private val client: HttpClient,
    private val scope: CoroutineScope,
    private val studentId: String,
    private val authToken: () -> String,
    private val useVpn: () -> Boolean,
    private val onSuccess: suspend (SchoolSelectionSuccess) -> Unit,
    private val parser: SchoolMessageParser = SchoolMessageParser(),
    private val heartbeatMs: Long = 5_000,
    private val reconnectDelayMs: Long = 2_000,
) {
    private val mutableStatus = MutableStateFlow(SchoolWebSocketStatus())
    private var connectionJob: Job? = null

    val status: StateFlow<SchoolWebSocketStatus> = mutableStatus.asStateFlow()

    init {
        require(studentId.matches(Regex("[A-Za-z0-9._-]+"))) { "学号格式无效" }
    }

    fun start() {
        if (connectionJob?.isActive == true) return
        connectionJob = scope.launch { connectionLoop() }
    }

    fun stop() {
        connectionJob?.cancel()
        connectionJob = null
        mutableStatus.value = mutableStatus.value.copy(connected = false)
    }

    private suspend fun connectionLoop() {
        while (currentCoroutineContext().isActive) {
            val vpn = useVpn()
            val url = websocketUrl(vpn)
            mutableStatus.value = mutableStatus.value.copy(
                connected = false,
                channel = if (vpn) "vpn" else "direct",
            )
            try {
                val cookieHeader = buildCookieHeader(url)
                client.webSocket(
                    urlString = url,
                    request = { header(HttpHeaders.Cookie, cookieHeader) },
                ) {
                    mutableStatus.value = mutableStatus.value.copy(
                        connected = true,
                        lastError = null,
                    )
                    val heartbeat = launch {
                        while (isActive) {
                            send(Frame.Text("hi"))
                            delay(heartbeatMs)
                        }
                    }
                    try {
                        for (frame in incoming) {
                            if (frame !is Frame.Text) continue
                            mutableStatus.value = mutableStatus.value.copy(
                                lastMessageAt = Clock.System.now().toEpochMilliseconds(),
                            )
                            parser.parse(frame.readText())?.let { onSuccess(it) }
                        }
                    } finally {
                        heartbeat.cancel()
                    }
                }
            } catch (error: Throwable) {
                mutableStatus.value = mutableStatus.value.copy(
                    connected = false,
                    lastError = "${error::class.simpleName}: ${error.message}",
                )
            }
            delay(reconnectDelayMs)
        }
    }

    private suspend fun buildCookieHeader(url: String): String {
        val cookies = client.cookies(Url(url)).associate { it.name to it.value }.toMutableMap()
        cookies["Authorization"] = authToken()
        return cookies.entries.joinToString("; ") { (name, value) -> "$name=$value" }
    }

    private fun websocketUrl(vpn: Boolean): String {
        val direct = "wss://xsxk.nuist.edu.cn/xsxk"
        val base = if (vpn) BehaviorConstants.webVpnBaseUrl.replaceFirst("https://", "wss://") else direct
        return "$base/websocket/$studentId"
    }
}
