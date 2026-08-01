package cn.edu.nuist.xsxk.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.FormatListBulleted
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.AddCircleOutline
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.BatteryAlert
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.Cancel
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.CheckCircleOutline
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.School
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Storage
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import cn.edu.nuist.xsxk.domain.model.BatchInfo
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.CourseClass
import cn.edu.nuist.xsxk.domain.model.JobStatus
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.TeachingClassType
import cn.edu.nuist.xsxk.platform.BackgroundCapability
import cn.edu.nuist.xsxk.platform.BackgroundCapabilityStatus
import cn.edu.nuist.xsxk.platform.rememberOfficialPageLauncher
import cn.edu.nuist.xsxk.platform.rememberBackgroundDiagnostics

private data class NavigationDestination(
    val section: AppSection,
    val label: String,
    val icon: ImageVector,
)

private val destinations = listOf(
    NavigationDestination(AppSection.COURSES, "课程", Icons.Default.School),
    NavigationDestination(AppSection.QUEUE, "队列", Icons.Default.Schedule),
    NavigationDestination(AppSection.SELECTED, "已选", Icons.Default.CheckCircleOutline),
    NavigationDestination(AppSection.SETTINGS, "设置", Icons.Default.Settings),
)

@Composable
fun WorkspaceScreen(
    state: AppUiState,
    viewModel: AppViewModel,
) {
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 840.dp
        if (wide) {
            Row(modifier = Modifier.fillMaxSize()) {
                DesktopNavigation(state.section, viewModel::setSection)
                VerticalDivider()
                WorkspaceBody(state, viewModel, Modifier.weight(1f))
            }
        } else {
            Column(modifier = Modifier.fillMaxSize()) {
                WorkspaceBody(state, viewModel, Modifier.weight(1f))
                MobileNavigation(state.section, viewModel::setSection)
            }
        }
    }
}

@Composable
private fun WorkspaceBody(
    state: AppUiState,
    viewModel: AppViewModel,
    modifier: Modifier,
) {
    Column(modifier = modifier.fillMaxSize()) {
        WorkspaceHeader(state, viewModel)
        if (state.error != null) {
            Box(modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp)) {
                ErrorBanner(state.error, viewModel::clearError)
            }
        }
        Box(
            modifier = Modifier
                .fillMaxSize()
                .weight(1f),
        ) {
            when (state.section) {
                AppSection.COURSES -> CoursesScreen(state, viewModel)
                AppSection.QUEUE -> QueueScreen(state, viewModel)
                AppSection.SELECTED -> SelectedScreen(state, viewModel)
                AppSection.SETTINGS -> SettingsScreen(state, viewModel)
            }
        }
    }
}

@Composable
private fun WorkspaceHeader(state: AppUiState, viewModel: AppViewModel) {
    val student = state.session?.primary?.student
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(64.dp)
            .padding(horizontal = 20.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                destinations.first { it.section == state.section }.label,
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                listOfNotNull(student?.name, student?.studentId).filter(String::isNotBlank).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        IconButton(onClick = viewModel::logout) {
            Icon(Icons.AutoMirrored.Filled.Logout, contentDescription = "退出登录")
        }
    }
    HorizontalDivider()
}

@Composable
private fun DesktopNavigation(selected: AppSection, onSelect: (AppSection) -> Unit) {
    NavigationRail(
        modifier = Modifier.fillMaxHeight(),
        header = {
            Icon(
                Icons.Default.School,
                contentDescription = null,
                modifier = Modifier
                    .padding(vertical = 18.dp)
                    .size(30.dp),
                tint = MaterialTheme.colorScheme.primary,
            )
        },
    ) {
        destinations.forEach { item ->
            NavigationRailItem(
                selected = selected == item.section,
                onClick = { onSelect(item.section) },
                icon = { Icon(item.icon, contentDescription = null) },
                label = { Text(item.label) },
            )
        }
    }
}

