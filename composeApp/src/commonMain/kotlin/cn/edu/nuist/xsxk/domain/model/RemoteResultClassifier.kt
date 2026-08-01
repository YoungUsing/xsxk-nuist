package cn.edu.nuist.xsxk.domain.model

object RemoteResultClassifier {
    fun classify(
        httpStatus: Int,
        code: Int?,
        message: String?,
        dataJson: String? = null,
        bodyIsJson: Boolean = true,
    ): RemoteResult {
        if (!bodyIsJson) {
            return RemoteResult(
                success = false,
                submitted = false,
                retryable = httpStatus in setOf(408, 425, 429) || httpStatus >= 500,
                authExpired = httpStatus in setOf(401, 403),
                message = "校方响应不是有效 JSON",
                httpStatus = httpStatus,
            )
        }

        val normalizedMessage = message.orEmpty()
        val submitted = httpStatus in 200..399 && code == 200
        val authExpired = httpStatus in setOf(401, 403) ||
            BehaviorConstants.authMessages.any { marker ->
                normalizedMessage.contains(marker, ignoreCase = true)
            }
        val retryable = !authExpired && !submitted && (
            httpStatus in setOf(408, 425, 429) ||
                httpStatus >= 500 ||
                BehaviorConstants.retryableMessages.any(normalizedMessage::contains)
            )

        return RemoteResult(
            success = submitted,
            submitted = submitted,
            retryable = retryable,
            authExpired = authExpired,
            code = code,
            message = normalizedMessage.ifBlank {
                if (submitted) "提交成功" else "提交失败"
            },
            dataJson = dataJson,
            httpStatus = httpStatus,
        )
    }
}
