package cn.edu.nuist.xsxk.ui

import cn.edu.nuist.xsxk.data.remote.XsxkResponseParser
import cn.edu.nuist.xsxk.data.local.QueueStore
import cn.edu.nuist.xsxk.data.repository.ActiveSession
import cn.edu.nuist.xsxk.data.repository.CaptchaChallenge
import cn.edu.nuist.xsxk.data.repository.XsxkRepository
import cn.edu.nuist.xsxk.domain.model.BatchInfo
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.CourseClass
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import cn.edu.nuist.xsxk.domain.usecase.QueueEngine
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
    val queue: List<QueueJob> = emptyList(),
    val unreadableQueueSnapshotCount: Int = 0,
    val selectedCourses: List<CourseClass> = emptyList(),
    val selectedLoading: Boolean = false,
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

    fun refreshCourses() {
        val current = mutableState.value
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        scope.launch {
            mutableState.update { it.copy(coursesLoading = true, error = null) }
            runCatching {
                repository.getCourses(
                    session = session,
                    batchId = batch.code,
                    type = type.teachingClassType,
                    pageNumber = 1,
                    pageSize = 100,
                )
            }.onSuccess { page ->
                mutableState.update { it.copy(courses = page.rows, coursesLoading = false) }
            }.onFailure(::showError)
        }
    }

    fun addToQueue(course: CourseClass) {
        val current = mutableState.value
        val session = current.session ?: return
        val batch = current.selectedBatch ?: return
        val type = current.selectedType ?: return
        val secretVal = course.secretVal
        if (secretVal.isNullOrBlank()) {
            mutableState.update { it.copy(error = "课程缺少教学班安全参数，请刷新后重试") }
            return
        }
        val now = Clock.System.now().toEpochMilliseconds()
        if (current.queue.any { it.clazzId == course.clazzId && it.status != JobStatus.CANCELLED }) {
            mutableState.update { it.copy(error = "该教学班已在队列中") }
            return
        }
        runCatching {
            val engine = queueEngine ?: createQueueEngine(session).also { queueEngine = it }
            val channel = when (current.channel) {
                ChannelKind.DUAL -> session.primary.channel
                else -> current.channel
            }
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
                maxAttempts = 30,
                minIntervalMs = 200,
                maxIntervalMs = 800,
                channel = channel,
                useVpn = channel == ChannelKind.VPN,
            )
            publishQueue(engine, session)
            mutableState.update { it.copy(section = AppSection.QUEUE) }
            startQueueRunner(engine, session)
        }.onFailure(::showError)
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
                )
            }
            if (selectedType != null) {
                runCatching {
                    repository.getCourses(
                        session = session,
                        batchId = batch.code,
                        type = selectedType.teachingClassType,
                        pageNumber = 1,
                        pageSize = 100,
                    )
                }.onSuccess { page ->
                    mutableState.update { it.copy(courses = page.rows, coursesLoading = false) }
                }.onFailure(::showError)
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

    private fun parseBatchStart(value: String): Long {
        require(value.isNotBlank()) { "批次缺少开始时间" }
        return LocalDateTime.parse(value.trim().replace(' ', 'T'))
            .toInstant(TimeZone.of("Asia/Shanghai"))
            .toEpochMilliseconds()
    }
}
