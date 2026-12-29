package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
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
import org.epihealth.probe.data.FallbackOutcome
import org.epihealth.probe.data.PlanStep

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun FallbackBottomSheet(
    step: PlanStep,
    areaId: String,
    selectedReason: String?,
    outcome: FallbackOutcome?,
    isLoading: Boolean,
    isSubmittingBarrier: Boolean,
    errorMessage: String?,
    barrierStatusMessage: String?,
    onSelectReason: (String) -> Unit,
    onSubmitBarrier: (reason: String, consented: Boolean) -> Unit,
    onUseStep: (FallbackOutcome) -> Unit,
    onDismiss: () -> Unit
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var consentChecked by remember(step.stepId, selectedReason) { mutableStateOf(false) }

    val blockTitle = when (step.block) {
        "morning" -> "Morning · 05:00–11:00"
        "midday" -> "Midday · 11:00–17:00"
        "evening" -> "Evening · 17:00–21:00"
        "night" -> "Night · 21:00–05:00"
        else -> step.block
    }

    val reasons = remember(step.block) {
        if (step.block == "night") {
            listOf(
                "no_power" to "No electricity",
                "cannot_leave_room" to "Stuck in room",
                "cost" to "Too costly",
                "no_water" to "No water",
                "caregiving" to "Caring for family"
            )
        } else {
            listOf(
                "work" to "Working outdoors",
                "no_shade" to "No shade",
                "no_water" to "No water",
                "cost" to "Too costly",
                "caregiving" to "Caring for family",
                "cannot_leave_room" to "Can't leave room",
                "no_power" to "No electricity"
            )
        }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = BgObsidianTop
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "What is making this hard?",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimaryDark
                    )
                    Text(
                        text = "$blockTitle: ${step.action}",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondaryDark,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Outlined.Close, contentDescription = "Close", tint = TextPrimaryDark)
                }
            }

            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                reasons.forEach { (key, label) ->
                    FilterChip(
                        selected = selectedReason == key,
                        onClick = { onSelectReason(key) },
                        label = { Text(label) }
                    )
                }
            }

            if (isLoading) {
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth(),
                    color = AccentSky,
                    trackColor = CardDarkElevated
                )
            }

            if (errorMessage != null) {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = AccentSkySoftBg,
                    border = BorderStroke(1.dp, AccentSkyBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = errorMessage,
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondaryDark,
                        modifier = Modifier.padding(12.dp)
                    )
                }
            }

            if (outcome != null) {
                val isSafe = outcome.safeOptionAvailable
                Surface(
                    shape = RoundedCornerShape(18.dp),
                    color = if (isSafe) CardDark else DangerRedBgDark,
                    border = BorderStroke(
                        1.dp,
                        if (isSafe) CardBorderDark else DangerRedBorderDark
                    ),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Text(
                            text = if (isSafe) "Next best step" else "No fully safe option",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                            color = if (isSafe) AccentSky else DangerRedDark
                        )
                        Text(
                            text = outcome.nextBestAction,
                            style = MaterialTheme.typography.bodyMedium,
                            color = TextPrimaryDark
                        )
                        Text(
                            text = outcome.explanation,
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondaryDark
                        )

                        if (outcome.showDangerSigns && outcome.dangerSigns.isNotEmpty()) {
                            HorizontalDivider(color = DangerRedBorderDark)
                            Text(
                                text = "Watch for danger signs:",
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.SemiBold,
                                color = DangerRedDark
                            )
                            outcome.dangerSigns.forEach { sign ->
                                Text(
                                    text = "• $sign",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = TextPrimaryDark
                                )
                            }
                        }
                    }
                }
            }

            if (selectedReason != null && outcome != null) {
                HorizontalDivider(color = CardBorderDark)
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(
                            checked = consentChecked,
                            onCheckedChange = { consentChecked = it }
                        )
                        Text(
                            text = "Share this barrier anonymously for $areaId (no name or GPS; shown only if 5+ people report it)",
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondaryDark
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        if (consentChecked && barrierStatusMessage == null) {
                            OutlinedButton(
                                onClick = { onSubmitBarrier(selectedReason, consentChecked) },
                                enabled = !isSubmittingBarrier,
                                border = BorderStroke(1.dp, CardBorderDark),
                                shape = RoundedCornerShape(50),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text(
                                    text = if (isSubmittingBarrier) "Sending..." else "Share",
                                    maxLines = 1,
                                    softWrap = false
                                )
                            }
                        }
                        Button(
                            onClick = { onUseStep(outcome) },
                            shape = RoundedCornerShape(50),
                            modifier = Modifier.weight(1f)
                        ) {
                            Text(
                                text = "Use this step",
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                    }

                    if (barrierStatusMessage != null) {
                        Text(
                            text = barrierStatusMessage,
                            style = MaterialTheme.typography.labelSmall,
                            color = SafeEmeraldDot
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(18.dp))
        }
    }
}
