package cn.edu.nuist.xsxk.data.remote

import io.ktor.client.HttpClient
import io.ktor.client.plugins.timeout
import io.ktor.client.request.get
import io.ktor.client.request.header
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.request.forms.FormDataContent
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentType
import io.ktor.http.Parameters
import io.ktor.http.contentType

class KtorHttpTransport(
    override val config: XsxkTransportConfig,
    internal val client: HttpClient = createPlatformHttpClient(),
) : HttpTransport {
    override suspend fun get(
        path: String,
        headers: Map<String, String>,
        params: Map<String, String>,
        timeoutMs: Long,
    ): RawHttpResponse = client.get(config.url(path)) {
        headers.forEach { (name, value) -> header(name, value) }
        params.forEach { (name, value) -> url.parameters.append(name, value) }
        timeout { requestTimeoutMillis = timeoutMs }
    }.toRawResponse()

    override suspend fun postForm(
        path: String,
        headers: Map<String, String>,
        form: Map<String, String>,
        timeoutMs: Long,
    ): RawHttpResponse = client.post(config.url(path)) {
        headers.forEach { (name, value) -> header(name, value) }
        setBody(
            FormDataContent(
                Parameters.build {
                    form.forEach { (name, value) -> append(name, value) }
                },
            ),
        )
        timeout { requestTimeoutMillis = timeoutMs }
    }.toRawResponse()

    override suspend fun postJson(
        path: String,
        headers: Map<String, String>,
        body: String,
        timeoutMs: Long,
    ): RawHttpResponse = client.post(config.url(path)) {
        headers.forEach { (name, value) -> header(name, value) }
        contentType(ContentType.Application.Json)
        setBody(body)
        timeout { requestTimeoutMillis = timeoutMs }
    }.toRawResponse()

    private suspend fun HttpResponse.toRawResponse(): RawHttpResponse = RawHttpResponse(
        status = status.value,
        body = bodyAsText(),
        contentType = contentType()?.toString().orEmpty(),
    )
}
