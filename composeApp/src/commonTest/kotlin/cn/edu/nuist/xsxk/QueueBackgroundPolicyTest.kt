package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.usecase.planQueueBackground
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class QueueBackgroundPolicyTest {
    @Test
    fun terminalJobsDoNotKeepBackgroundRuntimeActive() {
        val plan = planQueueBackground(
            jobs = listOf(job(status = JobStatus.SELECTED)),
            nowMs = 1_000L,
        )

        assertEquals(0, plan.activeCount)
        assertNull(plan.nextActionAtMs)
        assertNull(plan.wakeUpAtMs)
        assertFalse(plan.shouldHoldWakeLock)
    }

    @Test
    fun waitingJobWakesBeforePreparationWindow() {
        val plan = planQueueBackground(
            jobs = listOf(
                job(
                    status = JobStatus.WAITING,
                    nextAttemptAt = 200_000L,
                    firstOffsetMs = 5_000,
                ),
            ),
            nowMs = 10_000L,
        )

        assertEquals(165_000L, plan.nextActionAtMs)
        assertEquals(105_000L, plan.wakeUpAtMs)
        assertFalse(plan.shouldHoldWakeLock)
    }

    @Test
    fun preparedJobUsesSubmissionTime() {
        val plan = planQueueBackground(
            jobs = listOf(
                job(
                    status = JobStatus.WAITING,
                    prepared = true,
                    nextAttemptAt = 200_000L,
                ),
            ),
            nowMs = 100_000L,
        )

        assertEquals(200_000L, plan.nextActionAtMs)
        assertEquals(140_000L, plan.wakeUpAtMs)
        assertFalse(plan.shouldHoldWakeLock)
    }

    @Test
    fun imminentJobRequestsWakeLockImmediately() {
        val plan = planQueueBackground(
            jobs = listOf(job(status = JobStatus.RETRY_WAIT, nextAttemptAt = 40_000L)),
            nowMs = 10_000L,
        )

        assertEquals(10_000L, plan.wakeUpAtMs)
        assertTrue(plan.shouldHoldWakeLock)
    }

    private fun job(
        status: JobStatus,
        prepared: Boolean = false,
        nextAttemptAt: Long? = null,
        firstOffsetMs: Int = 0,
    ) = QueueJob(
        id = "job-1",
        owner = "REDACTED_STUDENT",
        batchId = "REDACTED_BATCH",
        batchBeginTime = "2026-08-01 10:00:00",
        clazzType = "XGKC",
        clazzId = "REDACTED_CLASS",
        courseName = "Test Course",
        status = status,
        prepared = prepared,
        nextAttemptAt = nextAttemptAt,
        firstOffsetMs = firstOffsetMs,
    )
}
