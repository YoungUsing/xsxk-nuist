package cn.edu.nuist.xsxk

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import cn.edu.nuist.xsxk.data.local.initializeQueueStore
import cn.edu.nuist.xsxk.ui.App

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        initializeQueueStore(applicationContext)
        setContent { App() }
    }
}