@Composable
private fun MobileNavigation(selected: AppSection, onSelect: (AppSection) -> Unit) {
    NavigationBar {
        destinations.forEach { item ->
            NavigationBarItem(
                selected = selected == item.section,
                onClick = { onSelect(item.section) },
                icon = { Icon(item.icon, contentDescription = null) },
                label = { Text(item.label) },
            )
        }
    }
}

@Composable
private fun CoursesScreen(state: AppUiState, viewModel: AppViewModel) {
    val query = state.courseSearch.trim()
    val courses = remember(state.courses, query) {
        if (query.isBlank()) {
            state.courses
        } else {
            state.courses.filter { course ->
                listOf(course.courseName, course.courseCode, course.teacher, course.clazzId)
                    .any { it.contains(query, ignoreCase = true) }
            }
        }
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 14.dp),
    ) {
        CourseFilters(state, viewModel)
        Spacer(Modifier.height(12.dp))
        when {
            state.coursesLoading -> LoadingState()
            courses.isEmpty() -> EmptyState(Icons.Default.School, "暂无课程")
            else -> LazyColumn(modifier = Modifier.fillMaxSize()) {
                items(courses, key = CourseClass::clazzId) { course ->
                    CourseRow(course = course, onAdd = { viewModel.addToQueue(course) })
                    HorizontalDivider()
                }
            }
        }
    }
}

@Composable
private fun CourseFilters(state: AppUiState, viewModel: AppViewModel) {
    BoxWithConstraints(modifier = Modifier.fillMaxWidth()) {
        val compact = maxWidth < 680.dp
        if (compact) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                BatchSelector(state.batches, state.selectedBatch, viewModel::selectBatch)
                TypeSelector(state.teachingTypes, state.selectedType, viewModel::selectTeachingType)
                SearchField(state.courseSearch, viewModel::setCourseSearch)
            }
        } else {
            Row(
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.weight(1.2f)) {
                    BatchSelector(state.batches, state.selectedBatch, viewModel::selectBatch)
                }
                Box(Modifier.weight(1f)) {
                    TypeSelector(state.teachingTypes, state.selectedType, viewModel::selectTeachingType)
                }
                Box(Modifier.weight(1.5f)) {
                    SearchField(state.courseSearch, viewModel::setCourseSearch)
                }
                IconButton(onClick = viewModel::refreshCourses) {
                    Icon(Icons.Default.Refresh, contentDescription = "刷新课程")
                }
            }
        }
    }
}

@Composable
private fun BatchSelector(
    batches: List<BatchInfo>,
    selected: BatchInfo?,
    onSelect: (BatchInfo) -> Unit,
) = DropdownSelector(
    items = batches,
    selected = selected,
    label = selected?.name?.ifBlank { selected.code } ?: "选择批次",
    itemLabel = { it.name.ifBlank { it.code } },
    onSelect = onSelect,
)

@Composable
private fun TypeSelector(
    types: List<TeachingClassType>,
    selected: TeachingClassType?,
    onSelect: (TeachingClassType) -> Unit,
) = DropdownSelector(
    items = types,
    selected = selected,
    label = selected?.displayName ?: "课程类别",
    itemLabel = TeachingClassType::displayName,
    onSelect = onSelect,
)

@Composable
private fun <T> DropdownSelector(
    items: List<T>,
    selected: T?,
    label: String,
    itemLabel: (T) -> String,
    onSelect: (T) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    Box(modifier = Modifier.fillMaxWidth()) {
        OutlinedButton(
            onClick = { expanded = true },
            enabled = items.isNotEmpty(),
            modifier = Modifier
                .fillMaxWidth()
                .height(56.dp),
        ) {
            Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Icon(Icons.Default.ArrowDropDown, contentDescription = null)
        }
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false },
            modifier = Modifier.widthIn(min = 220.dp, max = 420.dp),
        ) {
            items.forEach { item ->
                DropdownMenuItem(
                    text = { Text(itemLabel(item)) },
                    onClick = {
                        expanded = false
                        if (item != selected) onSelect(item)
                    },
                )
            }
        }
    }
}

