package cn.edu.nuist.xsxk.platform

import androidx.compose.runtime.Composable
import cn.edu.nuist.xsxk.official.OfficialPageQueueRequest

@Composable
actual fun rememberOfficialPageLauncher(
    onQueueRequest: (OfficialPageQueueRequest) -> Unit,
): OfficialPageLauncher? = null
