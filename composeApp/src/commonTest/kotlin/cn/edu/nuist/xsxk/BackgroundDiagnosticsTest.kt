package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.platform.BackgroundCapabilityStatus
import cn.edu.nuist.xsxk.platform.evaluateBackgroundCapabilities
import kotlin.test.Test
import kotlin.test.assertEquals

class BackgroundDiagnosticsTest {
    @Test
    fun reportsReadyCapabilitiesWhenSystemAllowsBackgroundWork() {
        val result = evaluateBackgroundCapabilities(
            exactAlarmPermissionRequired = true,
            exactAlarmAllowed = true,
            ignoringBatteryOptimizations = true,
            backgroundRestricted = false,
        )

        assertEquals(BackgroundCapabilityStatus.READY, result.exactAlarm.status)
        assertEquals(BackgroundCapabilityStatus.READY, result.batteryOptimization.status)
        assertEquals(BackgroundCapabilityStatus.READY, result.backgroundExecution.status)
    }

    @Test
    fun distinguishesFallbacksFromBackgroundBlocking() {
        val result = evaluateBackgroundCapabilities(
            exactAlarmPermissionRequired = true,
            exactAlarmAllowed = false,
            ignoringBatteryOptimizations = false,
            backgroundRestricted = true,
        )

        assertEquals(BackgroundCapabilityStatus.LIMITED, result.exactAlarm.status)
        assertEquals(BackgroundCapabilityStatus.LIMITED, result.batteryOptimization.status)
        assertEquals(BackgroundCapabilityStatus.BLOCKED, result.backgroundExecution.status)
    }

    @Test
    fun oldAndroidVersionsDoNotRequireExactAlarmAuthorization() {
        val result = evaluateBackgroundCapabilities(
            exactAlarmPermissionRequired = false,
            exactAlarmAllowed = false,
            ignoringBatteryOptimizations = false,
            backgroundRestricted = false,
        )

        assertEquals(BackgroundCapabilityStatus.READY, result.exactAlarm.status)
    }
}
