package cn.edu.nuist.xsxk.platform

import android.app.ActivityManager
import android.app.AlarmManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner

@Composable
actual fun rememberBackgroundDiagnostics(): BackgroundDiagnostics? {
    val context = LocalContext.current
    var snapshot by remember(context) { mutableStateOf(readBackgroundDiagnostics(context)) }
    val lifecycleOwner = context as? LifecycleOwner

    DisposableEffect(context, lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                snapshot = readBackgroundDiagnostics(context)
            }
        }
        lifecycleOwner?.lifecycle?.addObserver(observer)
        onDispose { lifecycleOwner?.lifecycle?.removeObserver(observer) }
    }

    return BackgroundDiagnostics(
        snapshot = snapshot,
        openExactAlarmSettings = remember(context) {
            {
                val action = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM
                } else {
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS
                }
                context.openSettings(action)
            }
        },
        openBatteryOptimizationSettings = remember(context) {
            {
                context.openSettings(
                    action = Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS,
                    includePackageUri = false,
                )
            }
        },
        openApplicationSettings = remember(context) {
            { context.openSettings(Settings.ACTION_APPLICATION_DETAILS_SETTINGS) }
        },
    )
}

private fun readBackgroundDiagnostics(context: Context): BackgroundDiagnosticsSnapshot {
    val exactAlarmRequired = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
    val exactAlarmAllowed = !exactAlarmRequired ||
        context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()
    val ignoringBatteryOptimizations = context.getSystemService(PowerManager::class.java)
        .isIgnoringBatteryOptimizations(context.packageName)
    val backgroundRestricted = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P &&
        context.getSystemService(ActivityManager::class.java).isBackgroundRestricted
    return evaluateBackgroundCapabilities(
        exactAlarmPermissionRequired = exactAlarmRequired,
        exactAlarmAllowed = exactAlarmAllowed,
        ignoringBatteryOptimizations = ignoringBatteryOptimizations,
        backgroundRestricted = backgroundRestricted,
    )
}

private fun Context.openSettings(action: String, includePackageUri: Boolean = true) {
    val packageUri = Uri.parse("package:$packageName")
    val primary = Intent(action)
        .apply { if (includePackageUri) data = packageUri }
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    val fallback = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, packageUri)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    runCatching { startActivity(primary) }
        .onFailure { runCatching { startActivity(fallback) } }
}
