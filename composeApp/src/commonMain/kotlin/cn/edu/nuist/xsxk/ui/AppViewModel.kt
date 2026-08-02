package cn.edu.nuist.xsxk.ui

import cn.edu.nuist.xsxk.data.remote.XsxkResponseParser
import cn.edu.nuist.xsxk.data.local.QueueStore
import cn.edu.nuist.xsxk.data.repository.ActiveSession
import cn.edu.nuist.xsxk.data.repository.CaptchaChallenge
import cn.edu.nuist.xsxk.data.repository.XsxkRepository
import cn.edu.nuist.xsxk.domain.model.BatchInfo
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.CourseClass
import cn.edu.nuist.xsxk.domain.model.IntervalMode
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import cn.edu.nuist.xsxk.domain.usecase.QueueEngine
import cn.edu.nuist.xsxk.official.OfficialPageQueueBridge
import cn.edu.nuist.xsxk.official.OfficialPageQueueRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.datetime.Clock
import kotlinx.datetime.LocalDateTime
import kotlinx.datetime.TimeZone
import kotlinx.datetime.toInstant

enum class LoginMode {
    PASSWORD,
    TOKEN,
}

enum class AppSection {
    COURSES,
    QUEUE,
    SELECTED,
    SETTINGS,
}

data class QueueDraft(
    val course: CourseClass,
    val alternativeToJobId: String? = null,
    val channel: ChannelKind = ChannelKind.DIRECT,
    val maxAttemptsText: String = "10",
    val intervalMode: IntervalMode = IntervalMode.RANDOM,
    val minIntervalText: String = "50",
    val maxIntervalText: String = "200",
    val firstOffsetText: String = "0",
)

data class QueueEditDraft(
    val jobId: String,
    val maxAttemptsText: String,
    val intervalMode: IntervalMode,
    val minIntervalText: String,
    val maxIntervalText: String,
    val firstOffsetText: String,
)

data class RetryConfig(
    val maxAttempts: Int,
    val minIntervalMs: Int,
    val maxIntervalMs: Int,
    val firstOffsetMs: Int,
    val intervalMode: IntervalMode,
)

data class AppUiState(
    val loginMode: LoginMode = LoginMode.PASSWORD,
    val channel: ChannelKind = ChannelKind.DIRECT,
    val username: String = "",
    val password: String = "",
    val token: String = "",
    val captchaText: String = "",
    val captchaChallenge: CaptchaChallenge? = null,
    val loginLoading: Boolean = false,
    val captchaLoading: Boolean = false,
    val error: String? = null,
    val session: ActiveSession? = null,
    val section: AppSection = AppSection.COURSES,
    val batches: List<BatchInfo> = emptyList(),
    val selectedBatch: BatchInfo? = null,
    val teachingTypes: List<TeachingClassType> = emptyList(),
    val selectedType: TeachingClassType? = null,
    val courses: List<CourseClass> = emptyList(),
    val courseSearch: String = "",
    val coursesLoading: Boolean = false,
    val courseTotal: Int = 0,
    val coursePage: Int = 1,
    val coursePageSize: Int = 50,
    val queue: List<QueueJob> = emptyList(),
    val unreadableQueueSnapshotCount: Int = 0,
    val selectedCourses: List<CourseClass> = emptyList(),
    val selectedLoading: Boolean = false,
    val queueAddDraft: QueueDraft? = null,
    val queueEditDraft: QueueEditDraft? = null,
    val queueActionLoading: Boolean = false,
    val pendingWithdrawal: CourseClass? = null,
    val withdrawalLoading: Boolean = false,
)

