package cn.edu.nuist.xsxk.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.graphics.Color
import cn.edu.nuist.xsxk.data.local.createDefaultQueueStore
import cn.edu.nuist.xsxk.data.repository.createDefaultRepository

private val LightColors = lightColorScheme(
    primary = Color(0xFF176B4B),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFC2EDD7),
    onPrimaryContainer = Color(0xFF002114),
    secondary = Color(0xFF3A608C),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFD3E4FF),
    onSecondaryContainer = Color(0xFF001C39),
    tertiary = Color(0xFF805610),
    onTertiary = Color.White,
    tertiaryContainer = Color(0xFFFFDDA9),
    onTertiaryContainer = Color(0xFF291800),
    surface = Color(0xFFFBFCFA),
    surfaceVariant = Color(0xFFE0E4E0),
    background = Color(0xFFF7F9F7),
    error = Color(0xFFB3261E),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFA6D5BD),
    onPrimary = Color(0xFF003824),
    primaryContainer = Color(0xFF005236),
    onPrimaryContainer = Color(0xFFC2EDD7),
    secondary = Color(0xFFA6C8F5),
    onSecondary = Color(0xFF06315B),
    tertiary = Color(0xFFF2C06D),
    onTertiary = Color(0xFF452B00),
    surface = Color(0xFF121412),
    background = Color(0xFF0F1110),
)

@Composable
fun App() {
    val scope = rememberCoroutineScope()
    val repository = remember { createDefaultRepository() }
    val queueStore = remember { createDefaultQueueStore() }
    val viewModel = remember(repository, queueStore, scope) { AppViewModel(repository, queueStore, scope) }
    val state by viewModel.state.collectAsState()

    MaterialTheme(
        colorScheme = if (isSystemInDarkTheme()) DarkColors else LightColors,
    ) {
        Surface(modifier = Modifier.fillMaxSize()) {
            if (state.session == null) {
                LoginScreen(state = state, viewModel = viewModel)
            } else {
                WorkspaceScreen(state = state, viewModel = viewModel)
            }
        }
    }
}
