package cn.edu.nuist.xsxk.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier

@Composable
expect fun CaptchaImage(
    data: String,
    modifier: Modifier = Modifier,
)
