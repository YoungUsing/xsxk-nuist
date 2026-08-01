package cn.edu.nuist.xsxk.platform

import androidx.compose.runtime.Composable

enum class BackgroundCapabilityStatus {
    READY,
    LIMITED,
    BLOCKED,
}

data class BackgroundCapability(
    val status: BackgroundCapabilityStatus,
    val detail: String,
)

data class BackgroundDiagnosticsSnapshot(
    val exactAlarm: BackgroundCapability,
    val batteryOptimization: BackgroundCapability,
    val backgroundExecution: BackgroundCapability,
)

class BackgroundDiagnostics(
    val snapshot: BackgroundDiagnosticsSnapshot,
    val openExactAlarmSettings: () -> Unit,
    val openBatteryOptimizationSettings: () -> Unit,
    val openApplicationSettings: () -> Unit,
)

fun evaluateBackgroundCapabilities(
    exactAlarmPermissionRequired: Boolean,
    exactAlarmAllowed: Boolean,
    ignoringBatteryOptimizations: Boolean,
    backgroundRestricted: Boolean,
): BackgroundDiagnosticsSnapshot = BackgroundDiagnosticsSnapshot(
    exactAlarm = when {
        !exactAlarmPermissionRequired -> BackgroundCapability(
            BackgroundCapabilityStatus.READY,
            "系统版本无需额外授权",
        )
        exactAlarmAllowed -> BackgroundCapability(
            BackgroundCapabilityStatus.READY,
            "精确唤醒可用",
        )
        else -> BackgroundCapability(
            BackgroundCapabilityStatus.LIMITED,
            "未授权，已降级为非精确唤醒",
        )
    },
    batteryOptimization = if (ignoringBatteryOptimizations) {
        BackgroundCapability(BackgroundCapabilityStatus.READY, "不受电池优化限制")
    } else {
        BackgroundCapability(BackgroundCapabilityStatus.LIMITED, "可能延迟后台唤醒")
    },
    backgroundExecution = if (backgroundRestricted) {
        BackgroundCapability(BackgroundCapabilityStatus.BLOCKED, "系统已限制后台运行")
    } else {
        BackgroundCapability(BackgroundCapabilityStatus.READY, "未检测到系统后台限制")
    },
)

@Composable
expect fun rememberBackgroundDiagnostics(): BackgroundDiagnostics?
