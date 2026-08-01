package cn.edu.nuist.xsxk.data.repository

import cn.edu.nuist.xsxk.data.remote.KtorHttpTransport
import cn.edu.nuist.xsxk.data.remote.WebVpnAuthenticator
import cn.edu.nuist.xsxk.data.remote.XsxkApi
import cn.edu.nuist.xsxk.data.remote.XsxkTransportConfig
import cn.edu.nuist.xsxk.data.remote.createPlatformHttpClient

fun createDefaultRepository(): XsxkRepository {
    val directClient = createPlatformHttpClient()
    val vpnClient = createPlatformHttpClient()
    val directApi = XsxkApi(
        KtorHttpTransport(
            config = XsxkTransportConfig(useVpn = false),
            client = directClient,
        ),
    )
    val vpnApi = XsxkApi(
        KtorHttpTransport(
            config = XsxkTransportConfig(useVpn = true),
            client = vpnClient,
        ),
    )
    return XsxkRepository(
        directApi = directApi,
        vpnApi = vpnApi,
        vpnAuthenticator = WebVpnAuthenticator(vpnClient),
    )
}
