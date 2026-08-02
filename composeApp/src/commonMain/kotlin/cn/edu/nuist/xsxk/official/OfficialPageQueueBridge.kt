package cn.edu.nuist.xsxk.official

import cn.edu.nuist.xsxk.domain.model.CourseClass
import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class OfficialPageQueueRequest(
    val batchId: String,
    val clazzType: String,
    val clazzId: String,
    val secretVal: String,
    val courseCode: String = "",
    val courseName: String = "",
    val teacher: String = "",
    val teachingPlace: String = "",
    val selectedCount: Int? = null,
    val capacity: Int? = null,
)

object OfficialPageQueueBridge {
    const val scheme = "xsxk-queue"
    const val host = "enqueue"
    const val payloadParameter = "payload"

    private const val maxPayloadLength = 4_096
    private val batchIdPattern = Regex("[A-Za-z0-9_-]{1,128}")
    private val clazzIdPattern = Regex("[A-Za-z0-9_-]{1,128}")
    private val json = Json { ignoreUnknownKeys = true }

    fun decode(payload: String): OfficialPageQueueRequest? {
        if (payload.length !in 1..maxPayloadLength) return null
        return runCatching { json.decodeFromString<OfficialPageQueueRequest>(payload) }
            .getOrNull()
            ?.takeIf(::isValid)
    }

    fun asCourse(request: OfficialPageQueueRequest): CourseClass = CourseClass(
        courseCode = request.courseCode,
        courseName = request.courseName,
        clazzId = request.clazzId,
        teacher = request.teacher,
        secretVal = request.secretVal,
        teachingPlace = request.teachingPlace,
        selectedCount = request.selectedCount,
        capacity = request.capacity,
    )

    fun matchesContext(
        request: OfficialPageQueueRequest,
        batchId: String,
        clazzType: String,
    ): Boolean = request.batchId == batchId && request.clazzType == clazzType

    private fun isValid(request: OfficialPageQueueRequest): Boolean =
        request.batchId.matches(batchIdPattern) &&
            request.clazzType in BehaviorConstants.supportedTeachingClassTypes &&
            request.clazzId.matches(clazzIdPattern) &&
            request.secretVal.isValidText(maxLength = 2_048, required = true) &&
            request.courseCode.isValidText(maxLength = 128) &&
            request.courseName.isValidText(maxLength = 256) &&
            request.teacher.isValidText(maxLength = 128) &&
            request.teachingPlace.isValidText(maxLength = 256) &&
            request.selectedCount?.let { it in 0..100_000 } != false &&
            request.capacity?.let { it in 0..100_000 } != false

    private fun String.isValidText(maxLength: Int, required: Boolean = false): Boolean =
        length <= maxLength &&
            (!required || isNotBlank()) &&
            none { it.code < 32 || it.code == 127 }
}
