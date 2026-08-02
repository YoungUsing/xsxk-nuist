package cn.edu.nuist.xsxk.platform

import androidx.compose.runtime.Composable
import cn.edu.nuist.xsxk.official.OfficialPageQueueRequest

class OfficialPageLauncher internal constructor(
    val open: () -> Unit,
)

@Composable
expect fun rememberOfficialPageLauncher(
    onQueueRequest: (OfficialPageQueueRequest) -> Unit,
): OfficialPageLauncher?
