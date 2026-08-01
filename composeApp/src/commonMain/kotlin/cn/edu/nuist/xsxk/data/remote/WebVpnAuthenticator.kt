package cn.edu.nuist.xsxk.data.remote

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.platform.PlatformCrypto
import io.ktor.client.HttpClient
import io.ktor.client.request.forms.submitForm
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.statement.bodyAsText
import io.ktor.http.Parameters

class WebVpnAuthenticator(
    private val client: HttpClient,
    private val parser: XsxkResponseParser = XsxkResponseParser(),
) {
    suspend fun establish(username: String, password: String) {
        require(username.isNotBlank() && password.isNotBlank()) { "WebVPN 需要学号和密码" }
        val loginPage = client.get("$vpnBase/enlink/sso/login") {
            browserHeaders().forEach { (name, value) -> header(name, value) }
        }
        if (loginPage.status.value !in 200..399) {
            error("WebVPN 登录页不可用: HTTP ${loginPage.status.value}")
        }
        val key = parser.parseWebVpnKey(loginPage.bodyAsText())
        val encrypted = PlatformCrypto.aesCbcPkcs7Base64(
            plaintext = password,
            key = key,
            iv = key.reversed(),
        )
        val response = client.submitForm(
            url = "$vpnBase/enlink/sso/login/submit",
            formParameters = Parameters.build {
                append("username", username)
                append("password", encrypted)
                append("token", key)
                append("language", "zh-CN,zh;q=0.9,en;q=0.8")
            },
        ) {
            browserHeaders().forEach { (name, value) -> header(name, value) }
            header("Accept", "application/json, text/javascript, */*; q=0.01")
            header("Origin", vpnBase)
            header("Referer", "$vpnBase/enlink/sso/login")
            header("X-Requested-With", "XMLHttpRequest")
        }
        if (response.status.value !in 200..399) {
            error("WebVPN 登录失败: HTTP ${response.status.value}")
        }
        val tunnel = client.get(BehaviorConstants.webVpnBaseUrl)
        if (tunnel.status.value !in 200..399) {
            error("WebVPN 选课通道不可用: HTTP ${tunnel.status.value}")
        }
    }

    private fun browserHeaders(): Map<String, String> = mapOf(
        "User-Agent" to (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
            ),
        "Accept-Language" to "zh-CN,zh;q=0.9,en;q=0.8",
    )

    private companion object {
        const val vpnBase = "https://client.vpn.nuist.edu.cn"
    }
}
