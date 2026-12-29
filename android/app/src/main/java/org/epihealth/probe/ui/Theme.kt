package org.epihealth.probe.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val BgObsidianTop = Color(0xFF14171D)
val BgObsidianBottom = Color(0xFF0C0E12)
val CardDark = Color(0xFF181C24)
val CardDarkElevated = Color(0xFF202530)
val CardBorderDark = Color(0xFF2B313E)
val TextPrimaryDark = Color(0xFFF8FAFC)
val TextSecondaryDark = Color(0xFF94A3B8)
val TextMutedDark = Color(0xFF64748B)
val AccentSkyTop = Color(0xFF56CCF2)
val AccentSkyBottom = Color(0xFF2F80ED)
val AccentSky = Color(0xFF38BDF8)
val AccentSkySoftBg = Color(0xFF162230)
val AccentSkyBorder = Color(0xFF27425D)
val SafeEmeraldDot = Color(0xFF34D399)
val DangerRedDark = Color(0xFFF87171)
val DangerRedBgDark = Color(0xFF2A1215)
val DangerRedBorderDark = Color(0xFF7F1D1D)

private val DarkAppColorScheme = darkColorScheme(
    primary = AccentSky,
    onPrimary = Color(0xFF04131E),
    primaryContainer = AccentSkySoftBg,
    onPrimaryContainer = TextPrimaryDark,
    secondary = TextSecondaryDark,
    onSecondary = BgObsidianBottom,
    background = BgObsidianBottom,
    onBackground = TextPrimaryDark,
    surface = CardDark,
    onSurface = TextPrimaryDark,
    surfaceVariant = CardDarkElevated,
    onSurfaceVariant = TextSecondaryDark,
    outline = CardBorderDark,
    error = DangerRedDark,
    onError = Color(0xFF2B0606),
    errorContainer = DangerRedBgDark,
    onErrorContainer = DangerRedDark
)

@Composable
fun EpiHealthTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = DarkAppColorScheme,
        content = content
    )
}
