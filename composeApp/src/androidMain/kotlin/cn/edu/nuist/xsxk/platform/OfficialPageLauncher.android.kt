package cn.edu.nuist.xsxk.platform

import android.app.Activity
import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.platform.LocalContext
import cn.edu.nuist.xsxk.official.OfficialPageQueueBridge
import cn.edu.nuist.xsxk.official.OfficialPageActivity
import cn.edu.nuist.xsxk.domain.model.CourseClass

@Composable
actual fun rememberOfficialPageLauncher(
    onQueueCourse: (CourseClass) -> Unit,
): OfficialPageLauncher? {
    val context = LocalContext.current
    val latestOnQueueCourse by rememberUpdatedState(onQueueCourse)
    val resultLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val payload = result.data?.getStringExtra(OfficialPageActivity.queuePayloadExtra) ?: return@rememberLauncherForActivityResult
        if (result.resultCode == Activity.RESULT_OK) {
            OfficialPageQueueBridge.decode(payload)?.let { latestOnQueueCourse(OfficialPageQueueBridge.asCourse(it)) }
        }
    }
    return OfficialPageLauncher {
        resultLauncher.launch(Intent(context, OfficialPageActivity::class.java))
    }
}
