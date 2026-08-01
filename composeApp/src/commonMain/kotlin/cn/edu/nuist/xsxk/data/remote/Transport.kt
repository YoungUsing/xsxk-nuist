package cn.edu.nuist.xsxk.data.remote

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.ChannelKind

data class XsxkTransportConfig(
    val useVpn: Boolean = false,
    val directBaseUrl: String = BehaviorConstants.directBaseUrl,
    val webVpnBaseUrl: String = BehaviorConstants.webVpnBaseUrl,
) {
    val baseUrl: String
        get() = if (useVpn) webVpnBaseUrl else directBaseUrl

    fun url(path: String): String {
        val normalized = if (path.startsWith('/')) path else "/$path"
        return if (useVpn) {
            "$baseUrl$normalized?${BehaviorConstants.webVpnQuery}"
        } else {
            "$baseUrl$normalized"
        }
    }

    val channel: ChannelKind
        get() = if (useVpn) ChannelKind.VPN else ChannelKind.DIRECT
}

data class RawHttpResponse(
    val status: Int,
    val body: String,
    val contentType: String = "application/json",
) {
    val ok: Boolean
        get() = status in 200..399
}

interface HttpTransport {
    val config: XsxkTransportConfig

    suspend fun get(
        path: String,
        headers: Map<String, String> = emptyMap(),
        params: Map<String, String> = emptyMap(),
        timeoutMs: Long = BehaviorConstants.requestTimeoutMs,
    ): RawHttpResponse

    suspend fun postForm(
        path: String,
        headers: Map<String, String> = emptyMap(),
        form: Map<String, String> = emptyMap(),
        timeoutMs: Long = BehaviorConstants.requestTimeoutMs,
    ): RawHttpResponse

    suspend fun postJson(
        path: String,
        headers: Map<String, String> = emptyMap(),
        body: String,
        timeoutMs: Long = BehaviorConstants.requestTimeoutMs,
    ): RawHttpResponse
}

class FixtureTransport(
    override val config: XsxkTransportConfig = XsxkTransportConfig(),
    private val handler: suspend (
        method: String,
        path: String,
        headers: Map<String, String>,
        body: String?,
    ) -> RawHttpResponse,
) : HttpTransport {
    override suspend fun get(
        path: String,
        headers: Map<String, String>,
        params: Map<String, String>,
        timeoutMs: Long,
    ): RawHttpResponse = handler("GET", path, headers, null)

    override suspend fun postForm(
        path: String,
        headers: Map<String, String>,
        form: Map<String, String>,
        timeoutMs: Long,
    ): RawHttpResponse = handler(
        "POST",
        path,
        headers,
        form.entries.joinToString("&") { (key, value) -> "$key=$value" },
    )

    override suspend fun postJson(
        path: String,
        headers: Map<String, String>,
        body: String,
        timeoutMs: Long,
    ): RawHttpResponse = handler("POST", path, headers, body)
}