class AppViewModel(
    private val repository: XsxkRepository,
    private val queueStore: QueueStore,
    private val scope: CoroutineScope,
    private val responseParser: XsxkResponseParser = XsxkResponseParser(),
) {
    private val mutableState = MutableStateFlow(AppUiState())
    val state: StateFlow<AppUiState> = mutableState.asStateFlow()
    private var queueEngine: QueueEngine? = null
    private var queueRunner: Job? = null

    fun setLoginMode(value: LoginMode) = updateLogin { copy(loginMode = value, error = null) }
    fun setChannel(value: ChannelKind) = updateLogin {
        copy(channel = value, captchaChallenge = null, captchaText = "", error = null)
    }
    fun setUsername(value: String) = updateLogin { copy(username = value) }
    fun setPassword(value: String) = updateLogin { copy(password = value) }
    fun setToken(value: String) = updateLogin { copy(token = value) }
    fun setCaptchaText(value: String) = updateLogin { copy(captchaText = value) }
    fun setSection(value: AppSection) = mutableState.update { it.copy(section = value) }
    fun setCourseSearch(value: String) = mutableState.update { it.copy(courseSearch = value) }
    fun clearError() = mutableState.update { it.copy(error = null) }

    fun requestCaptcha() {
        val current = mutableState.value
        if (current.username.isBlank() || current.password.isBlank()) {
            mutableState.update { it.copy(error = "请输入学号和密码") }
            return
        }
        scope.launch {
            mutableState.update { it.copy(captchaLoading = true, error = null) }
            runCatching {
                repository.requestCaptcha(
                    channel = current.channel,
                    username = current.username,
                    password = current.password,
                )
            }.onSuccess { challenge ->
                mutableState.update {
                    it.copy(
                        captchaChallenge = challenge,
                        captchaText = "",
                        captchaLoading = false,
                    )
                }
            }.onFailure(::showError)
        }
    }

    fun login() {
        val current = mutableState.value
        if (current.loginLoading) return
        scope.launch {
            mutableState.update { it.copy(loginLoading = true, error = null) }
            runCatching {
                when (current.loginMode) {
                    LoginMode.PASSWORD -> {
                        val challenge = current.captchaChallenge ?: error("请先获取验证码")
                        require(current.captchaText.isNotBlank()) { "请输入验证码" }
                        repository.loginWithPassword(
                            username = current.username,
                            password = current.password,
                            captcha = current.captchaText,
                            challenge = challenge,
                            requestedChannel = current.channel,
                        )
                    }
                    LoginMode.TOKEN -> repository.loginWithToken(
                        token = current.token,
                        requestedChannel = current.channel,
                        username = current.username,
                        password = current.password,
                    )
                }
            }.onSuccess { session ->
                onLoggedIn(session)
            }.onFailure(::showError)
        }
    }

    fun logout() {
        queueRunner?.cancel()
        queueRunner = null
        queueEngine = null
        mutableState.value = AppUiState(
            loginMode = mutableState.value.loginMode,
            channel = mutableState.value.channel,
        )
    }

    fun selectBatch(batch: BatchInfo) {
        val session = mutableState.value.session ?: return
        scope.launch {
            mutableState.update {
                it.copy(
                    selectedBatch = batch,
                    teachingTypes = emptyList(),
                    selectedType = null,
                    courses = emptyList(),
                    courseTotal = 0,
                    coursePage = 1,
                    coursesLoading = true,
                    error = null,
                )
            }
            loadBatch(session, batch)
        }
    }

    fun selectTeachingType(type: TeachingClassType) {
        mutableState.update { it.copy(selectedType = type) }
        refreshCourses()
    }

    fun refreshCourses() = loadCoursePage(1)

    fun loadCoursePage(page: Int) {
        val current = mutableState.value
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        val requested = maxOf(1, page)
        scope.launch {
            mutableState.update { it.copy(coursesLoading = true, error = null) }
            runCatching {
                repository.getCourses(
                    session = session,
                    batchId = batch.code,
                    type = type.teachingClassType,
                    pageNumber = requested,
                    pageSize = current.coursePageSize,
                )
            }.onSuccess { pageResult ->
                mutableState.update {
                    it.copy(
                        courses = pageResult.rows,
                        coursesLoading = false,
                        courseTotal = pageResult.total,
                        coursePage = pageResult.pageNumber,
                    )
                }
            }.onFailure(::showError)
        }
    }

    fun nextCoursePage() {
        val current = mutableState.value
        if (current.coursePage * current.coursePageSize < current.courseTotal) {
            loadCoursePage(current.coursePage + 1)
        }
    }

    fun prevCoursePage() {
        val current = mutableState.value
        if (current.coursePage > 1) loadCoursePage(current.coursePage - 1)
    }

    fun addToQueue(course: CourseClass) {
        val current = mutableState.value
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        runCatching {
            addCourseToQueue(
                course = course,
                session = session,
                batch = batch,
                type = type,
                channel = resolveChannel(current.channel, session),
                retry = RetryConfig(maxAttempts = 30, minIntervalMs = 200, maxIntervalMs = 800, firstOffsetMs = 0, intervalMode = IntervalMode.RANDOM),
                alternativeToJobId = null,
                navigateToQueue = true,
            )
        }.onFailure(::showError)
    }

    fun addFromOfficialPage(request: OfficialPageQueueRequest) {
        val current = mutableState.value
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        if (!OfficialPageQueueBridge.matchesContext(request, batch.code, type.teachingClassType)) {
            mutableState.update {
                it.copy(error = "官方页面课程与当前批次或类别不一致，请切换后重试")
            }
            return
        }
        addToQueue(OfficialPageQueueBridge.asCourse(request))
    }

    fun openQueueAdd(course: CourseClass) {
        val current = mutableState.value
        val session = current.session ?: return
        if (course.secretVal.isNullOrBlank()) {
            mutableState.update { it.copy(error = "课程缺少教学班安全参数，请刷新后重试") }
            return
        }
        mutableState.update {
            it.copy(
                queueAddDraft = QueueDraft(
                    course = course,
                    channel = resolveChannel(current.channel, session),
                ),
            )
        }
    }

    fun requestWithdrawal(course: CourseClass) {
        val batch = mutableState.value.selectedBatch ?: return
        if (!course.isSelected || !course.canWithdraw) {
            mutableState.update { it.copy(error = "该课程当前不可退选") }
            return
        }
        if (!batch.canSelect || (batch.tacticCode.isNotBlank() && batch.tacticCode !in setOf("01", "03"))) {
            mutableState.update { it.copy(error = "当前批次策略不支持退选") }
            return
        }
        if (course.secretVal.isNullOrBlank()) {
            mutableState.update { it.copy(error = "课程缺少教学班安全参数，无法退选") }
            return
        }
        mutableState.update { it.copy(pendingWithdrawal = course, error = null) }
    }

    fun dismissWithdrawal() = mutableState.update {
        if (it.withdrawalLoading) it else it.copy(pendingWithdrawal = null)
    }

    fun confirmWithdrawal() {
        val current = mutableState.value
        val course = current.pendingWithdrawal ?: return
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        val secretVal = course.secretVal ?: return
        if (current.withdrawalLoading) return
        mutableState.update { it.copy(withdrawalLoading = true, error = null) }
        scope.launch {
            runCatching {
                repository.deleteClass(
                    session = session,
                    channel = resolveChannel(current.channel, session),
                    batchId = batch.code,
                    clazzType = type.teachingClassType,
                    clazzId = course.clazzId,
                    secretVal = secretVal,
                ).also { result -> if (!result.success) error(result.message) }
            }.onSuccess {
                mutableState.update { it.copy(pendingWithdrawal = null, withdrawalLoading = false) }
                loadCoursePage(current.coursePage)
            }.onFailure { failure ->
                showError(failure)
                mutableState.update { it.copy(withdrawalLoading = false) }
            }
        }
    }

    fun dismissQueueAdd() = mutableState.update { it.copy(queueAddDraft = null) }

    fun updateQueueAdd(transform: (QueueDraft) -> QueueDraft) {
        mutableState.update { state ->
            val draft = state.queueAddDraft ?: return@update state
            state.copy(queueAddDraft = transform(draft))
        }
    }

    fun submitQueueAdd() {
        val current = mutableState.value
        val draft = current.queueAddDraft ?: return
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        if (current.queueActionLoading) return
        val retry = runCatching {
            parseRetryConfig(
                maxAttemptsText = draft.maxAttemptsText,
                intervalMode = draft.intervalMode,
                minIntervalText = draft.minIntervalText,
                maxIntervalText = draft.maxIntervalText,
                firstOffsetText = draft.firstOffsetText,
            )
        }.getOrElse { failure ->
            showError(failure)
            return
        }
        mutableState.update { it.copy(queueActionLoading = true, error = null) }
        runCatching {
            addCourseToQueue(
                course = draft.course,
                session = session,
                batch = batch,
                type = type,
                channel = draft.channel,
                retry = retry,
                alternativeToJobId = draft.alternativeToJobId,
                navigateToQueue = true,
            )
        }.onSuccess {
            mutableState.update { it.copy(queueAddDraft = null, queueActionLoading = false) }
        }.onFailure { failure ->
            showError(failure)
            mutableState.update { it.copy(queueActionLoading = false) }
        }
    }

    fun openQueueEdit(job: QueueJob) {
        mutableState.update {
            it.copy(
                queueEditDraft = QueueEditDraft(
                    jobId = job.id,
                    maxAttemptsText = job.maxAttempts.toString(),
                    intervalMode = job.intervalMode,
                    minIntervalText = job.minIntervalMs.toString(),
                    maxIntervalText = job.maxIntervalMs.toString(),
                    firstOffsetText = job.firstOffsetMs.toString(),
                ),
            )
        }
    }

    fun dismissQueueEdit() = mutableState.update { it.copy(queueEditDraft = null) }

    fun updateQueueEdit(transform: (QueueEditDraft) -> QueueEditDraft) {
        mutableState.update { state ->
            val draft = state.queueEditDraft ?: return@update state
            state.copy(queueEditDraft = transform(draft))
        }
    }

    fun submitQueueEdit() {
        val current = mutableState.value
        val draft = current.queueEditDraft ?: return
        val session = current.session ?: return
        val engine = queueEngine ?: return
        if (current.queueActionLoading) return
        val retry = runCatching {
            parseRetryConfig(
                maxAttemptsText = draft.maxAttemptsText,
                intervalMode = draft.intervalMode,
                minIntervalText = draft.minIntervalText,
                maxIntervalText = draft.maxIntervalText,
                firstOffsetText = draft.firstOffsetText,
            )
        }.getOrElse { failure ->
            showError(failure)
            return
        }
        mutableState.update { it.copy(queueActionLoading = true, error = null) }
        runCatching {
            engine.updateJobConfig(
                owner = session.primary.student.studentId,
                jobId = draft.jobId,
                maxAttempts = retry.maxAttempts,
                minIntervalMs = retry.minIntervalMs,
                maxIntervalMs = retry.maxIntervalMs,
                firstOffsetMs = retry.firstOffsetMs,
                intervalMode = retry.intervalMode,
            )
            publishQueue(engine, session)
        }.onSuccess {
            mutableState.update { it.copy(queueEditDraft = null, queueActionLoading = false) }
        }.onFailure { failure ->
            showError(failure)
            mutableState.update { it.copy(queueActionLoading = false) }
        }
    }

    fun cancelQueueJob(jobId: String) {
        val session = mutableState.value.session ?: return
        val engine = queueEngine ?: return
        engine.cancel(jobId)
        publishQueue(engine, session)
    }

    fun cancelActiveQueueJobs() {
        val session = mutableState.value.session ?: return
        val engine = queueEngine ?: return
        engine.requestCancellationForActiveJobs()
        publishQueue(engine, session)
    }

    fun clearUnreadableQueueSnapshots() {
        val session = mutableState.value.session ?: return
        runCatching {
            queueStore.deleteUnreadable(session.primary.student.studentId)
        }.onSuccess {
            mutableState.update { state -> state.copy(unreadableQueueSnapshotCount = 0) }
        }.onFailure(::showError)
    }

    fun refreshSelected() {
        val current = mutableState.value
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        scope.launch {
            mutableState.update { it.copy(selectedLoading = true, error = null) }
            runCatching {
                val result = repository.getSelectedClasses(session, batch.code)
                if (!result.success) error(result.message)
                responseParser.parseSelectedCourses(result.dataJson)
            }.onSuccess { courses ->
                mutableState.update {
                    it.copy(
                        selectedCourses = courses,
                        selectedLoading = false,
                    )
                }
            }.onFailure(::showError)
        }
    }

    private suspend fun onLoggedIn(session: ActiveSession) {
        val engine = createQueueEngine(session)
        val owner = session.primary.student.studentId
        val restored = queueStore.load(owner)
        restored.snapshots.forEach { snapshot -> engine.restore(snapshot, session.token) }
        queueEngine = engine
        val batches = session.primary.student.batches.filter(BatchInfo::canSelect)
        val selectedBatch = batches.firstOrNull() ?: session.primary.student.batches.firstOrNull()
        mutableState.update {
            it.copy(
                session = session,
                batches = session.primary.student.batches,
                selectedBatch = selectedBatch,
                password = "",
                token = "",
                captchaText = "",
                captchaChallenge = null,
                loginLoading = false,
                queue = engine.listJobs(owner),
                unreadableQueueSnapshotCount = restored.unreadableCount,
                error = when {
                    restored.unreadableCount > 0 -> "有 ${restored.unreadableCount} 个任务快照无法读取，已跳过"
                    selectedBatch == null -> "当前没有可用批次"
                    else -> null
                },
            )
        }
        startQueueRunner(engine, session)
        if (selectedBatch != null) loadBatch(session, selectedBatch)
    }

    private suspend fun loadBatch(session: ActiveSession, batch: BatchInfo) {
        runCatching {
            val refresh = repository.refreshBatch(session, batch.code)
            if (!refresh.success) error(refresh.message)
            repository.getTeachingClassTypes(session, batch.code)
        }.onSuccess { types ->
            val selectedType = types.firstOrNull()
            mutableState.update {
                it.copy(
                    teachingTypes = types,
                    selectedType = selectedType,
                    coursesLoading = selectedType != null,
                    courseTotal = 0,
                    coursePage = 1,
                )
            }
            if (selectedType != null) {
                loadCoursePage(1)
            }
        }.onFailure(::showError)
    }

    private fun showError(error: Throwable) {
        mutableState.update {
            it.copy(
                loginLoading = false,
                captchaLoading = false,
                coursesLoading = false,
                selectedLoading = false,
                queueActionLoading = false,
                error = error.message ?: error::class.simpleName ?: "未知错误",
            )
        }
    }

    private inline fun updateLogin(transform: AppUiState.() -> AppUiState) {
        mutableState.update(transform)
    }

    private fun createQueueEngine(session: ActiveSession) = QueueEngine(
        submitter = { _, batchId, clazzType, clazzId, secretVal, options, useVpn ->
            repository.addClass(
                session = session,
                channel = if (useVpn) ChannelKind.VPN else session.primary.channel,
                batchId = batchId,
                clazzType = clazzType,
                clazzId = clazzId,
                secretVal = secretVal,
                options = options,
            )
        },
        selectedChecker = { _, batchId, clazzId, useVpn ->
            val channel = if (useVpn) ChannelKind.VPN else session.primary.channel
            val result = repository.getSelectedClasses(session, batchId, channel)
            if (!result.success) error(result.message)
            responseParser.parseSelectedCourses(result.dataJson).any { it.clazzId == clazzId }
        },
        nowMs = { Clock.System.now().toEpochMilliseconds() },
    )

    private fun startQueueRunner(engine: QueueEngine, session: ActiveSession) {
        if (queueRunner?.isActive == true) return
        queueRunner = scope.launch {
            while (isActive && engine.hasActiveJobs()) {
                engine.processDueJobs { batchId, clazzType, clazzId, useVpn ->
                    val channel = if (useVpn) ChannelKind.VPN else session.primary.channel
                    val refresh = repository.refreshBatch(session, batchId, channel)
                    if (!refresh.success) error(refresh.message)
                    repository.getCourses(
                        session = session,
                        batchId = batchId,
                        type = clazzType,
                        pageNumber = 1,
                        pageSize = 10,
                        clazzId = clazzId,
                        channel = channel,
                    ).rows.firstOrNull { it.clazzId == clazzId }?.secretVal
                        ?.takeIf(String::isNotBlank)
                        ?: error("刷新教学班安全参数失败")
                }
                publishQueue(engine, session)
                delay(50)
            }
        }
    }

    private fun publishQueue(engine: QueueEngine, session: ActiveSession) {
        val owner = session.primary.student.studentId
        val jobs = engine.listJobs(owner)
        queueStore.replaceAll(owner, engine.snapshots(owner))
        mutableState.update { it.copy(queue = jobs, unreadableQueueSnapshotCount = 0) }
    }

    private fun addCourseToQueue(
        course: CourseClass,
        session: ActiveSession,
        batch: BatchInfo,
        type: TeachingClassType,
        channel: ChannelKind,
        retry: RetryConfig,
        alternativeToJobId: String?,
        navigateToQueue: Boolean,
    ) {
        val secretVal = course.secretVal
        if (secretVal.isNullOrBlank()) error("课程缺少教学班安全参数，请刷新后重试")
        val current = mutableState.value
        if (current.queue.any { it.clazzId == course.clazzId && it.status != JobStatus.CANCELLED }) {
            error("该教学班已在队列中")
        }
        val engine = queueEngine ?: createQueueEngine(session).also { queueEngine = it }
        val now = Clock.System.now().toEpochMilliseconds()
        engine.addJob(
            id = "${course.clazzId}-$now",
            owner = session.primary.student.studentId,
            authToken = session.token,
            batchId = batch.code,
            batchBeginTime = batch.beginTime,
            startTimeMs = parseBatchStart(batch.beginTime),
            clazzType = type.teachingClassType,
            clazzId = course.clazzId,
            secretVal = secretVal,
            courseName = course.courseName,
            teacher = course.teacher,
            maxAttempts = retry.maxAttempts,
            minIntervalMs = retry.minIntervalMs,
            maxIntervalMs = retry.maxIntervalMs,
            firstOffsetMs = retry.firstOffsetMs,
            intervalMode = retry.intervalMode,
            channel = channel,
            useVpn = channel == ChannelKind.VPN,
            alternativeToJobId = alternativeToJobId,
        )
        publishQueue(engine, session)
        if (navigateToQueue) {
            mutableState.update { it.copy(section = AppSection.QUEUE) }
        }
        startQueueRunner(engine, session)
    }

    private fun resolveChannel(requested: ChannelKind, session: ActiveSession): ChannelKind {
        val resolved = if (requested == ChannelKind.DUAL) session.primary.channel else requested
        return if (resolved in session.availableChannels) resolved else session.primary.channel
    }

    private fun parseRetryConfig(
        maxAttemptsText: String,
        intervalMode: IntervalMode,
        minIntervalText: String,
        maxIntervalText: String,
        firstOffsetText: String,
    ): RetryConfig {
        val maxAttempts = maxAttemptsText.toIntOrNull()
        require(maxAttempts != null && maxAttempts in 1..10) { "尝试次数需为 1-10 的整数" }
        val minInterval = minIntervalText.toIntOrNull()
        require(minInterval != null && minInterval in 10..5_000) { "间隔需为 10-5000 ms" }
        val maxIntervalRaw = maxIntervalText.toIntOrNull()
        require(maxIntervalRaw != null && maxIntervalRaw in 10..5_000) { "间隔需为 10-5000 ms" }
        val maxInterval = if (intervalMode == IntervalMode.FIXED) minInterval else maxIntervalRaw
        if (intervalMode == IntervalMode.RANDOM) {
            require(maxInterval >= minInterval) { "随机间隔下限不能大于上限" }
        }
        val firstOffset = firstOffsetText.toIntOrNull()
        require(firstOffset != null && firstOffset in -60_000..60_000) { "首请求偏移无效（-60000~60000 ms）" }
        return RetryConfig(
            maxAttempts = maxAttempts,
            minIntervalMs = minInterval,
            maxIntervalMs = maxInterval,
            firstOffsetMs = firstOffset,
            intervalMode = intervalMode,
        )
    }

    private fun parseBatchStart(value: String): Long {
        require(value.isNotBlank()) { "批次缺少开始时间" }
        return LocalDateTime.parse(value.trim().replace(' ', 'T'))
            .toInstant(TimeZone.of("Asia/Shanghai"))
            .toEpochMilliseconds()
    }
}
