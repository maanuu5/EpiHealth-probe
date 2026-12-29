package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Refresh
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
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.epihealth.probe.data.CurrentStatusBanner
import org.epihealth.probe.data.DailyPlanResponse
import org.epihealth.probe.data.FallbackOutcome
import org.epihealth.probe.data.PlanStep
import java.time.LocalTime
import java.util.Locale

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

    val currentBlockKey = remember {
        val hr = LocalTime.now().hour
        when {
            hr in 5..10 -> "morning"
            hr in 11..16 -> "midday"
            hr in 17..20 -> "evening"
            else -> "night"
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        // Minimal top header
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(
                modifier = Modifier
                    .weight(1f)
                    .padding(end = 8.dp)
            ) {
                Text(
                    text = plan?.status?.cityName?.ifBlank { "Today" } ?: "Today",
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                    color = InkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = if (plan?.status?.isDemoScenario == true) {
                        "Demo: ${plan.status.scenarioName ?: activeScenario}"
                    } else {
                        "Daily heat & air guidance"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }

            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onRefresh) {
                    Icon(Icons.Outlined.Refresh, contentDescription = "Refresh", tint = InkPrimary)
                }
                Box {
                    IconButton(onClick = { menuOpen = true }) {
                        Icon(Icons.Outlined.MoreVert, contentDescription = "Scenarios", tint = InkPrimary)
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
        }

        if (isLoading) {
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth(),
                color = StrongBorder,
                trackColor = HairlineBorder
            )
        }

        if (offlineSavedLabel != null) {
            NoticeStrip(
                text = "Offline mode — showing saved plan from $offlineSavedLabel. Danger Signs tab still works.",
                isAlert = false
            )
        }

        if (errorMessage != null && plan == null) {
            NoticeStrip(
                text = "Could not connect to backend ($errorMessage). Open My Home to check your server link.",
                isAlert = true
            )
        }

        if (plan != null) {
            if (plan.status.isDemoScenario) {
                Surface(
                    shape = RoundedCornerShape(6.dp),
                    color = NoticeBg,
                    border = BorderStroke(1.dp, HairlineBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "Demo scenario active",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.Medium,
                            color = InkPrimary,
                            modifier = Modifier.weight(1f)
                        )
                        TextButton(onClick = { onSelectScenario("live") }) {
                            Text("Back to Live", color = InkPrimary, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }

            // Active official alert shown cleanly only when active
            val activeAlerts = plan.officialAlerts
            if (activeAlerts != null && activeAlerts.status == "ACTIVE_ALERTS" && activeAlerts.alerts.isNotEmpty()) {
                NoticeStrip(
                    text = "Official Alert: ${activeAlerts.alerts.joinToString("; ") { it.headline }}",
                    isAlert = true
                )
            }

            // Crisp summary card (Temp + AQI side by side, technical provenance collapsible)
            SummaryStatusCard(
                status = plan.status,
                officialAlerts = plan.officialAlerts,
                expanded = detailsExpanded,
                onToggleExpanded = { detailsExpanded = !detailsExpanded }
            )

            // Best time outside
            if (!plan.bestOutdoorWindow.isNullOrBlank()) {
                Surface(
                    shape = RoundedCornerShape(6.dp),
                    color = SubtleFill,
                    border = BorderStroke(1.dp, HairlineBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = "Safest time outside today: ${plan.bestOutdoorWindow}",
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                        color = InkPrimary,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                    )
                }
            }

            // Order steps so current time block ("Right Now") sits first
            val orderedSteps = remember(plan.steps, currentBlockKey) {
                val nowStep = plan.steps.filter { it.block == currentBlockKey }
                val rest = plan.steps.filter { it.block != currentBlockKey }
                nowStep + rest
            }

            orderedSteps.forEach { step ->
                StepCard(
                    step = step,
                    isNow = step.block == currentBlockKey,
                    appliedFallback = appliedFallbacks[step.stepId],
                    onCantDo = { onCantDoStep(step) },
                    onRestore = { onRestoreStep(step.stepId) }
                )
            }

            // Diet & Hydration tip card (concise)
            if (plan.dietaryHydrationGuidance.isNotEmpty()) {
                Surface(
                    shape = RoundedCornerShape(6.dp),
                    color = SurfaceWhite,
                    border = BorderStroke(1.dp, HairlineBorder),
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
                            color = InkPrimary
                        )
                        plan.dietaryHydrationGuidance.forEach { tip ->
                            Text(
                                text = tip,
                                style = MaterialTheme.typography.bodySmall,
                                color = InkSecondary
                            )
                        }
                    }
                }
            }

            // Quiet single footer
            Text(
                text = "${plan.disclaimer} Hourly blocks use forecast estimates.",
                style = MaterialTheme.typography.labelSmall,
                color = InkMuted,
                modifier = Modifier.padding(top = 2.dp, bottom = 12.dp)
            )
        }
    }
}

@Composable
private fun NoticeStrip(text: String, isAlert: Boolean) {
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = if (isAlert) DangerRedBg else NoticeBg,
        border = BorderStroke(1.dp, if (isAlert) DangerRed.copy(alpha = 0.45f) else HairlineBorder),
        modifier = Modifier.fillMaxWidth()
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.bodySmall,
            fontWeight = if (isAlert) FontWeight.Medium else FontWeight.Normal,
            color = if (isAlert) DangerRed else InkPrimary,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp)
        )
    }
}

