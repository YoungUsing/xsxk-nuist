package cn.edu.nuist.xsxk.ui

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.material3.Text
import java.util.Base64

@Composable
actual fun CaptchaImage(data: String, modifier: Modifier) {
    val bitmap = remember(data) {
        runCatching {
            val bytes = Base64.getDecoder().decode(data.substringAfter(','))
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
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
