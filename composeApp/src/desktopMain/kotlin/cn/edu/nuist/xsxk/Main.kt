package cn.edu.nuist.xsxk

import androidx.compose.runtime.remember
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import cn.edu.nuist.xsxk.ui.App

fun main() = application {
    val runtime = remember { AppRuntime() }
    Window(
        onCloseRequest = {
            runtime.close()
            exitApplication()
        },
        title = "NUIST 选课",
    ) {
        App(runtime.viewModel)
    }
}
