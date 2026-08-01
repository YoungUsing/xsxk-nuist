package cn.edu.nuist.xsxk.platform

import androidx.compose.runtime.Composable
import cn.edu.nuist.xsxk.domain.model.CourseClass

@Composable
actual fun rememberOfficialPageLauncher(
    onQueueCourse: (CourseClass) -> Unit,
): OfficialPageLauncher? = null
