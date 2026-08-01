package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.usecase.QueueEngine
import kotlin.test.Test
import kotlin.test.assertEquals

class QueueCancellationTest {
    @Test
    fun requestsCancellationForEveryCancelableJob() {
        val engine = QueueEngine(
            submitter = { _, _, _, _, _, _, _ -> RemoteResult(false, false, false, false) },
            selectedChecker = { _, _, _, _ -> false },
            nowMs = { 1_000L },
        )
        engine.addJob(
            id = "job-a",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2026-08-01 10:00:00",
            startTimeMs = 2_000L,
            clazzType = "XGKC",
            clazzId = "REDACTED_CLASS_A",
            secretVal = "REDACTED_SECRET_A",
            courseName = "测试课程 A",
            teacher = "测试教师",
            maxAttempts = 3,
            minIntervalMs = 200,
            maxIntervalMs = 800,
            channel = ChannelKind.DIRECT,
        )
        engine.addJob(
            id = "job-b",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2026-08-01 10:00:00",
            startTimeMs = 2_000L,
            clazzType = "XGKC",
            clazzId = "REDACTED_CLASS_B",
            secretVal = "REDACTED_SECRET_B",
            courseName = "测试课程 B",
            teacher = "测试教师",
            maxAttempts = 3,
            minIntervalMs = 200,
            maxIntervalMs = 800,
            channel = ChannelKind.DIRECT,
        )
        engine.cancel("job-b")

        assertEquals(1, engine.requestCancellationForActiveJobs())
        assertEquals(
            listOf(JobStatus.CANCELLED, JobStatus.CANCELLED),
            engine.listJobs("REDACTED_STUDENT").map { it.status },
        )
        assertEquals(0, engine.requestCancellationForActiveJobs())
    }
}
