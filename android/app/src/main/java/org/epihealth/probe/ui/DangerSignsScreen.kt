package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

@Composable
fun DangerSignsScreen() {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text(
            text = "Danger Signs",
            style = MaterialTheme.typography.titleLarge,
            fontWeight = FontWeight.SemiBold,
            color = InkPrimary
        )
        Text(
            text = "Available offline anytime, even in Airplane Mode.",
            style = MaterialTheme.typography.bodySmall,
            color = InkSecondary
        )

        Surface(
            shape = RoundedCornerShape(6.dp),
            color = DangerRedBg,
            border = BorderStroke(1.dp, DangerRed.copy(alpha = 0.55f)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "Heat Emergency",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = DangerRed
                )
                Text(
                    text = "• Confusion, disorientation, or slurred speech\n• Fainting, severe dizziness, or sudden weakness\n• Hot skin with nausea, vomiting, or fast pulse",
                    style = MaterialTheme.typography.bodyMedium,
                    color = InkPrimary
                )
                HorizontalDivider(color = DangerRed.copy(alpha = 0.25f))
                Text(
                    text = "Stop immediately, move to shade/cool indoors, cool skin with wet cloth, and contact local emergency services.",
                    style = MaterialTheme.typography.bodySmall,
                    fontWeight = FontWeight.SemiBold,
                    color = DangerRed
                )
            }
        }

        Surface(
            shape = RoundedCornerShape(6.dp),
            color = DangerRedBg,
            border = BorderStroke(1.dp, DangerRed.copy(alpha = 0.55f)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "Breathing / Air Emergency",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = DangerRed
                )
                Text(
                    text = "• Shortness of breath or wheezing not easing with rest\n• Chest tightness or persistent coughing fits\n• Bluish lips/nails or trouble speaking full sentences",
                    style = MaterialTheme.typography.bodyMedium,
                    color = InkPrimary
                )
                HorizontalDivider(color = DangerRed.copy(alpha = 0.25f))
                Text(
                    text = "Move indoors away from traffic/smoke, use a prescribed reliever inhaler if available, and contact local emergency services.",
                    style = MaterialTheme.typography.bodySmall,
                    fontWeight = FontWeight.SemiBold,
                    color = DangerRed
                )
            }
        }

        Surface(
            shape = RoundedCornerShape(6.dp),
            color = SurfaceWhite,
            border = BorderStroke(1.dp, HairlineBorder),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "Sources & Notice",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = InkPrimary
                )
                Text(
                    text = "India CPCB National AQI · AMC / IMD Heat Action Plan · MoHFW Heat Advisories · WHO Air & Heat Guidelines",
                    style = MaterialTheme.typography.bodySmall,
                    color = InkSecondary
                )
                Text(
                    text = "General preventive guidance, not personal medical advice. Follow your doctor's limits if you have asthma, heart disease, kidney disease, or fluid/salt restrictions.",
                    style = MaterialTheme.typography.labelSmall,
                    color = InkMuted
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))
    }
}
