package cn.edu.nuist.xsxk.official

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.webkit.SslErrorHandler
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import java.io.ByteArrayInputStream

class OfficialPageActivity : Activity() {
    private lateinit var webView: WebView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
            webViewClient = OfficialPageWebViewClient(::confirmQueueRequest)
            loadUrl(initialUrl)
        }
        setContentView(webView)
    }

    @Deprecated("Use the system back dispatcher")
    override fun onBackPressed() {
        if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        webView.destroy()
        super.onDestroy()
    }

    private fun confirmQueueRequest(payload: String, request: OfficialPageQueueRequest) {
        val courseName = request.courseName.ifBlank { request.clazzId }
        AlertDialog.Builder(this)
            .setTitle("加入选课队列")
            .setMessage("$courseName\n${request.teacher}")
            .setNegativeButton("取消", null)
            .setPositiveButton("加入") { _, _ ->
                setResult(RESULT_OK, intent.putExtra(queuePayloadExtra, payload))
                finish()
            }
            .show()
    }

    companion object {
        const val initialUrl = "${BehaviorConstants.directBaseUrl}/elective/index.html"
        const val queuePayloadExtra = "cn.edu.nuist.xsxk.official.QUEUE_PAYLOAD"
    }
}

private class OfficialPageWebViewClient(
    private val onQueueRequest: (String, OfficialPageQueueRequest) -> Unit,
) : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
        handleNavigation(view, request.url)

    @Deprecated("Deprecated in Java")
    override fun shouldOverrideUrlLoading(view: WebView, url: String): Boolean =
        handleNavigation(view, Uri.parse(url))

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        return if (isAllowedPageUrl(request.url)) {
            super.shouldInterceptRequest(view, request)
        } else {
            blockedResponse()
        }
    }

    override fun onPageFinished(view: WebView, url: String) {
        if (isAllowedPageUrl(Uri.parse(url))) view.installQueueBridge()
    }

    override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: android.net.http.SslError) {
        handler.cancel()
    }

    private fun handleNavigation(view: WebView, uri: Uri): Boolean {
        if (uri.scheme == OfficialPageQueueBridge.scheme && uri.host == OfficialPageQueueBridge.host) {
            val payload = uri.getQueryParameter(OfficialPageQueueBridge.payloadParameter) ?: return true
            if (isAllowedPageUrl(Uri.parse(view.url)) && payload.length <= 4_096) {
                OfficialPageQueueBridge.decode(payload)?.let { onQueueRequest(payload, it) }
            }
            return true
        }
        return !isAllowedPageUrl(uri)
    }

    private fun WebView.installQueueBridge() {
        evaluateJavascript(
            """
            (function () {
              if (window.xsxkNativeQueue) return;
              window.xsxkNativeQueue = Object.freeze({
                enqueue: function (request) {
                  var payload = JSON.stringify(request);
                  if (payload.length > 4096) return false;
                  window.location.assign('xsxk-queue://enqueue?payload=' + encodeURIComponent(payload));
                  return true;
                }
              });
            })();
            """.trimIndent(),
            null,
        )
    }
}

private fun isAllowedPageUrl(uri: Uri): Boolean {
    if (uri.scheme != "https") return false
    return when (uri.host) {
        "xsxk.nuist.edu.cn" -> uri.path.orEmpty().startsWith("/xsxk/")
        "client.vpn.nuist.edu.cn" -> uri.path.orEmpty().startsWith(webVpnPathPrefix)
        else -> false
    }
}

private val webVpnPathPrefix: String = Uri.parse(BehaviorConstants.webVpnBaseUrl).path.orEmpty() + "/"

private fun blockedResponse() = WebResourceResponse(
    "text/plain",
    "UTF-8",
    ByteArrayInputStream(ByteArray(0)),
)
