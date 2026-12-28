package org.epihealth.probe.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val InkPrimary = Color(0xFF111111)
val InkSecondary = Color(0xFF52525B)
val InkMuted = Color(0xFF71717A)
val HairlineBorder = Color(0xFFE4E4E7)
val StrongBorder = Color(0xFF18181B)
val SurfaceWhite = Color(0xFFFFFFFF)
val PageBackground = Color(0xFFFAFAFA)
val SubtleFill = Color(0xFFF4F4F5)
val NoticeBg = Color(0xFFF4F4F5)
val DangerRed = Color(0xFFB91C1C)
val DangerRedBg = Color(0xFFFEF2F2)

private val MinimalColorScheme = lightColorScheme(
    primary = StrongBorder,
    onPrimary = Color.White,
    primaryContainer = SubtleFill,
    onPrimaryContainer = InkPrimary,
    secondary = InkSecondary,
    onSecondary = Color.White,
    background = PageBackground,
    onBackground = InkPrimary,
    surface = SurfaceWhite,
    onSurface = InkPrimary,
    surfaceVariant = SubtleFill,
    onSurfaceVariant = InkSecondary,
    outline = HairlineBorder,
    error = DangerRed,
    onError = Color.White,
    errorContainer = DangerRedBg,
    onErrorContainer = DangerRed
)

@Composable
fun EpiHealthTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = MinimalColorScheme,
        content = content
    )
}
