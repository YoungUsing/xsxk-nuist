package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.data.local.QueueStore
import cn.edu.nuist.xsxk.data.local.createDefaultQueueStore
import cn.edu.nuist.xsxk.data.repository.XsxkRepository
import cn.edu.nuist.xsxk.data.repository.createDefaultRepository
import cn.edu.nuist.xsxk.ui.AppViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel

class AppRuntime(
    repository: XsxkRepository = createDefaultRepository(),
    queueStore: QueueStore = createDefaultQueueStore(),
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    val viewModel = AppViewModel(
        repository = repository,
        queueStore = queueStore,
        scope = scope,
    )

    fun close() {
        scope.cancel()
    }
}
