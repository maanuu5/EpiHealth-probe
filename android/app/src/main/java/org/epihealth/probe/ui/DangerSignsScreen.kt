package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Air
import androidx.compose.material.icons.outlined.Thermostat
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

private val HeatAccent = Color(0xFFFB923C)
private val HeatCardBg = Color(0xFF251814)
private val HeatCardBorder = Color(0xFF8A3818)

@Composable
fun DangerSignsScreen() {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(BgObsidianTop, BgObsidianBottom)))
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(
                text = "Danger Signs",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.SemiBold,
                color = TextPrimaryDark
            )
            Text(
                text = "Available offline anytime, even in Airplane Mode.",
                style = MaterialTheme.typography.bodySmall,
                color = TextSecondaryDark
            )

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = HeatCardBg,
                border = BorderStroke(1.dp, HeatCardBorder),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Thermostat,
                            contentDescription = null,
                            tint = HeatAccent,
                            modifier = Modifier.size(20.dp)
                        )
                        Text(
                            text = "Heat Emergency",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                            color = HeatAccent
                        )
                    }
                    Text(
                        text = "• Confusion, disorientation, or slurred speech\n• Fainting, severe dizziness, or sudden weakness\n• Hot skin with nausea, vomiting, or fast pulse",
                        style = MaterialTheme.typography.bodyMedium,
                        color = TextPrimaryDark
                    )
                    HorizontalDivider(color = HeatCardBorder.copy(alpha = 0.6f))
                    Text(
                        text = "Stop immediately, move to shade/cool indoors, cool skin with wet cloth, and contact local emergency services.",
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.SemiBold,
                        color = HeatAccent
                    )
                }
            }

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = DangerRedBgDark,
                border = BorderStroke(1.dp, DangerRedBorderDark),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Air,
                            contentDescription = null,
                            tint = DangerRedDark,
                            modifier = Modifier.size(20.dp)
                        )
                        Text(
                            text = "Breathing / Air Emergency",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                            color = DangerRedDark
                        )
                    }
                    Text(
                        text = "• Shortness of breath or wheezing not easing with rest\n• Chest tightness or persistent coughing fits\n• Bluish lips/nails or trouble speaking full sentences",
                        style = MaterialTheme.typography.bodyMedium,
                        color = TextPrimaryDark
                    )
                    HorizontalDivider(color = DangerRedBorderDark.copy(alpha = 0.7f))
                    Text(
                        text = "Move indoors away from traffic/smoke, use a prescribed reliever inhaler if available, and contact local emergency services.",
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.SemiBold,
                        color = DangerRedDark
                    )
                }
            }

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = CardDark,
                border = BorderStroke(1.dp, CardBorderDark),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Text(
                        text = "Sources & Notice",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimaryDark
                    )
                    Text(
                        text = "India CPCB National AQI · AMC / IMD Heat Action Plan · MoHFW Heat Advisories · WHO Air & Heat Guidelines",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondaryDark
                    )
                    Text(
                        text = "General preventive guidance, not personal medical advice. Follow your doctor's limits if you have asthma, heart disease, kidney disease, or fluid/salt restrictions.",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextMutedDark
                    )
                }
            }

            Spacer(modifier = Modifier.height(12.dp))
        }
    }
}
