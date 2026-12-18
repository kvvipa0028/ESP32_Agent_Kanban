package com.deskagent.provision.ui

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

private val Ink = Color(0xFF17211A)
private val Lime = Color(0xFFC6F24E)
private val Olive = Color(0xFF3E5C12)

private val DarkColors = darkColorScheme(
    primary = Lime,
    onPrimary = Color(0xFF172000),
    primaryContainer = Color(0xFF2A3A12),
    onPrimaryContainer = Color(0xFFDDF7A4),
    secondary = Color(0xFFB7C4B4),
    onSecondary = Ink,
    background = Color(0xFF0E1210),
    onBackground = Color(0xFFF3F6F1),
    surface = Color(0xFF0E1210),
    surfaceContainer = Color(0xFF171D19),
    surfaceContainerHigh = Color(0xFF232B24),
    onSurface = Color(0xFFF3F6F1),
    onSurfaceVariant = Color(0xFFB7C4B4),
    outline = Color(0xFF3A463C),
    error = Color(0xFFFFB4A8),
    errorContainer = Color(0xFF5C1A12),
    onErrorContainer = Color(0xFFFFDAD4),
)

private val LightColors = lightColorScheme(
    primary = Olive,
    onPrimary = Color(0xFFF4FBE3),
    primaryContainer = Color(0xFFE4F5B8),
    onPrimaryContainer = Color(0xFF243300),
    secondary = Color(0xFF536056),
    onSecondary = Color.White,
    background = Color(0xFFF3F5EE),
    onBackground = Ink,
    surface = Color(0xFFF3F5EE),
    surfaceContainer = Color.White,
    surfaceContainerHigh = Color(0xFFE7EEE4),
    onSurface = Ink,
    onSurfaceVariant = Color(0xFF536056),
    outline = Color(0xFFD5DDD2),
    error = Color(0xFF9F1C14),
    errorContainer = Color(0xFFFFDAD4),
    onErrorContainer = Color(0xFF410000),
)

private val Type = Typography(
    headlineMedium = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 28.sp,
        lineHeight = 34.sp,
    ),
    titleMedium = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 18.sp,
        lineHeight = 24.sp,
    ),
)

@Composable
fun ProvisionTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as Activity).window
            val controller = WindowCompat.getInsetsController(window, view)
            controller.isAppearanceLightStatusBars = !dark
            controller.isAppearanceLightNavigationBars = !dark
        }
    }
    MaterialTheme(
        colorScheme = if (dark) DarkColors else LightColors,
        typography = Type,
        content = content,
    )
}
