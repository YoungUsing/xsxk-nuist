package cn.edu.nuist.xsxk.tray

import androidx.compose.foundation.layout.Row
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.School
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.window.ApplicationScope
import androidx.compose.ui.window.Notification
import androidx.compose.ui.window.Tray
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.rememberTrayState
import cn.edu.nuist.xsxk.AppRuntime
import cn.edu.nuist.xsxk.domain.model.JobStateMachine
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.ui.App
import java.awt.SystemTray

@Composable
fun ApplicationScope.DesktopApplication() {
    val runtime = remember { AppRuntime() }
    val uiState by runtime.viewModel.state.collectAsState()
    val trayState = rememberTrayState()
    val appIcon = rememberVectorPainter(Icons.Default.School)
    val traySupported = remember { SystemTray.isSupported() }
    val previousStatuses = remember { mutableStateMapOf<String, JobStatus>() }
    var isWindowVisible by remember { mutableStateOf(true) }
    var showCloseDialog by remember { mutableStateOf(false) }
    var runtimeClosed by remember { mutableStateOf(false) }
    val activeCount = uiState.queue.count { it.status in JobStateMachine.active }

    fun exitCleanly(cancelActiveJobs: Boolean) {
        if (runtimeClosed) return
        if (cancelActiveJobs) runtime.viewModel.cancelActiveQueueJobs()
        runtimeClosed = true
        runtime.close()
        exitApplication()
    }

    fun requestExit() {
        if (activeCount == 0) {
            exitCleanly(cancelActiveJobs = false)
        } else {
            isWindowVisible = true
            showCloseDialog = true
        }
    }

    DisposableEffect(runtime) {
        onDispose {
            if (!runtimeClosed) runtime.close()
        }
    }

    LaunchedEffect(uiState.queue) {
        uiState.queue.forEach { job ->
            val oldStatus = previousStatuses.put(job.id, job.status)
            if (
                traySupported &&
                !isWindowVisible &&
                oldStatus != null &&
                oldStatus != job.status &&
                job.status in JobStateMachine.terminal
            ) {
                trayState.sendNotification(
                    Notification(
                        title = job.courseName,
                        message = job.message,
                        type = job.status.notificationType(),
                    ),
                )
            }
        }
        previousStatuses.keys.retainAll(uiState.queue.mapTo(mutableSetOf()) { it.id })
    }

    if (traySupported) {
        Tray(
            state = trayState,
            icon = appIcon,
            tooltip = if (activeCount == 0) {
                "NUIST 选课"
            } else {
                "NUIST 选课 · $activeCount 个活动任务"
            },
            onAction = { isWindowVisible = true },
            menu = {
                Item("打开主窗口", onClick = { isWindowVisible = true })
                Item(
                    text = if (activeCount == 0) "当前没有活动任务" else "$activeCount 个活动任务正在后台运行",
                    enabled = false,
                    onClick = {},
                )
                Separator()
                Item("退出应用", onClick = ::requestExit)
            },
        )
    }

    Window(
        visible = isWindowVisible,
        onCloseRequest = {
            if (activeCount == 0) {
                exitCleanly(cancelActiveJobs = false)
            } else {
                showCloseDialog = true
            }
        },
        title = "NUIST 选课",
        icon = appIcon,
    ) {
        App(runtime.viewModel)

        if (showCloseDialog) {
            AlertDialog(
                onDismissRequest = { showCloseDialog = false },
                title = { Text("活动任务仍在运行") },
                text = {
                    Text(
                        if (traySupported) {
                            "当前有 $activeCount 个活动任务。隐藏到托盘后会继续运行。" +
                                "退出将取消尚可取消的任务；已经发出的提交会保留，供下次登录确认。"
                        } else {
                            "当前有 $activeCount 个活动任务，且系统托盘不可用。" +
                                "退出将取消尚可取消的任务；已经发出的提交会保留，供下次登录确认。"
                        },
                    )
                },
                confirmButton = {
                    if (traySupported) {
                        TextButton(
                            onClick = {
                                showCloseDialog = false
                                isWindowVisible = false
                                trayState.sendNotification(
                                    Notification(
                                        title = "NUIST 选课仍在运行",
                                        message = "$activeCount 个活动任务已转入后台",
                                    ),
                                )
                            },
                        ) {
                            Text("隐藏到托盘")
                        }
                    }
                },
                dismissButton = {
                    Row {
                        TextButton(onClick = { showCloseDialog = false }) {
                            Text("返回")
                        }
                        TextButton(onClick = { exitCleanly(cancelActiveJobs = true) }) {
                            Text("取消任务并退出")
                        }
                    }
                },
            )
        }
    }
}

private fun JobStatus.notificationType(): Notification.Type = when (this) {
    JobStatus.SELECTED -> Notification.Type.Info
    JobStatus.AUTH_EXPIRED, JobStatus.FAILED -> Notification.Type.Error
    else -> Notification.Type.Warning
}
