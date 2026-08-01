package cn.edu.nuist.xsxk.domain.usecase

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.JobStateMachine
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import kotlin.math.max

data class QueueBackgroundPlan(
    val activeCount: Int,
    val nextActionAtMs: Long?,
    val wakeUpAtMs: Long?,
    val shouldHoldWakeLock: Boolean,
)

fun planQueueBackground(
    jobs: List<QueueJob>,
    nowMs: Long,
    wakeLeadMs: Long = 60_000L,
): QueueBackgroundPlan {
    val activeJobs = jobs.filter { it.status in JobStateMachine.active }
    if (activeJobs.isEmpty()) {
        return QueueBackgroundPlan(0, null, null, false)
    }

    val nextActionAt = activeJobs.minOf { job -> job.nextActionAt(nowMs) }
    val wakeUpAt = max(nowMs, nextActionAt - wakeLeadMs)
    return QueueBackgroundPlan(
        activeCount = activeJobs.size,
        nextActionAtMs = nextActionAt,
        wakeUpAtMs = wakeUpAt,
        shouldHoldWakeLock = wakeUpAt <= nowMs,
    )
}

private fun QueueJob.nextActionAt(nowMs: Long): Long = when (status) {
    JobStatus.WAITING -> if (prepared) {
        nextAttemptAt ?: nowMs
    } else {
        nextAttemptAt
            ?.minus(firstOffsetMs.toLong())
            ?.minus(BehaviorConstants.prepareLeadMs)
            ?: nowMs
    }
    JobStatus.RETRY_WAIT -> nextAttemptAt ?: nowMs
    JobStatus.SUBMITTED -> nextConfirmAt ?: nowMs
    JobStatus.PREPARING, JobStatus.SUBMITTING -> nowMs
    else -> nowMs
}