@Composable
private fun SearchField(value: String, onValueChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
        label = { Text("搜索") },
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun CourseRow(
    course: CourseClass,
    onAdd: () -> Unit,
    showAdd: Boolean = true,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 86.dp)
            .padding(vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                course.courseName.ifBlank { course.courseCode.ifBlank { course.clazzId } },
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Medium,
            )
            val detail = listOf(course.courseCode, course.teacher, course.teachingPlace)
                .filter(String::isNotBlank)
                .joinToString(" · ")
            if (detail.isNotBlank()) {
                Text(
                    detail,
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (course.capacity != null) {
                Text(
                    "${course.selectedCount ?: 0} / ${course.capacity}",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.secondary,
                )
            }
        }
        if (showAdd) {
            IconButton(onClick = onAdd) {
                Icon(Icons.Default.AddCircleOutline, contentDescription = "加入队列")
            }
        }
    }
}

@Composable
private fun QueueScreen(state: AppUiState, viewModel: AppViewModel) {
    if (state.queue.isEmpty()) {
        EmptyState(Icons.AutoMirrored.Filled.FormatListBulleted, "队列为空")
        return
    }
    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 12.dp),
    ) {
        items(state.queue, key = QueueJob::id) { job ->
            QueueRow(job, onCancel = { viewModel.cancelQueueJob(job.id) })
            HorizontalDivider()
        }
    }
}

@Composable
private fun QueueRow(job: QueueJob, onCancel: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 82.dp)
            .padding(vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(job.courseName, style = MaterialTheme.typography.titleMedium)
            Text(
                listOf(job.teacher, channelLabel(job.channel), statusLabel(job.status))
                    .filter(String::isNotBlank)
                    .joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(job.message, style = MaterialTheme.typography.bodySmall)
        }
        if (job.status in setOf(JobStatus.WAITING, JobStatus.PREPARING, JobStatus.RETRY_WAIT)) {
            IconButton(onClick = onCancel) {
                Icon(Icons.Default.Cancel, contentDescription = "取消任务")
            }
        }
    }
}

@Composable
private fun SelectedScreen(state: AppUiState, viewModel: AppViewModel) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 12.dp),
    ) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            IconButton(onClick = viewModel::refreshSelected, enabled = !state.selectedLoading) {
                if (state.selectedLoading) {
                    CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp)
                } else {
                    Icon(Icons.Default.Refresh, contentDescription = "刷新已选课程")
                }
            }
        }
        if (state.selectedCourses.isEmpty() && !state.selectedLoading) {
            EmptyState(Icons.Default.CheckCircleOutline, "暂无已选课程")
        } else {
            LazyColumn(modifier = Modifier.fillMaxSize()) {
                items(state.selectedCourses, key = CourseClass::clazzId) { course ->
                    CourseRow(course = course, onAdd = {}, showAdd = false)
                    HorizontalDivider()
                }
            }
        }
    }
}

