package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.IntervalMode
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.model.RemoteResultClassifier
import cn.edu.nuist.xsxk.domain.usecase.QueueEngine
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class QueueConfigTest {
    private var currentTime = 1_000_000L

    private fun engine() = QueueEngine(
        submitter = { _, _, _, _, _, _, _ -> RemoteResult(false, false, true, false) },
        selectedChecker = { _, _, _, _ -> false },
        nowMs = { currentTime },
    )

    private fun QueueEngine.addBaseJob(
        id: String,
        clazzId: String = "clazz-$id",
        channel: ChannelKind = ChannelKind.DIRECT,
    ) = addJob(
        id = id,
        owner = "REDACTED_STUDENT",
        authToken = "REDACTED_TOKEN",
        batchId = "REDACTED_BATCH",
        batchBeginTime = "2099-01-01 00:00:00",
        startTimeMs = currentTime + 100_000L,
        clazzType = "XGKC",
        clazzId = clazzId,
        secretVal = "REDACTED_SECRET_$id",
        courseName = "测试课程 $id",
        teacher = "教师",
        maxAttempts = 10,
        minIntervalMs = 200,
        maxIntervalMs = 800,
        channel = channel,
    )

    @Test
    fun updateJobConfigUpdatesRetryParametersAndNextAttempt() {
        val engine = engine()
        val job = engine.addBaseJob("a")

        val updated = engine.updateJobConfig(
            owner = "REDACTED_STUDENT",
            jobId = job.id,
            maxAttempts = 5,
            minIntervalMs = 100,
            maxIntervalMs = 400,
            firstOffsetMs = -10_000,
            intervalMode = IntervalMode.RANDOM,
        )

        assertEquals(5, updated.maxAttempts)
        assertEquals(100, updated.minIntervalMs)
        assertEquals(400, updated.maxIntervalMs)
        assertEquals(-10_000, updated.firstOffsetMs)
        assertEquals(IntervalMode.RANDOM, updated.intervalMode)
        assertEquals(currentTime + 100_000L - 10_000L, updated.nextAttemptAt)
        assertEquals(updated, engine.listJobs("REDACTED_STUDENT").single())
    }

    @Test
    fun updateJobConfigFixedModeForcesMaxToMin() {
        val engine = engine()
        val job = engine.addBaseJob("a")

        val updated = engine.updateJobConfig(
            owner = "REDACTED_STUDENT",
            jobId = job.id,
            maxAttempts = 3,
            minIntervalMs = 250,
            maxIntervalMs = 5_000,
            firstOffsetMs = 0,
            intervalMode = IntervalMode.FIXED,
        )

        assertEquals(250, updated.maxIntervalMs)
        assertEquals(IntervalMode.FIXED, updated.intervalMode)
    }

    @Test
    fun updateJobConfigRejectsUneditableStates() {
        val engine = engine()
        val job = engine.addBaseJob("a")
        engine.markPreparing(job.id)
        engine.markPrepared(job.id, "REDACTED_SECRET_FRESH")
        engine.markSubmitting(job.id)
        assertEquals(JobStatus.SUBMITTING, engine.listJobs("REDACTED_STUDENT").single().status)

        assertFailsWith<IllegalArgumentException> {
            engine.updateJobConfig(
                owner = "REDACTED_STUDENT",
                jobId = job.id,
                maxAttempts = 5,
                minIntervalMs = 100,
                maxIntervalMs = 400,
                firstOffsetMs = 0,
                intervalMode = IntervalMode.RANDOM,
            )
        }
    }

    @Test
    fun updateJobConfigRequiresAttemptsAboveExecuted() = runTest {
        val engine = engine()
        val job = engine.addBaseJob("a")
        engine.updateJobConfig(
            owner = "REDACTED_STUDENT",
            jobId = job.id,
            maxAttempts = 2,
            minIntervalMs = 100,
            maxIntervalMs = 400,
            firstOffsetMs = 0,
            intervalMode = IntervalMode.RANDOM,
        )
        val failed = engine.addJob(
            id = "attempted",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime - 1_000L,
            clazzType = "XGKC",
            clazzId = "clazz-attempted",
            secretVal = "REDACTED_SECRET",
            courseName = "已执行课程",
            teacher = "教师",
            maxAttempts = 10,
            minIntervalMs = 50,
            maxIntervalMs = 50,
        )
        currentTime += 1_000L
        engine.processDueJobs { _, _, _, _ -> "REDACTED_SECRET_FRESH" }
        engine.processDueJobs { _, _, _, _ -> "REDACTED_SECRET_FRESH" }
        val retried = engine.listJobs("REDACTED_STUDENT").first { it.id == failed.id }
        assertEquals(JobStatus.RETRY_WAIT, retried.status)
        assertTrue(retried.attempts > 0)
        val attempts = retried.attempts

        assertFailsWith<IllegalArgumentException> {
            engine.updateJobConfig(
                owner = "REDACTED_STUDENT",
                jobId = failed.id,
                maxAttempts = attempts,
                minIntervalMs = 100,
                maxIntervalMs = 400,
                firstOffsetMs = 0,
                intervalMode = IntervalMode.RANDOM,
            )
        }
    }

    @Test
    fun updateJobConfigOnRetryWaitReschedulesNextAttempt() = runTest {
        val engine = engine()
        val job = engine.addJob(
            id = "retry",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime - 1_000L,
            clazzType = "XGKC",
            clazzId = "clazz-retry",
            secretVal = "REDACTED_SECRET",
            courseName = "重试课程",
            teacher = "教师",
            maxAttempts = 10,
            minIntervalMs = 50,
            maxIntervalMs = 50,
        )
        currentTime += 1_000L
        engine.processDueJobs { _, _, _, _ -> "REDACTED_SECRET_FRESH" }
        engine.processDueJobs { _, _, _, _ -> "REDACTED_SECRET_FRESH" }
        assertEquals(JobStatus.RETRY_WAIT, engine.listJobs("REDACTED_STUDENT").single().status)

        val updated = engine.updateJobConfig(
            owner = "REDACTED_STUDENT",
            jobId = job.id,
            maxAttempts = 10,
            minIntervalMs = 100,
            maxIntervalMs = 100,
            firstOffsetMs = 0,
            intervalMode = IntervalMode.FIXED,
        )
        assertEquals(currentTime + 100L, updated.nextAttemptAt)
    }

    @Test
    fun addJobAsAlternativeCreatesGroupAndPriority() {
        val engine = engine()
        val primary = engine.addBaseJob("primary")

        val alternative = engine.addJob(
            id = "alt-2",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime + 100_000L,
            clazzType = "XGKC",
            clazzId = "clazz-alt-2",
            secretVal = "REDACTED_SECRET_alt-2",
            courseName = "备选课程",
            teacher = "教师",
            maxAttempts = 10,
            minIntervalMs = 200,
            maxIntervalMs = 800,
            alternativeToJobId = primary.id,
        )
        val primaryAfter = engine.listJobs("REDACTED_STUDENT").first { it.id == primary.id }
        assertNotNull(primaryAfter.alternativeGroupId)
        assertEquals(primaryAfter.alternativeGroupId, alternative.alternativeGroupId)
        assertEquals(0, primaryAfter.alternativePriority)
        assertEquals(1, alternative.alternativePriority)
    }

    @Test
    fun addJobAsAlternativeToGroupedJobAppendsNextPriority() {
        val engine = engine()
        val primary = engine.addBaseJob("primary")
        val second = engine.addJob(
            id = "second",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime + 100_000L,
            clazzType = "XGKC",
            clazzId = "clazz-second",
            secretVal = "REDACTED_SECRET_second",
            courseName = "第二备选",
            teacher = "教师",
            maxAttempts = 10,
            minIntervalMs = 200,
            maxIntervalMs = 800,
            alternativeToJobId = primary.id,
        )
        val third = engine.addJob(
            id = "third",
            owner = "REDACTED_STUDENT",
            authToken = "REDACTED_TOKEN",
            batchId = "REDACTED_BATCH",
            batchBeginTime = "2099-01-01 00:00:00",
            startTimeMs = currentTime + 100_000L,
            clazzType = "XGKC",
            clazzId = "clazz-third",
            secretVal = "REDACTED_SECRET_third",
            courseName = "第三备选",
            teacher = "教师",
            maxAttempts = 10,
            minIntervalMs = 200,
            maxIntervalMs = 800,
            alternativeToJobId = second.id,
        )

        val primaryAfter = engine.listJobs("REDACTED_STUDENT").first { it.id == primary.id }
        assertEquals(second.alternativeGroupId, primaryAfter.alternativeGroupId)
        assertEquals(third.alternativeGroupId, second.alternativeGroupId)
        assertEquals(0, primaryAfter.alternativePriority)
        assertEquals(1, second.alternativePriority)
        assertEquals(2, third.alternativePriority)
    }

    @Test
    fun addJobRejectsDuplicateActiveCourse() {
        val engine = engine()
        engine.addBaseJob("dup")
        assertFailsWith<IllegalArgumentException> {
            engine.addBaseJob("dup-2", clazzId = "clazz-dup")
        }
    }

    @Test
    fun addJobRejectsSameClazzAsAlternative() {
        val engine = engine()
        val job = engine.addBaseJob("same")
        assertFailsWith<IllegalArgumentException> {
            engine.addJob(
                id = "same-2",
                owner = "REDACTED_STUDENT",
                authToken = "REDACTED_TOKEN",
                batchId = "REDACTED_BATCH",
                batchBeginTime = "2099-01-01 00:00:00",
                startTimeMs = currentTime + 100_000L,
                clazzType = "XGKC",
                clazzId = job.clazzId,
                secretVal = "REDACTED_SECRET_same-2",
                courseName = "同教学班",
                teacher = "教师",
                maxAttempts = 10,
                minIntervalMs = 200,
                maxIntervalMs = 800,
                alternativeToJobId = job.id,
            )
        }
    }

    @Test
    fun addJobRejectsAlternativeToTerminalJob() {
        val engine = engine()
        val job = engine.addBaseJob("terminal")
        engine.cancel(job.id)
        assertFailsWith<IllegalArgumentException> {
            engine.addJob(
                id = "alt-after",
                owner = "REDACTED_STUDENT",
                authToken = "REDACTED_TOKEN",
                batchId = "REDACTED_BATCH",
                batchBeginTime = "2099-01-01 00:00:00",
                startTimeMs = currentTime + 100_000L,
                clazzType = "XGKC",
                clazzId = "clazz-alt-after",
                secretVal = "REDACTED_SECRET",
                courseName = "备选课程",
                teacher = "教师",
                maxAttempts = 10,
                minIntervalMs = 200,
                maxIntervalMs = 800,
                alternativeToJobId = job.id,
            )
        }
    }
}