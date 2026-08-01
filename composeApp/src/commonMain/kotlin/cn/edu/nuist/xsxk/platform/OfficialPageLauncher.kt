package cn.edu.nuist.xsxk.platform

import androidx.compose.runtime.Composable
import cn.edu.nuist.xsxk.domain.model.CourseClass

class OfficialPageLauncher internal constructor(
    val open: () -> Unit,
)

@Composable
expect fun rememberOfficialPageLauncher(
    onQueueCourse: (CourseClass) -> Unit,
): OfficialPageLauncher?
