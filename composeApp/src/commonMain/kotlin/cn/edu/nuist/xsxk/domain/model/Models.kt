package cn.edu.nuist.xsxk.domain.model

import kotlinx.serialization.Serializable

@Serializable
enum class ChannelKind {
    DIRECT,
    VPN,
    DUAL,
}

@Serializable
enum class JobStatus {
    WAITING,
    PREPARING,
    SUBMITTING,
    RETRY_WAIT,
    SUBMITTED,
    SELECTED,
    UNCONFIRMED,
    NEEDS_CONFIRMATION,
    AUTH_EXPIRED,
    FAILED,
    CANCELLED,
}

@Serializable
enum class IntervalMode {
    RANDOM,
    FIXED,
}

object JobStateMachine {
    val active = setOf(
        JobStatus.WAITING,
        JobStatus.PREPARING,
        JobStatus.SUBMITTING,
        JobStatus.RETRY_WAIT,
        JobStatus.SUBMITTED,
    )
    val terminal = setOf(
        JobStatus.SELECTED,
        JobStatus.UNCONFIRMED,
        JobStatus.NEEDS_CONFIRMATION,
        JobStatus.AUTH_EXPIRED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    )
    val cancelable = setOf(
        JobStatus.WAITING,
        JobStatus.PREPARING,
        JobStatus.RETRY_WAIT,
    )
    val alternativeFailure = setOf(
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    )
}

@Serializable
data class BatchInfo(
    val code: String,
    val name: String = "",
    val canSelect: Boolean = true,
    val tacticCode: String = "",
    val beginTime: String = "",
    val endTime: String = "",
)

@Serializable
data class StudentProfile(
    val studentId: String,
    val name: String = "",
    val batches: List<BatchInfo> = emptyList(),
)

@Serializable
data class LoginSession(
    val token: String,
    val student: StudentProfile,
    val channel: ChannelKind = ChannelKind.DIRECT,
)

@Serializable
data class TeachingClassType(
    val teachingClassType: String,
    val displayName: String,
)

@Serializable
data class CourseClass(
    val courseCode: String = "",
    val courseName: String = "",
    val clazzId: String,
    val teacher: String = "",
    val secretVal: String? = null,
    val teachingPlace: String = "",
    val selectedCount: Int? = null,
    val capacity: Int? = null,
    val isSelected: Boolean = false,
    val fullFlag: Boolean? = null,
    val isConflict: Boolean = false,
    val canWithdraw: Boolean = false,
)

@Serializable
data class CoursePage(
    val total: Int = 0,
    val pageNumber: Int = 1,
    val pageSize: Int = 10,
    val rows: List<CourseClass> = emptyList(),
)

@Serializable
data class RemoteResult(
    val success: Boolean,
    val submitted: Boolean,
    val retryable: Boolean,
    val authExpired: Boolean,
    val code: Int? = null,
    val message: String = "",
    val dataJson: String? = null,
    val httpStatus: Int? = null,
)

@Serializable
data class SelectionOptions(
    val chooseVolunteer: String? = null,
    val testClazzId: String? = null,
    val needBook: String? = null,
)

@Serializable
data class QueueJob(
    val id: String,
    val owner: String,
    val batchId: String,
    val batchBeginTime: String,
    val clazzType: String,
    val clazzId: String,
    val courseName: String,
    val teacher: String = "",
    val status: JobStatus = JobStatus.WAITING,
    val message: String = "等待中",
    val attempts: Int = 0,
    val maxAttempts: Int = 30,
    val minIntervalMs: Int = 200,
    val maxIntervalMs: Int = 800,
    val firstOffsetMs: Int = 0,
    val intervalMode: IntervalMode = IntervalMode.RANDOM,
    val channel: ChannelKind = ChannelKind.DIRECT,
    val alternativeGroupId: String? = null,
    val alternativePriority: Int = 0,
    val linkGroupId: String? = null,
    val prepared: Boolean = false,
    val nextAttemptAt: Long? = null,
    val nextConfirmAt: Long? = null,
    val confirmDeadline: Long? = null,
    val confirmationSource: String? = null,
    val createdAt: Long = 0,
    val updatedAt: Long = 0,
)

data class QueueJobInternal(
    val public: QueueJob,
    val authToken: String,
    val secretVal: String?,
    val selectionOptions: SelectionOptions? = null,
    val cancelRequested: Boolean = false,
    val startTimeMs: Long = 0,
    val useVpn: Boolean = false,
    val submittedAt: Long? = null,
    val confirmedAt: Long? = null,
)

@Serializable
data class QueueJobSnapshot(
    val public: QueueJob,
    val secretVal: String? = null,
    val selectionOptions: SelectionOptions? = null,
    val cancelRequested: Boolean = false,
    val startTimeMs: Long = 0,
    val useVpn: Boolean = false,
    val submittedAt: Long? = null,
    val confirmedAt: Long? = null,
)

object BehaviorConstants {
    val retryableMessages = listOf("暂未开始", "系统繁忙", "稍后", "队列拥堵", "请求频繁", "超时")
    val authMessages = listOf("未登录", "登录失效", "认证失败", "token失效", "token过期")
    val supportedTeachingClassTypes = setOf(
        "XGKC",
        "FANKC",
        "ALLKC",
        "FAWKC",
        "TJKC",
        "CXKC",
        "TYKC",
    )

    const val directBaseUrl = "https://xsxk.nuist.edu.cn/xsxk"
    const val webVpnBaseUrl =
        "https://client.vpn.nuist.edu.cn/https/" +
            "webvpn3315a96df5a2811a49489fcebfe8b135dece10c6255d04cc36c652f60ee89b3a/xsxk"
    const val webVpnQuery = "enlink-vpn"
    const val requestTimeoutMs = 10_000L
    const val timeSyncTimeoutMs = 2_000L
    const val clockFreezeWindowMs = 10_000L
    const val prepareLeadMs = 30_000L
    const val confirmWindowMs = 30_000L
    const val confirmPollIntervalMs = 1_000L
}
