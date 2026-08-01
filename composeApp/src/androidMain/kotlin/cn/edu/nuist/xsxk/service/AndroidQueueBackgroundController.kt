package cn.edu.nuist.xsxk.service

import android.content.Context
import cn.edu.nuist.xsxk.domain.usecase.planQueueBackground
import cn.edu.nuist.xsxk.ui.AppUiState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

class AndroidQueueBackgroundController(
    context: Context,
    state: StateFlow<AppUiState>,
) {
    private val applicationContext = context.applicationContext
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val alarmScheduler = QueueAlarmScheduler(applicationContext)

    init {
        scope.launch {
            state.collectLatest { uiState ->
                val plan = planQueueBackground(uiState.queue, System.currentTimeMillis())
                if (plan.activeCount == 0) {
                    alarmScheduler.cancel()
                    QueueForegroundService.stop(applicationContext)
                } else {
                    if (plan.shouldHoldWakeLock) {
                        alarmScheduler.cancel()
                    } else {
                        plan.wakeUpAtMs?.let(alarmScheduler::schedule)
                    }
                    val started = QueueForegroundService.start(applicationContext)
                    if (!started && plan.shouldHoldWakeLock) {
                        alarmScheduler.schedule(System.currentTimeMillis() + START_RETRY_DELAY_MS)
                    }
                }
            }
        }
    }

    fun close() {
        scope.cancel()
        alarmScheduler.cancel()
        QueueForegroundService.stop(applicationContext)
    }

    private companion object {
        const val START_RETRY_DELAY_MS = 1_000L
    }
}
