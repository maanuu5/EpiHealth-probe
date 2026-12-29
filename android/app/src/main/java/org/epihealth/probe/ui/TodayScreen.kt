package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Air
import androidx.compose.material.icons.outlined.LocationOn
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.NightsStay
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Thermostat
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material.icons.outlined.WbTwilight
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.epihealth.probe.data.CurrentStatusBanner
import org.epihealth.probe.data.DailyPlanResponse
import org.epihealth.probe.data.FallbackOutcome
import org.epihealth.probe.data.PlanStep
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.cos
import kotlin.math.sin

@Composable
fun TodayScreen(
    plan: DailyPlanResponse?,
    isLoading: Boolean,
    errorMessage: String?,
    offlineSavedLabel: String?,
    activeScenario: String,
    appliedFallbacks: Map<String, FallbackOutcome>,
    onSelectScenario: (String) -> Unit,
    onRefresh: () -> Unit,
    onCantDoStep: (PlanStep) -> Unit,
    onRestoreStep: (String) -> Unit
) {
    var menuOpen by remember { mutableStateOf(false) }
    var detailsExpanded by remember { mutableStateOf(false) }
    var showAllBlocks by remember { mutableStateOf(false) }

    val currentBlockKey = remember {
        val hr = LocalTime.now().hour
        when {
            hr in 5..10 -> "morning"
            hr in 11..16 -> "midday"
            hr in 17..20 -> "evening"
            else -> "night"
        }
    }
    var selectedBlock by remember(currentBlockKey) { mutableStateOf(currentBlockKey) }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(BgObsidianTop, BgObsidianBottom)))
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // Top bar matching reference: circular button left | pin + city + status pill center | 3 dots right
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Surface(
                    shape = CircleShape,
                    color = CardDark,
                    border = BorderStroke(1.dp, CardBorderDark),
                    modifier = Modifier.size(40.dp)
                ) {
                    IconButton(onClick = onRefresh) {
                        Icon(
                            Icons.Outlined.Refresh,
                            contentDescription = "Refresh",
                            tint = TextPrimaryDark,
                            modifier = Modifier.size(19.dp)
                        )
                    }
                }

                Column(
                    modifier = Modifier
                        .weight(1f)
                        .padding(horizontal = 8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.Center
                    ) {
                        Icon(
                            Icons.Outlined.LocationOn,
                            contentDescription = null,
                            tint = TextPrimaryDark,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(3.dp))
                        Text(
                            text = plan?.status?.cityName?.ifBlank { "Today" } ?: "Ahmedabad",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                            color = TextPrimaryDark,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }

                    Spacer(modifier = Modifier.height(4.dp))
                    val (pillDot, pillText) = when {
                        isLoading -> AccentSky to "Updating"
                        offlineSavedLabel != null -> AccentSky to "Saved $offlineSavedLabel"
                        plan?.status?.isDemoScenario == true -> AccentSky to "Demo Mode"
                        plan != null -> SafeEmeraldDot to "Live"
                        else -> DangerRedDark to "Offline"
                    }
                    Surface(
                        shape = RoundedCornerShape(50),
                        color = CardDark,
                        border = BorderStroke(1.dp, CardBorderDark)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(pillDot)
                            )
                            Text(
                                text = pillText,
                                style = MaterialTheme.typography.labelSmall,
                                color = TextSecondaryDark
                            )
                        }
                    }
                }

                Box {
                    Surface(
                        shape = CircleShape,
                        color = CardDark,
                        border = BorderStroke(1.dp, CardBorderDark),
                        modifier = Modifier.size(40.dp)
                    ) {
                        IconButton(onClick = { menuOpen = true }) {
                            Icon(
                                Icons.Outlined.MoreVert,
                                contentDescription = "Scenarios",
                                tint = TextPrimaryDark,
                                modifier = Modifier.size(19.dp)
                            )
                        }
                    }
                    DropdownMenu(
                        expanded = menuOpen,
                        onDismissRequest = { menuOpen = false }
                    ) {
                        listOf(
                            "live" to "Live data",
                            "heat_smog_clash" to "Demo: Heat + Smog clash",
                            "extreme_heat_power_cut" to "Demo: Extreme heat + power cut",
                            "missing_air_partial" to "Demo: Missing air data"
                        ).forEach { (key, label) ->
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        text = if (activeScenario == key) "✓ $label" else label,
                                        fontWeight = if (activeScenario == key) FontWeight.SemiBold else FontWeight.Normal
                                    )
                                },
                                onClick = {
                                    menuOpen = false
                                    onSelectScenario(key)
                                }
                            )
                        }
                    }
                }
            }

            if (isLoading) {
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(4.dp)),
                    color = AccentSky,
                    trackColor = CardDarkElevated
                )
            }

            if (plan?.status?.isDemoScenario == true) {
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = AccentSkySoftBg,
                    border = BorderStroke(1.dp, AccentSkyBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 14.dp, end = 6.dp, top = 4.dp, bottom = 4.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = plan.status.scenarioName ?: "Demo Scenario",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.Medium,
                            color = AccentSky,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier
                                .weight(1f)
                                .padding(end = 8.dp)
                        )
                        TextButton(onClick = { onSelectScenario("live") }) {
                            Text(
                                text = "Back to Live",
                                color = TextPrimaryDark,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                    }
                }
            }

            if (errorMessage != null && plan == null) {
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = DangerRedBgDark,
                    border = BorderStroke(1.dp, DangerRedBorderDark),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = "Cannot reach server ($errorMessage). Open My Home to check your server URL.",
                        style = MaterialTheme.typography.bodySmall,
                        color = DangerRedDark,
                        modifier = Modifier.padding(14.dp)
                    )
                }
            }

            if (plan != null) {
                val activeAlerts = plan.officialAlerts
                if (activeAlerts != null && activeAlerts.status == "ACTIVE_ALERTS" && activeAlerts.alerts.isNotEmpty()) {
                    Surface(
                        shape = RoundedCornerShape(14.dp),
                        color = DangerRedBgDark,
                        border = BorderStroke(1.dp, DangerRedBorderDark),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(
                            text = "Alert: ${activeAlerts.alerts.joinToString("; ") { it.headline }}",
                            style = MaterialTheme.typography.bodySmall,
                            color = DangerRedDark,
                            modifier = Modifier.padding(12.dp)
                        )
                    }
                }

                // Hero graphic + Big Temp + Headline condition (centered like reference)
                HeroWeatherSection(status = plan.status, currentBlockKey = currentBlockKey)

                // 3-Column Dark Rounded Metric Strip (like Wind | Humidity | Rain in reference)
                MetricsThreeColumnBar(
                    status = plan.status,
                    bestWindow = plan.bestOutdoorWindow,
                    officialAlerts = plan.officialAlerts,
                    expanded = detailsExpanded,
                    onToggleExpanded = { detailsExpanded = !detailsExpanded }
                )

                // "Today" horizontal 4-pill selector row (with glowing blue active tile)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "Today",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimaryDark
                    )
                    Text(
                        text = if (showAllBlocks) "Focused view ▴" else "All 4 blocks >",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondaryDark,
                        modifier = Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { showAllBlocks = !showAllBlocks }
                            .padding(horizontal = 6.dp, vertical = 4.dp)
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    plan.steps.forEach { step ->
                        BlockPillTile(
                            step = step,
                            isCurrent = step.block == currentBlockKey,
                            isSelected = step.block == selectedBlock,
                            hasBackup = appliedFallbacks.containsKey(step.stepId),
                            modifier = Modifier.weight(1f),
                            onClick = {
                                selectedBlock = step.block
                                showAllBlocks = false
                            }
                        )
                    }
                }

                // Selected step action card (or all 4 when expanded)
                val visibleSteps = if (showAllBlocks) {
                    plan.steps
                } else {
                    plan.steps.filter { it.block == selectedBlock }.ifEmpty { plan.steps.take(1) }
                }

                visibleSteps.forEach { step ->
                    ActionDetailCard(
                        step = step,
                        isNow = step.block == currentBlockKey,
                        appliedFallback = appliedFallbacks[step.stepId],
                        onCantDo = { onCantDoStep(step) },
                        onRestore = { onRestoreStep(step.stepId) }
                    )
                }

                // Food & Hydration card
                if (plan.dietaryHydrationGuidance.isNotEmpty()) {
                    Surface(
                        shape = RoundedCornerShape(18.dp),
                        color = CardDark,
                        border = BorderStroke(1.dp, CardBorderDark),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(
                            modifier = Modifier.padding(14.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(
                                text = "Food & Hydration",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.SemiBold,
                                color = TextPrimaryDark
                            )
                            plan.dietaryHydrationGuidance.forEach { tip ->
                                Text(
                                    text = tip,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = TextSecondaryDark
                                )
                            }
                        }
                    }
                }

                Text(
                    text = "${plan.disclaimer} Hourly plan values use forecast estimates.",
                    style = MaterialTheme.typography.labelSmall,
                    color = TextMutedDark,
                    textAlign = TextAlign.Center,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 2.dp, bottom = 10.dp)
                )
            }
        }
    }
}

