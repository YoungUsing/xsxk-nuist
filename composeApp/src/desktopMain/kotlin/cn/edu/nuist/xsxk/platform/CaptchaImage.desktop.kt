package cn.edu.nuist.xsxk.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toComposeImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.material3.Text
import java.util.Base64
import org.jetbrains.skia.Image as SkiaImage

@Composable
actual fun CaptchaImage(data: String, modifier: Modifier) {
    val bitmap = remember(data) {
        runCatching {
            val bytes = Base64.getDecoder().decode(data.substringAfter(','))
            SkiaImage.makeFromEncoded(bytes).toComposeImageBitmap()
        }.getOrNull()
    }
    if (bitmap == null) {
        Box(
            modifier = modifier.background(Color(0xFFF2F3F5)),
            contentAlignment = Alignment.Center,
        ) {
            Text("无法显示")
        }
    } else {
        Image(
            bitmap = bitmap,
            contentDescription = "验证码",
            modifier = modifier,
            contentScale = ContentScale.Fit,
        )
    }
}
