package cn.edu.nuist.xsxk.domain.usecase

import cn.edu.nuist.xsxk.domain.model.BehaviorConstants
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.IntervalMode
import cn.edu.nuist.xsxk.domain.model.JobStateMachine
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.QueueJobInternal
import cn.edu.nuist.xsxk.domain.model.QueueJobSnapshot
import cn.edu.nuist.xsxk.domain.model.RemoteResult
import cn.edu.nuist.xsxk.domain.model.SelectionOptions
import kotlin.random.Random

class QueueEngine(
    private val submitter: suspend (
        token: String,
        batchId: String,
        clazzType: String,
        clazzId: String,
        secretVal: String,
        selectionOptions: SelectionOptions?,
        useVpn: Boolean,
    ) -> RemoteResult,
    private val selectedChecker: suspend (
        token: String,
        batchId: String,
        clazzId: String,
        useVpn: Boolean,
    ) -> Boolean,
    private val nowMs: () -> Long,
    private val random: Random = Random.Default,
) {
    private val jobs = linkedMapOf<String, QueueJobInternal>()

    fun listJobs(owner: String): List<QueueJob> = jobs.values
        .filter { it.public.owner == owner }
        .map(QueueJobInternal::public)

    fun hasActiveJobs(): Boolean = jobs.values.any { it.public.status in JobStateMachine.active }

    fun snapshots(owner: String): List<QueueJobSnapshot> = jobs.values
        .filter { it.public.owner == owner }
        .map { job ->
            QueueJobSnapshot(
                public = job.public,
                secretVal = job.secretVal,
                selectionOptions = job.selectionOptions,
                cancelRequested = job.cancelRequested,
                startTimeMs = job.startTimeMs,
                useVpn = job.useVpn,
                submittedAt = job.submittedAt,
                confirmedAt = job.confirmedAt,
            )
        }

    fun restore(snapshot: QueueJobSnapshot, authToken: String): QueueJob {
        require(snapshot.public.id !in jobs) { "任务已存在" }
        val currentTime = nowMs()
        val recoveredPublic = when (snapshot.public.status) {
            JobStatus.SUBMITTING -> snapshot.public.copy(
                status = JobStatus.SUBMITTED,
                message = "应用重启，正在确认上次提交结果",
                nextConfirmAt = currentTime,
                confirmDeadline = currentTime + BehaviorConstants.confirmWindowMs,
                updatedAt = currentTime,
            )
            JobStatus.PREPARING -> snapshot.public.copy(
                status = JobStatus.WAITING,
                message = "应用重启，等待重新准备",
                prepared = false,
                updatedAt = currentTime,
            )
            else -> snapshot.public
        }
        jobs[recoveredPublic.id] = QueueJobInternal(
            public = recoveredPublic,
            authToken = authToken,
            secretVal = if (snapshot.public.status == JobStatus.SUBMITTING) null else snapshot.secretVal,
            selectionOptions = if (snapshot.public.status == JobStatus.SUBMITTING) null else snapshot.selectionOptions,
            cancelRequested = snapshot.cancelRequested,
            startTimeMs = snapshot.startTimeMs,
            useVpn = snapshot.useVpn,
            submittedAt = snapshot.submittedAt,
            confirmedAt = snapshot.confirmedAt,
        )
        return recoveredPublic
    }

    suspend fun processDueJobs(
        preparer: suspend (
            batchId: String,
            clazzType: String,
            clazzId: String,
            useVpn: Boolean,
        ) -> String,
    ) {
        val jobIds = jobs.keys.toList()
        for (jobId in jobIds) {
            val job = jobs[jobId] ?: continue
            runCatching {
                when (job.public.status) {
                    JobStatus.WAITING -> processWaitingJob(jobId, job, preparer)
                    JobStatus.RETRY_WAIT -> {
                        if (nowMs() >= (job.public.nextAttemptAt ?: Long.MAX_VALUE)) {
                            markSubmitting(jobId)
                            submit(jobId)
                        }
                    }
                    JobStatus.SUBMITTED -> {
                        if (nowMs() >= (job.public.nextConfirmAt ?: Long.MAX_VALUE)) {
                            confirm(jobId)
                        }
                    }
                    else -> Unit
                }
            }.onFailure { failure ->
                val current = jobs[jobId] ?: return@onFailure
                if (current.public.status in JobStateMachine.active) {
                    terminal(
                        jobId,
                        JobStatus.FAILED,
                        failure.message ?: failure::class.simpleName ?: "任务执行失败",
                    )
                }
            }
        }
    }

    fun addJob(
        id: String,
        owner: String,
        authToken: String,
        batchId: String,
        batchBeginTime: String,
        startTimeMs: Long,
        clazzType: String,
        clazzId: String,
        secretVal: String,
        courseName: String,
        teacher: String,
        maxAttempts: Int,
        minIntervalMs: Int,
        maxIntervalMs: Int,
        firstOffsetMs: Int = 0,
        intervalMode: IntervalMode = IntervalMode.RANDOM,
        channel: ChannelKind = ChannelKind.DIRECT,
        useVpn: Boolean = false,
        alternativeGroupId: String? = null,
        alternativePriority: Int = 0,
        linkGroupId: String? = null,
        selectionOptions: SelectionOptions? = null,
    ): QueueJob {
        require(id !in jobs) { "任务已存在" }
        require(maxAttempts > 0) { "最大尝试次数必须大于 0" }
        require(minIntervalMs > 0 && maxIntervalMs >= minIntervalMs) { "重试间隔无效" }

        val createdAt = nowMs()
        val public = QueueJob(
            id = id,
            owner = owner,
            batchId = batchId,
            batchBeginTime = batchBeginTime,
            clazzType = clazzType,
            clazzId = clazzId,
            courseName = courseName,
            teacher = teacher,
            maxAttempts = maxAttempts,
            minIntervalMs = minIntervalMs,
            maxIntervalMs = maxIntervalMs,
            firstOffsetMs = firstOffsetMs,
            intervalMode = intervalMode,
            channel = channel,
            alternativeGroupId = alternativeGroupId,
            alternativePriority = alternativePriority,
            linkGroupId = linkGroupId,
            nextAttemptAt = startTimeMs + firstOffsetMs,
            createdAt = createdAt,
            updatedAt = createdAt,
        )
        jobs[id] = QueueJobInternal(
            public = public,
            authToken = authToken,
            secretVal = secretVal,
            selectionOptions = selectionOptions,
            startTimeMs = startTimeMs,
            useVpn = useVpn,
        )
        return public
    }

    fun markPrepared(jobId: String, freshSecret: String) {
        val job = jobs[jobId] ?: return
        require(job.public.status == JobStatus.PREPARING) { "任务不在准备状态" }
        val firstAttemptAt = job.startTimeMs + job.public.firstOffsetMs
        jobs[jobId] = job.copy(
            secretVal = freshSecret,
            public = job.public.copy(
                status = JobStatus.WAITING,
                prepared = true,
                message = "等待提交",
                nextAttemptAt = maxOf(firstAttemptAt, nowMs()),
                updatedAt = nowMs(),
            ),
        )
    }

    fun markPreparing(jobId: String) {
        transition(jobId, setOf(JobStatus.WAITING), JobStatus.PREPARING, "正在刷新教学班参数")
    }

    fun markSubmitting(jobId: String) {
        transition(
            jobId,
            setOf(JobStatus.WAITING, JobStatus.RETRY_WAIT),
            JobStatus.SUBMITTING,
            "正在提交",
        )
    }

    fun cancel(jobId: String): Boolean {
        val job = jobs[jobId] ?: return false
        return when (job.public.status) {
            in JobStateMachine.cancelable -> {
                terminal(jobId, JobStatus.CANCELLED, "任务已取消")
                true
            }
            JobStatus.SUBMITTING -> {
                jobs[jobId] = job.copy(
                    cancelRequested = true,
                    public = job.public.copy(message = "取消中", updatedAt = nowMs()),
                )
                true
            }
            else -> false
        }
    }

    fun requestCancellationForActiveJobs(): Int = jobs.values
        .filter { it.public.status in JobStateMachine.active }
        .map { it.public.id }
        .toList()
        .count(::cancel)

    suspend fun submit(jobId: String) {
        val job = jobs[jobId] ?: return
        if (job.public.status != JobStatus.SUBMITTING) return
        val secret = job.secretVal ?: run {
            terminal(jobId, JobStatus.FAILED, "缺少教学班安全参数")
            return
        }

        val attempts = job.public.attempts + 1
        jobs[jobId] = job.copy(
            public = job.public.copy(
                attempts = attempts,
                message = "第 $attempts 次提交",
                updatedAt = nowMs(),
            ),
        )
        val current = jobs.getValue(jobId)
        val result = submitter(
            current.authToken,
            current.public.batchId,
            current.public.clazzType,
            current.public.clazzId,
            secret,
            current.selectionOptions,
            current.useVpn,
        )
        applySubmitResult(jobId, result)
    }

    suspend fun confirm(jobId: String) {
        val job = jobs[jobId] ?: return
        if (job.public.status != JobStatus.SUBMITTED) return
        val selected = selectedChecker(
            job.authToken,
            job.public.batchId,
            job.public.clazzId,
            job.useVpn,
        )
        if (selected) {
            jobs[jobId] = job.copy(
                confirmedAt = nowMs(),
                public = job.public.copy(
                    status = JobStatus.SELECTED,
                    message = "已确认选中",
                    confirmationSource = "polling",
                    updatedAt = nowMs(),
                ),
            )
            cancelAlternativeSiblings(jobs.getValue(jobId))
            return
        }

        val currentTime = nowMs()
        if (currentTime >= (job.public.confirmDeadline ?: currentTime)) {
            terminal(jobId, JobStatus.UNCONFIRMED, "校方已接收，最终结果待确认")
        } else {
            jobs[jobId] = job.copy(
                public = job.public.copy(
                    nextConfirmAt = currentTime + BehaviorConstants.confirmPollIntervalMs,
                    message = "已提交，等待校方最终结果",
                    updatedAt = currentTime,
                ),
            )
        }
    }

    private suspend fun processWaitingJob(
        jobId: String,
        job: QueueJobInternal,
        preparer: suspend (String, String, String, Boolean) -> String,
    ) {
        val currentTime = nowMs()
        if (!job.public.prepared) {
            if (currentTime < job.startTimeMs - BehaviorConstants.prepareLeadMs) return
            markPreparing(jobId)
            val freshSecret = preparer(
                job.public.batchId,
                job.public.clazzType,
                job.public.clazzId,
                job.useVpn,
            )
            markPrepared(jobId, freshSecret)
            return
        }
        if (currentTime >= (job.public.nextAttemptAt ?: Long.MAX_VALUE)) {
            markSubmitting(jobId)
            submit(jobId)
        }
    }

    private fun applySubmitResult(jobId: String, result: RemoteResult) {
        val job = jobs[jobId] ?: return
        if (job.public.status != JobStatus.SUBMITTING) return
        when {
            result.submitted -> {
                val currentTime = nowMs()
                jobs[jobId] = job.copy(
                    secretVal = null,
                    selectionOptions = null,
                    submittedAt = currentTime,
                    public = job.public.copy(
                        status = JobStatus.SUBMITTED,
                        message = result.message.ifBlank { "已提交校方队列" },
                        nextConfirmAt = currentTime,
                        confirmDeadline = currentTime + BehaviorConstants.confirmWindowMs,
                        updatedAt = currentTime,
                    ),
                )
            }
            job.cancelRequested -> terminal(jobId, JobStatus.CANCELLED, "任务已取消")
            result.code == 301 -> terminal(jobId, JobStatus.NEEDS_CONFIRMATION, result.message)
            result.authExpired -> terminal(jobId, JobStatus.AUTH_EXPIRED, result.message)
            result.retryable && job.public.attempts < job.public.maxAttempts -> {
                val delay = nextRetryDelay(job)
                val currentTime = nowMs()
                jobs[jobId] = job.copy(
                    public = job.public.copy(
                        status = JobStatus.RETRY_WAIT,
                        message = "${result.message} · 下次间隔 $delay ms",
                        nextAttemptAt = currentTime + delay,
                        updatedAt = currentTime,
                    ),
                )
            }
            else -> terminal(jobId, JobStatus.FAILED, result.message)
        }
    }

    private fun nextRetryDelay(job: QueueJobInternal): Long {
        val low = job.public.minIntervalMs
        val high = job.public.maxIntervalMs
        if (job.public.intervalMode == IntervalMode.FIXED || low >= high) return low.toLong()
        return random.nextInt(low, high + 1).toLong()
    }

    private fun transition(
        jobId: String,
        allowedFrom: Set<JobStatus>,
        status: JobStatus,
        message: String,
    ) {
        val job = jobs[jobId] ?: return
        require(job.public.status in allowedFrom) { "任务状态不允许此操作" }
        jobs[jobId] = job.copy(
            public = job.public.copy(status = status, message = message, updatedAt = nowMs()),
        )
    }

    private fun terminal(jobId: String, status: JobStatus, message: String) {
        require(status in JobStateMachine.terminal)
        val job = jobs[jobId] ?: return
        jobs[jobId] = job.copy(
            secretVal = null,
            selectionOptions = null,
            public = job.public.copy(status = status, message = message, updatedAt = nowMs()),
        )
    }

    private fun cancelAlternativeSiblings(selected: QueueJobInternal) {
        val groupId = selected.public.alternativeGroupId ?: return
        jobs.values
            .filter { candidate ->
                candidate.public.id != selected.public.id &&
                    candidate.public.owner == selected.public.owner &&
                    candidate.public.alternativeGroupId == groupId &&
                    candidate.public.status in JobStateMachine.active
            }
            .map { it.public.id }
            .forEach { siblingId ->
                terminal(siblingId, JobStatus.CANCELLED, "同组课程已选中，备选已取消")
            }
    }
}
