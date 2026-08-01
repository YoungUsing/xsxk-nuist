package cn.edu.nuist.xsxk

import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import cn.edu.nuist.xsxk.ui.App

fun main() = application {
    Window(
        onCloseRequest = ::exitApplication,
        title = "NUIST 选课",
    ) {
        App()
    }
}