@Composable
private fun HeroWeatherSection(status: CurrentStatusBanner, currentBlockKey: String) {
    val isNight = currentBlockKey == "night"
    val tempVal = status.tempC?.toInt()
    val conditionLine = buildString {
        if (status.overallAqi != null) {
            append("CPCB AQI ${status.overallAqi}")
        } else {
            append("Overall AQI N/A")
        }
        status.heatAlertLabel?.substringAfter(": ")?.substringBefore(" (")?.let {
            append(" · $it")
        }
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        HeroAtmosphereGraphic(
            isNight = isNight,
            highHeat = (status.dailyMaxTemperatureC ?: 0.0) >= 41.0,
            hazyAir = (status.overallAqi ?: (status.dominantSubIndex ?: 0)) > 150
        )
        Text(
            text = tempVal?.let { "${it}°" } ?: "--°",
            fontSize = 64.sp,
            fontWeight = FontWeight.SemiBold,
            color = TextPrimaryDark,
            lineHeight = 68.sp
        )
        Text(
            text = conditionLine,
            style = MaterialTheme.typography.bodyMedium,
            color = TextSecondaryDark,
            textAlign = TextAlign.Center
        )
        if (!status.coverageNote.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            Surface(
                shape = RoundedCornerShape(14.dp),
                color = AccentSkySoftBg,
                border = BorderStroke(1.dp, AccentSkyBorder),
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = status.coverageNote,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondaryDark,
                    textAlign = TextAlign.Start,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp)
                )
            }
        }
    }
}