@Composable
private fun SummaryStatusCard(
    status: CurrentStatusBanner,
    officialAlerts: org.epihealth.probe.data.OfficialAlertStatus?,
    expanded: Boolean,
    onToggleExpanded: () -> Unit
) {
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = SurfaceWhite,
        border = BorderStroke(1.dp, HairlineBorder),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // Left: Weather/Heat | Right: Air Quality
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "HEAT",
                        style = MaterialTheme.typography.labelSmall,
                        color = InkMuted
                    )
                    Text(
                        text = status.tempC?.let { String.format(Locale.US, "%.0f°C", it) } ?: "--",
                        style = MaterialTheme.typography.headlineMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = InkPrimary
                    )
                    val heatSub = buildString {
                        status.dailyMaxTemperatureC?.let {
                            append(String.format(Locale.US, "High %.0f°C", it))
                        }
                        status.heatAlertLabel?.substringBefore(" (")?.let { lbl ->
                            if (isNotEmpty()) append(" · ")
                            append(lbl.replace("WHITE: ", ""))
                        }
                    }
                    if (heatSub.isNotBlank()) {
                        Text(
                            text = heatSub,
                            style = MaterialTheme.typography.bodySmall,
                            color = InkSecondary
                        )
                    }
                }

                Column(
                    modifier = Modifier.weight(1f),
                    horizontalAlignment = Alignment.End
                ) {
                    Text(
                        text = "CPCB AIR QUALITY",
                        style = MaterialTheme.typography.labelSmall,
                        color = InkMuted
                    )
                    Text(
                        text = if (status.overallAqi != null) "${status.overallAqi}" else "Withheld",
                        style = MaterialTheme.typography.headlineMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = InkPrimary
                    )
                    val airSub = when {
                        status.overallAqi == null && !status.dominantPollutant.isNullOrBlank() ->
                            "Partial (${status.dominantPollutant.uppercase(Locale.US)} idx ${status.dominantSubIndex ?: "--"})"
                        !status.dominantPollutant.isNullOrBlank() ->
                            "Main: ${status.dominantPollutant.uppercase(Locale.US)} · ${status.airAssessmentLabel}"
                        else -> status.airAssessmentLabel
                    }
                    Text(
                        text = airSub,
                        style = MaterialTheme.typography.bodySmall,
                        color = InkSecondary
                    )
                }
            }

            if (status.overallAqi == null && !status.aqiStatusNote.isNullOrBlank()) {
                Text(
                    text = status.aqiStatusNote,
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary
                )
            }

            if (!status.coverageNote.isNullOrBlank()) {
                Text(
                    text = status.coverageNote,
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary
                )
            }

            HorizontalDivider(color = HairlineBorder)

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleExpanded),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                val timeShort = if (status.observedAtIso.isNotBlank()) {
                    status.observedAtIso.replace("T", " ").take(16) + " UTC"
                } else {
                    "n/a"
                }
                Text(
                    text = "${status.airAssessmentLabel} · $timeShort",
                    style = MaterialTheme.typography.labelSmall,
                    color = InkMuted
                )
                Text(
                    text = if (expanded) "Hide details ▲" else "Details ▾",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Medium,
                    color = InkPrimary
                )
            }

            if (expanded) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = "Air source: ${status.airSource}",
                        style = MaterialTheme.typography.labelSmall,
                        color = InkSecondary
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
                            if (win.isNotEmpty()) "${k.uppercase(Locale.US)} ($win, $v)" else "${k.uppercase(Locale.US)} ($v)"
                        }
                        Text(
                            text = "Pollutants: $breakdown",
                            style = MaterialTheme.typography.labelSmall,
                            color = InkSecondary
                        )
                    }
                    if (officialAlerts != null) {
                        Text(
                            text = "IMD / SACHET: ${officialAlerts.status} (${officialAlerts.note ?: "checked"})",
                            style = MaterialTheme.typography.labelSmall,
                            color = InkSecondary
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun StepCard(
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
        else -> step.block.replaceFirstChar { it.uppercase() }
    }
    val windowLabel = when (step.windowGuidance) {
        "open" -> "Open windows"
        "close" -> "Windows closed"
        else -> "Brief vent only"
    }
    val isExtremeNight = step.category == "night_extreme_heat"
    val isBackupDanger = appliedFallback != null && !appliedFallback.safeOptionAvailable

    Surface(
        shape = RoundedCornerShape(6.dp),
        color = if (isExtremeNight || isBackupDanger) DangerRedBg else SurfaceWhite,
        border = BorderStroke(
            width = if (isNow || isExtremeNight || isBackupDanger) 1.5.dp else 1.dp,
            color = when {
                isExtremeNight || isBackupDanger -> DangerRed
                isNow -> StrongBorder
                else -> HairlineBorder
            }
        ),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = blockTitle,
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = if (isExtremeNight || isBackupDanger) DangerRed else InkPrimary
                    )
                    if (isNow) {
                        Surface(
                            shape = RoundedCornerShape(3.dp),
                            color = StrongBorder
                        ) {
                            Text(
                                text = "NOW",
                                style = MaterialTheme.typography.labelSmall,
                                color = SurfaceWhite,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }
                }

                Text(
                    text = if (appliedFallback != null) "Backup step" else windowLabel,
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Medium,
                    color = if (isBackupDanger) DangerRed else InkSecondary
                )
            }

            if (appliedFallback != null) {
                Text(
                    text = appliedFallback.nextBestAction,
                    style = MaterialTheme.typography.bodyMedium,
                    color = InkPrimary
                )
                Text(
                    text = appliedFallback.explanation,
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary
                )
                if (appliedFallback.showDangerSigns && appliedFallback.dangerSigns.isNotEmpty()) {
                    HorizontalDivider(color = DangerRed.copy(alpha = 0.25f))
                    Text(
                        text = appliedFallback.dangerSigns.joinToString("\n• ", prefix = "• "),
                        style = MaterialTheme.typography.bodySmall,
                        color = DangerRed
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = onCantDo,
                        border = BorderStroke(1.dp, HairlineBorder),
                        shape = RoundedCornerShape(6.dp)
                    ) {
                        Text("Change barrier", color = InkPrimary)
                    }
                    TextButton(onClick = onRestore) {
                        Text("Reset", color = InkSecondary)
                    }
                }
            } else {
                Text(
                    text = step.action,
                    style = MaterialTheme.typography.bodyMedium,
                    color = InkPrimary
                )

                Text(
                    text = step.reason,
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary
                )

                if (!step.powerCutAction.isNullOrBlank()) {
                    HorizontalDivider(color = HairlineBorder)
                    Text(
                        text = "If power goes out: ${step.powerCutAction.removePrefix("Power-cut backup: ")}",
                        style = MaterialTheme.typography.bodySmall,
                        color = InkPrimary
                    )
                }

                if (step.block == "night" && !step.confidenceNote.isNullOrBlank()) {
                    Text(
                        text = step.confidenceNote,
                        style = MaterialTheme.typography.labelSmall,
                        color = InkMuted
                    )
                }

                if (step.fallbackAvailable) {
                    OutlinedButton(
                        onClick = onCantDo,
                        border = BorderStroke(1.dp, HairlineBorder),
                        shape = RoundedCornerShape(6.dp)
                    ) {
                        Text("I can't do this", color = InkPrimary)
                    }
                }
            }
        }
    }
}
