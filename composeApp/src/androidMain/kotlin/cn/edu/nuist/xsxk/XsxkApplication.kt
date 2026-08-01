package cn.edu.nuist.xsxk

import android.app.Application
import cn.edu.nuist.xsxk.data.local.initializeQueueStore
import cn.edu.nuist.xsxk.service.AndroidQueueBackgroundController

class XsxkApplication : Application() {
    lateinit var runtime: AppRuntime
        private set

    private lateinit var queueBackgroundController: AndroidQueueBackgroundController

    override fun onCreate() {
        super.onCreate()
        initializeQueueStore(this)
        runtime = AppRuntime()
        queueBackgroundController = AndroidQueueBackgroundController(this, runtime.viewModel.state)
    }

    override fun onTerminate() {
        queueBackgroundController.close()
        runtime.close()
        super.onTerminate()
    }
}
