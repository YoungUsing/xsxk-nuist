package cn.edu.nuist.xsxk.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager
import cn.edu.nuist.xsxk.MainActivity
import cn.edu.nuist.xsxk.XsxkApplication
import cn.edu.nuist.xsxk.domain.usecase.QueueBackgroundPlan
import cn.edu.nuist.xsxk.domain.usecase.planQueueBackground
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

class QueueForegroundService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var alarmScheduler: QueueAlarmScheduler
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        alarmScheduler = QueueAlarmScheduler(this)
        val state = (application as XsxkApplication).runtime.viewModel.state
        scope.launch {
            state.collectLatest { uiState ->
                applyPlan(planQueueBackground(uiState.queue, System.currentTimeMillis()))
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val state = (application as XsxkApplication).runtime.viewModel.state.value
        val plan = planQueueBackground(state.queue, System.currentTimeMillis())
        if (plan.activeCount == 0) {
            stopSelf()
            return START_NOT_STICKY
        }
        applyPlan(plan)
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        scope.cancel()
        releaseWakeLock()
        super.onDestroy()
    }

    private fun applyPlan(plan: QueueBackgroundPlan) {
        if (plan.activeCount == 0) {
            releaseWakeLock()
            alarmScheduler.cancel()
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }

        startForeground(NOTIFICATION_ID, buildNotification(plan))
        if (plan.shouldHoldWakeLock) {
            alarmScheduler.cancel()
            acquireWakeLock()
        } else {
            releaseWakeLock()
            plan.wakeUpAtMs?.let(alarmScheduler::schedule)
        }
    }

    private fun acquireWakeLock() {
        val current = wakeLock
        if (current?.isHeld == true) return
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "$packageName:queue-executor")
            .apply { acquire(WAKE_LOCK_TIMEOUT_MS) }
    }

    private fun releaseWakeLock() {
        wakeLock?.takeIf { it.isHeld }?.release()
        wakeLock = null
    }

    private fun buildNotification(plan: QueueBackgroundPlan): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val content = if (plan.shouldHoldWakeLock) {
            "${plan.activeCount} 个任务正在进入执行阶段"
        } else {
            "${plan.activeCount} 个任务等待目标时间"
        }
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("南信大选课队列")
            .setContentText(content)
            .setContentIntent(openApp)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .build()
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "选课队列",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "显示定时选课任务的后台运行状态"
            setShowBadge(false)
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    companion object {
        private const val CHANNEL_ID = "queue-executor"
        private const val NOTIFICATION_ID = 4101
        private const val WAKE_LOCK_TIMEOUT_MS = 90_000L

        fun start(context: Context): Boolean = runCatching {
            val intent = Intent(context, QueueForegroundService::class.java)
            context.startForegroundService(intent)
        }.isSuccess

        fun stop(context: Context) {
            context.stopService(Intent(context, QueueForegroundService::class.java))
        }
    }
}
