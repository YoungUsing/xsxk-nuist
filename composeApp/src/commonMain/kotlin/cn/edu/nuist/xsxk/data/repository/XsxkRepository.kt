package cn.edu.nuist.xsxk.data.repository

import cn.edu.nuist.xsxk.data.remote.WebVpnAuthenticator
import cn.edu.nuist.xsxk.data.remote.XsxkApi
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.CoursePage
import cn.edu.nuist.xsxk.domain.model.LoginSession
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.model.SelectionOptions
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

data class CaptchaChallenge(
    val imageData: String,
    val uuid: String,
    val channel: ChannelKind,
)

data class ActiveSession(
    val primary: LoginSession,
    val channels: Map<ChannelKind, LoginSession>,
) {
    val token: String
        get() = primary.token

    val availableChannels: Set<ChannelKind>
        get() = channels.keys
}

class XsxkRepository(
    private val directApi: XsxkApi,
    private val vpnApi: XsxkApi,
    private val vpnAuthenticator: WebVpnAuthenticator,
) {
    private val vpnMutex = Mutex()
    private var vpnReady = false

    suspend fun requestCaptcha(
        channel: ChannelKind,
        username: String? = null,
        password: String? = null,
    ): CaptchaChallenge {
        val captchaChannel = when (channel) {
            ChannelKind.DIRECT, ChannelKind.DUAL -> ChannelKind.DIRECT
            ChannelKind.VPN -> {
                ensureVpn(username, password)
                ChannelKind.VPN
            }
        }
        val (image, uuid) = api(captchaChannel).getCaptcha()
        return CaptchaChallenge(image, uuid, captchaChannel)
    }

    suspend fun loginWithPassword(
        username: String,
        password: String,
        captcha: String,
        challenge: CaptchaChallenge,
        requestedChannel: ChannelKind,
    ): ActiveSession {
        require(challenge.channel != ChannelKind.DUAL)
        val initial = api(challenge.channel).login(
            loginName = username,
            password = password,
            captcha = captcha,
            uuid = challenge.uuid,
        )
        return when (requestedChannel) {
            ChannelKind.DIRECT -> ActiveSession(
                primary = initial,
                channels = mapOf(ChannelKind.DIRECT to initial),
            )
            ChannelKind.VPN -> ActiveSession(
                primary = initial,
                channels = mapOf(ChannelKind.VPN to initial),
            )
            ChannelKind.DUAL -> {
                ensureVpn(username, password)
                val vpnSession = vpnApi.loginWithToken(initial.token)
                ActiveSession(
                    primary = initial,
                    channels = mapOf(
                        ChannelKind.DIRECT to initial,
                        ChannelKind.VPN to vpnSession,
                    ),
                )
            }
        }
    }

    suspend fun loginWithToken(
        token: String,
        requestedChannel: ChannelKind,
        username: String? = null,
        password: String? = null,
    ): ActiveSession = when (requestedChannel) {
        ChannelKind.DIRECT -> {
            val direct = directApi.loginWithToken(token)
            ActiveSession(direct, mapOf(ChannelKind.DIRECT to direct))
        }
        ChannelKind.VPN -> {
            ensureVpn(username, password)
            val vpn = vpnApi.loginWithToken(token)
            ActiveSession(vpn, mapOf(ChannelKind.VPN to vpn))
        }
        ChannelKind.DUAL -> coroutineScope {
            ensureVpn(username, password)
            val direct = async { directApi.loginWithToken(token) }
            val vpn = async { vpnApi.loginWithToken(token) }
            val directSession = direct.await()
            val vpnSession = vpn.await()
            require(directSession.student.studentId == vpnSession.student.studentId) {
                "双通道返回的学生信息不一致"
            }
            ActiveSession(
                primary = directSession,
                channels = mapOf(
                    ChannelKind.DIRECT to directSession,
                    ChannelKind.VPN to vpnSession,
                ),
            )
        }
    }

    suspend fun refreshBatch(
        session: ActiveSession,
        batchId: String,
        channel: ChannelKind = session.primary.channel,
    ): RemoteResult = api(resolveChannel(session, channel)).refreshBatch(session.token, batchId)

    suspend fun getCourses(
        session: ActiveSession,
        batchId: String,
        type: String,
        pageNumber: Int,
        pageSize: Int,
        clazzId: String? = null,
        channel: ChannelKind = session.primary.channel,
    ): CoursePage = api(resolveChannel(session, channel)).getCourses(
        token = session.token,
        batchId = batchId,
        teachingClassType = type,
        pageNumber = pageNumber,
        pageSize = pageSize,
        clazzId = clazzId,
    )

    suspend fun getTeachingClassTypes(
        session: ActiveSession,
        batchId: String,
        channel: ChannelKind = session.primary.channel,
    ): List<TeachingClassType> = api(resolveChannel(session, channel))
        .getTeachingClassTypes(session.token, batchId)

    suspend fun addClass(
        session: ActiveSession,
        channel: ChannelKind,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
        options: SelectionOptions? = null,
    ): RemoteResult = api(resolveChannel(session, channel)).addClass(
        token = session.token,
        batchId = batchId,
        clazzType = clazzType,
        clazzId = clazzId,
        secretVal = secretVal,
        options = options,
    )

    suspend fun deleteClass(
        session: ActiveSession,
        channel: ChannelKind,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
    ): RemoteResult = api(resolveChannel(session, channel)).deleteClass(
        token = session.token,
        batchId = batchId,
        clazzType = clazzType,
        clazzId = clazzId,
        secretVal = secretVal,
    )

    suspend fun getSelectedClasses(
        session: ActiveSession,
        batchId: String,
        channel: ChannelKind = session.primary.channel,
    ): RemoteResult = api(resolveChannel(session, channel))
        .getSelectedClasses(session.token, batchId)

    fun invalidateVpn() {
        vpnReady = false
    }

    private suspend fun ensureVpn(username: String?, password: String?) {
        if (vpnReady) return
        val loginName = username?.takeIf(String::isNotBlank)
            ?: error("WebVPN 需要学号")
        val loginPassword = password?.takeIf(String::isNotBlank)
            ?: error("WebVPN 需要密码")
        vpnMutex.withLock {
            if (!vpnReady) {
                vpnAuthenticator.establish(loginName, loginPassword)
                vpnReady = true
            }
        }
    }

    private fun resolveChannel(session: ActiveSession, requested: ChannelKind): ChannelKind {
        val resolved = if (requested == ChannelKind.DUAL) session.primary.channel else requested
        require(resolved in session.availableChannels) { "当前会话未建立该通道" }
        return resolved
    }

    private fun api(channel: ChannelKind): XsxkApi = when (channel) {
        ChannelKind.DIRECT -> directApi
        ChannelKind.VPN -> vpnApi
        ChannelKind.DUAL -> error("双通道必须解析为具体传输")
    }
}