@Composable
private fun HeroAtmosphereGraphic(isNight: Boolean, highHeat: Boolean, hazyAir: Boolean) {
    Canvas(modifier = Modifier.size(116.dp)) {
        val cx = size.width / 2f
        val cy = size.height / 2f

        // Soft ambient glow behind main icon
        val glowColor = when {
            highHeat -> Color(0x55F59E0B)
            hazyAir -> Color(0x4494A3B8)
            isNight -> Color(0x4438BDF8)
            else -> Color(0x44FACC15)
        }
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(glowColor, Color.Transparent),
                center = Offset(cx, cy),
                radius = size.minDimension * 0.48f
            ),
            radius = size.minDimension * 0.48f,
            center = Offset(cx, cy)
        )

        if (!isNight) {
            val sunCenter = Offset(cx - size.width * 0.14f, cy - size.height * 0.12f)
            val sunRadius = size.minDimension * 0.16f
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color(0xFFFFF59D),
                        if (highHeat) Color(0xFFF97316) else Color(0xFFFACC15)
                    ),
                    center = sunCenter - Offset(sunRadius * 0.2f, sunRadius * 0.2f),
                    radius = sunRadius * 1.4f
                ),
                radius = sunRadius,
                center = sunCenter
            )
            // Subtle crisp rays when warm
            for (i in 0 until 8) {
                val ang = Math.toRadians(i * 45.0)
                val r1 = sunRadius * 1.25f
                val r2 = sunRadius * 1.48f
                drawLine(
                    color = Color(0x99FDE047),
                    start = Offset(
                        sunCenter.x + (r1 * cos(ang)).toFloat(),
                        sunCenter.y + (r1 * sin(ang)).toFloat()
                    ),
                    end = Offset(
                        sunCenter.x + (r2 * cos(ang)).toFloat(),
                        sunCenter.y + (r2 * sin(ang)).toFloat()
                    ),
                    strokeWidth = 4f,
                    cap = StrokeCap.Round
                )
            }
        } else {
            // Soft crescent moon highlight
            val moonCenter = Offset(cx - size.width * 0.14f, cy - size.height * 0.12f)
            drawCircle(
                color = Color(0xFFBAE6FD),
                radius = size.minDimension * 0.15f,
                center = moonCenter
            )
            drawCircle(
                color = BgObsidianTop,
                radius = size.minDimension * 0.12f,
                center = moonCenter + Offset(size.minDimension * 0.06f, -size.minDimension * 0.04f)
            )
        }

        // Layered 3D-style soft cloud
        val cloudBrush = Brush.verticalGradient(
            colors = listOf(Color(0xFFFFFFFF), Color(0xFFD5DCE6))
        )
        drawCircle(brush = cloudBrush, radius = size.minDimension * 0.20f, center = Offset(cx + 4f, cy + 2f))
        drawCircle(brush = cloudBrush, radius = size.minDimension * 0.15f, center = Offset(cx - 24f, cy + 12f))
        drawCircle(brush = cloudBrush, radius = size.minDimension * 0.15f, center = Offset(cx + 28f, cy + 12f))
        drawRoundRect(
            brush = cloudBrush,
            topLeft = Offset(cx - 34f, cy + 4f),
            size = androidx.compose.ui.geometry.Size(70f, 34f),
            cornerRadius = androidx.compose.ui.geometry.CornerRadius(18f, 18f)
        )
    }
}