@Composable
private fun SettingsScreen(state: AppUiState, viewModel: AppViewModel) {
    val session = state.session ?: return
    val backgroundDiagnostics = rememberBackgroundDiagnostics()
    val officialPageLauncher = rememberOfficialPageLauncher(viewModel::addToQueue)
    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 12.dp),
    ) {
        item {
            Text("连接", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            SettingRow(
                icon = Icons.Default.Wifi,
                title = "当前通道",
                value = session.availableChannels.joinToString(" + ", transform = ::channelLabel),
            )
            SettingRow(
                icon = Icons.Default.Security,
                title = "凭据存储",
                value = "仅当前会话",
            )
            SettingRow(
                icon = Icons.Default.Storage,
                title = "本地数据库",
                value = "SQLDelight · 加密任务恢复",
            )
            SettingRow(
                icon = if (state.unreadableQueueSnapshotCount == 0) {
                    Icons.Default.CheckCircle
                } else {
                    Icons.Default.Warning
                },
                title = "快照诊断",
                value = if (state.unreadableQueueSnapshotCount == 0) {
                    "正常"
                } else {
                    "${state.unreadableQueueSnapshotCount} 个无法读取"
                },
            )
            if (state.unreadableQueueSnapshotCount > 0) {
                OutlinedButton(
                    onClick = viewModel::clearUnreadableQueueSnapshots,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.Default.Cancel, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("清除无法读取快照")
                }
            }
            SettingRow(
                icon = Icons.Default.CloudOff,
                title = "业务服务",
                value = "设备本地",
            )
            if (officialPageLauncher != null) {
                OutlinedButton(
                    onClick = officialPageLauncher.open,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("打开官方选课页面")
                }
            }
        }
        if (backgroundDiagnostics != null) {
            item {
                Spacer(Modifier.height(20.dp))
                Text("后台运行", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                DiagnosticSettingRow(
                    icon = Icons.Default.Alarm,
                    title = "精确闹钟",
                    capability = backgroundDiagnostics.snapshot.exactAlarm,
                    onOpenSettings = backgroundDiagnostics.openExactAlarmSettings,
                )
                DiagnosticSettingRow(
                    icon = Icons.Default.BatteryAlert,
                    title = "电池优化",
                    capability = backgroundDiagnostics.snapshot.batteryOptimization,
                    onOpenSettings = backgroundDiagnostics.openBatteryOptimizationSettings,
                )
                DiagnosticSettingRow(
                    icon = Icons.Default.Block,
                    title = "后台限制",
                    capability = backgroundDiagnostics.snapshot.backgroundExecution,
                    onOpenSettings = backgroundDiagnostics.openApplicationSettings,
                )
            }
        }
        item {
            Spacer(Modifier.height(20.dp))
            Button(onClick = viewModel::logout, modifier = Modifier.fillMaxWidth()) {
                Icon(Icons.AutoMirrored.Filled.Logout, contentDescription = null)
                Spacer(Modifier.width(8.dp))
                Text("退出登录")
            }
        }
    }
}

@Composable
private fun DiagnosticSettingRow(
    icon: ImageVector,
    title: String,
    capability: BackgroundCapability,
    onOpenSettings: () -> Unit,
) {
    val (statusIcon, statusTint) = when (capability.status) {
        BackgroundCapabilityStatus.READY -> Icons.Default.CheckCircle to MaterialTheme.colorScheme.primary
        BackgroundCapabilityStatus.LIMITED -> Icons.Default.Warning to MaterialTheme.colorScheme.tertiary
        BackgroundCapabilityStatus.BLOCKED -> Icons.Default.Block to MaterialTheme.colorScheme.error
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
        Spacer(Modifier.width(14.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(
                capability.detail,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Icon(statusIcon, contentDescription = null, tint = statusTint)
        IconButton(onClick = onOpenSettings) {
            Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = "打开$title 设置")
        }
    }
    HorizontalDivider()
}

@Composable
private fun SettingRow(icon: ImageVector, title: String, value: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
        Spacer(Modifier.width(14.dp))
        Text(title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
        Text(value, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    HorizontalDivider()
}

@Composable
private fun LoadingState() {
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        CircularProgressIndicator()
    }
}

@Composable
private fun EmptyState(icon: ImageVector, label: String) {
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Icon(
                icon,
                contentDescription = null,
                modifier = Modifier.size(38.dp),
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

private fun channelLabel(channel: ChannelKind): String = when (channel) {
    ChannelKind.DIRECT -> "直连"
    ChannelKind.VPN -> "WebVPN"
    ChannelKind.DUAL -> "双通道"
}

private fun statusLabel(status: JobStatus): String = when (status) {
    JobStatus.WAITING -> "等待"
    JobStatus.PREPARING -> "准备中"
    JobStatus.SUBMITTING -> "提交中"
    JobStatus.RETRY_WAIT -> "等待重试"
    JobStatus.SUBMITTED -> "已提交"
    JobStatus.SELECTED -> "已选中"
    JobStatus.UNCONFIRMED -> "待确认"
    JobStatus.NEEDS_CONFIRMATION -> "需要确认"
    JobStatus.AUTH_EXPIRED -> "登录失效"
    JobStatus.FAILED -> "失败"
    JobStatus.CANCELLED -> "已取消"
}