@Composable
private fun MetricsThreeColumnBar(
    status: CurrentStatusBanner,
    bestWindow: String?,
    officialAlerts: org.epihealth.probe.data.OfficialAlertStatus?,
    expanded: Boolean,
    onToggleExpanded: () -> Unit
) {
    Surface(
        shape = RoundedCornerShape(20.dp),
        color = CardDark,
        border = BorderStroke(1.dp, CardBorderDark),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically
            ) {
                MetricCol(
                    icon = Icons.Outlined.Air,
                    value = if (status.overallAqi != null) "${status.overallAqi}" else "N/A",
                    label = if (status.overallAqi == null) "Incomplete AQI" else "CPCB AQI",
                    modifier = Modifier.weight(1f)
                )
                VerticalDivider(
                    modifier = Modifier.height(42.dp),
                    color = CardBorderDark
                )
                MetricCol(
                    icon = Icons.Outlined.Thermostat,
                    value = status.dailyMaxTemperatureC?.let { "${it.toInt()}°C" } ?: "--",
                    label = "Daily Max",
                    modifier = Modifier.weight(1f)
                )
                VerticalDivider(
                    modifier = Modifier.height(42.dp),
                    color = CardBorderDark
                )
                MetricCol(
                    icon = Icons.Outlined.Schedule,
                    value = bestWindow ?: "Anytime",
                    label = "Best Outside",
                    modifier = Modifier.weight(1f)
                )
            }

            if (status.overallAqi == null && status.subIndices.isNotEmpty()) {
                Spacer(modifier = Modifier.height(10.dp))
                val subs = status.subIndices.entries.joinToString(" · ") { (k, v) ->
                    "${k.uppercase(Locale.US)} $v"
                }
                Text(
                    text = "Available sub-indices: $subs",
                    style = MaterialTheme.typography.bodySmall,
                    fontWeight = FontWeight.Medium,
                    color = AccentSky,
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth()
                )
                if (!status.aqiStatusNote.isNullOrBlank()) {
                    Text(
                        text = status.aqiStatusNote,
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondaryDark,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
                    )
                }
            }

            Spacer(modifier = Modifier.height(10.dp))
            HorizontalDivider(color = CardBorderDark)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpanded)
                    .padding(top = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                val localTime = remember(status.observedAtIso) {
                    formatLocalObservationTime(status.observedAtIso)
                }
                val rawUtc = remember(status.observedAtIso) {
                    formatRawUtcTime(status.observedAtIso)
                }
                Text(
                    text = "${status.airAssessmentLabel} · $localTime",
                    style = MaterialTheme.typography.labelSmall,
                    color = TextSecondaryDark,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier
                        .weight(1f)
                        .padding(end = 10.dp)
                )
                Text(
                    text = if (expanded) "Hide ▲" else "Details ▾",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = AccentSky,
                    maxLines = 1,
                    softWrap = false
                )
            }

            if (expanded) {
                Column(
                    modifier = Modifier.padding(top = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    val rawUtc = remember(status.observedAtIso) {
                        formatRawUtcTime(status.observedAtIso)
                    }
                    Text(
                        text = "Observed (UTC): $rawUtc",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondaryDark
                    )
                    Text(
                        text = "Source: ${status.airSource}",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextSecondaryDark
                    )
                    if (status.pollutantSources.isNotEmpty()) {
                        val breakdown = status.pollutantSources.entries.joinToString(", ") { (k, v) ->
                            val win = when (status.averagingPeriods[k]) {
                                "24h_mean" -> "24h"
                                "8h_rolling_max" -> "8h"
                                "1h_max" -> "1h"
                                "latest_instantaneous" -> "latest"
                                else -> ""
                            }
                            val idxStr = status.subIndices[k]?.let { "idx $it" }
                            val parts = listOfNotNull(win.ifEmpty { null }, v, idxStr).joinToString(", ")
                            "${k.uppercase(Locale.US)} ($parts)"
                        }
                        Text(
                            text = "Pollutants: $breakdown",
                            style = MaterialTheme.typography.labelSmall,
                            color = TextSecondaryDark
                        )
                    }
                    if (officialAlerts != null) {
                        Text(
                            text = "IMD / SACHET: ${officialAlerts.status} (${officialAlerts.note ?: "checked"})",
                            style = MaterialTheme.typography.labelSmall,
                            color = TextSecondaryDark
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun MetricCol(
    icon: ImageVector,
    value: String,
    label: String,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier.padding(horizontal = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp)
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = AccentSky,
            modifier = Modifier.size(18.dp)
        )
        Text(
            text = value,
            style = MaterialTheme.typography.bodyMedium,
            fontWeight = FontWeight.SemiBold,
            color = TextPrimaryDark,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = TextSecondaryDark,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
private fun BlockPillTile(
    step: PlanStep,
    isCurrent: Boolean,
    isSelected: Boolean,
    hasBackup: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val shortTitle = when (step.block) {
        "morning" -> "Morn"
        "midday" -> "Midday"
        "evening" -> "Eve"
        "night" -> "Night"
        else -> step.block
    }
    val timeHint = when (step.block) {
        "morning" -> "05:00"
        "midday" -> "11:00"
        "evening" -> "17:00"
        "night" -> "21:00"
        else -> ""
    }
    val icon = when (step.block) {
        "morning" -> Icons.Outlined.WbTwilight
        "midday" -> Icons.Outlined.WbSunny
        "evening" -> Icons.Outlined.Air
        else -> Icons.Outlined.NightsStay
    }
    val shortStatus = when {
        hasBackup -> "Backup"
        step.windowGuidance == "open" -> "Open"
        step.windowGuidance == "close" -> "Close"
        else -> "Brief"
    }

    val shape = RoundedCornerShape(22.dp)
    val bgModifier = if (isSelected) {
        Modifier
            .clip(shape)
            .background(Brush.verticalGradient(listOf(AccentSkyTop, AccentSkyBottom)))
    } else {
        Modifier
            .clip(shape)
            .background(CardDark)
            .border(1.dp, CardBorderDark, shape)
    }

    Column(
        modifier = modifier
            .then(bgModifier)
            .clickable(onClick = onClick)
            .padding(vertical = 12.dp, horizontal = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Text(
            text = if (isCurrent) "$shortTitle •" else shortTitle,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.SemiBold,
            color = if (isSelected) Color.White else TextPrimaryDark,
            maxLines = 1,
            softWrap = false
        )
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = if (isSelected) Color.White else AccentSky,
            modifier = Modifier.size(22.dp)
        )
        Text(
            text = shortStatus,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.Medium,
            color = if (isSelected) Color.White else TextSecondaryDark,
            maxLines = 1,
            softWrap = false
        )
        Text(
            text = timeHint,
            style = MaterialTheme.typography.labelSmall,
            color = if (isSelected) Color.White.copy(alpha = 0.85f) else TextMutedDark,
            maxLines = 1,
            softWrap = false
        )
    }
}

@Composable
private fun ActionDetailCard(
    step: PlanStep,
    isNow: Boolean,
    appliedFallback: FallbackOutcome?,
    onCantDo: () -> Unit,
    onRestore: () -> Unit
) {
    val blockTitle = when (step.block) {
        "morning" -> "Morning · 05:00–11:00"
        "midday" -> "Midday · 11:00–17:00"
        "evening" -> "Evening · 17:00–21:00"
        "night" -> "Night · 21:00–05:00"
        else -> step.block
    }
    val windowLabel = when (step.windowGuidance) {
        "open" -> "Open windows"
        "close" -> "Keep windows closed"
        else -> "Brief vent only"
    }
    val isExtremeNight = step.category == "night_extreme_heat"
    val isDanger = isExtremeNight || (appliedFallback != null && !appliedFallback.safeOptionAvailable)

    Surface(
        shape = RoundedCornerShape(20.dp),
        color = if (isDanger) DangerRedBgDark else CardDark,
        border = BorderStroke(
            1.dp,
            if (isDanger) DangerRedBorderDark else CardBorderDark
        ),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    modifier = Modifier
                        .weight(1f)
                        .padding(end = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = blockTitle,
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = if (isDanger) DangerRedDark else TextPrimaryDark,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (isNow) {
                        Surface(
                            shape = RoundedCornerShape(50),
                            color = AccentSky.copy(alpha = 0.2f)
                        ) {
                            Text(
                                text = "NOW",
                                style = MaterialTheme.typography.labelSmall,
                                color = AccentSky,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                softWrap = false,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp)
                            )
                        }
                    }
                }
                Text(
                    text = if (appliedFallback != null) "Backup" else windowLabel,
                    style = MaterialTheme.typography.labelSmall,
                    color = if (isDanger) DangerRedDark else TextSecondaryDark,
                    maxLines = 1,
                    softWrap = false
                )
            }

            if (appliedFallback != null) {
                Text(
                    text = appliedFallback.nextBestAction,
                    style = MaterialTheme.typography.bodyMedium,
                    color = TextPrimaryDark
                )
                Text(
                    text = appliedFallback.explanation,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondaryDark
                )
                if (appliedFallback.showDangerSigns && appliedFallback.dangerSigns.isNotEmpty()) {
                    HorizontalDivider(color = DangerRedBorderDark)
                    Text(
                        text = appliedFallback.dangerSigns.joinToString("\n• ", prefix = "• "),
                        style = MaterialTheme.typography.bodySmall,
                        color = DangerRedDark
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = onCantDo,
                        border = BorderStroke(1.dp, CardBorderDark),
                        shape = RoundedCornerShape(50),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = TextPrimaryDark)
                    ) {
                        Text("Change barrier")
                    }
                    TextButton(onClick = onRestore) {
                        Text("Reset", color = TextSecondaryDark)
                    }
                }
            } else {
                Text(
                    text = step.action,
                    style = MaterialTheme.typography.bodyMedium,
                    color = TextPrimaryDark
                )
                Text(
                    text = step.reason,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextSecondaryDark
                )
                if (!step.powerCutAction.isNullOrBlank()) {
                    HorizontalDivider(color = CardBorderDark)
                    Text(
                        text = "If power goes out: ${step.powerCutAction.removePrefix("Power-cut backup: ")}",
                        style = MaterialTheme.typography.bodySmall,
                        color = AccentSky
                    )
                }
                if (step.block == "night" && !step.confidenceNote.isNullOrBlank()) {
                    Text(
                        text = step.confidenceNote,
                        style = MaterialTheme.typography.labelSmall,
                        color = TextMutedDark
                    )
                }
                if (step.fallbackAvailable) {
                    OutlinedButton(
                        onClick = onCantDo,
                        border = BorderStroke(1.dp, CardBorderDark),
                        shape = RoundedCornerShape(50),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = TextPrimaryDark)
                    ) {
                        Text("I can't do this")
                    }
                }
            }
        }
    }
}

private fun formatLocalObservationTime(isoUtc: String): String {
    if (isoUtc.isBlank()) return "n/a"
    return try {
        val instant = Instant.parse(isoUtc)
        val zone = ZoneId.systemDefault()
        val localZdt = instant.atZone(zone)
        val today = LocalDate.now(zone)
        val pattern = if (localZdt.toLocalDate() == today) "h:mm a z" else "MMM d, h:mm a z"
        localZdt.format(DateTimeFormatter.ofPattern(pattern, Locale.ENGLISH))
    } catch (_: Exception) {
        formatRawUtcTime(isoUtc)
    }
}

private fun formatRawUtcTime(isoUtc: String): String {
    if (isoUtc.isBlank()) return "n/a"
    return try {
        val instant = Instant.parse(isoUtc)
        instant.atZone(ZoneOffset.UTC)
            .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm 'UTC'", Locale.ENGLISH))
    } catch (_: Exception) {
        isoUtc.replace("T", " ").take(16) + " UTC"
    }
}
