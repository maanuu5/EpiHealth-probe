package org.epihealth.probe.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.epihealth.probe.data.CityOption
import org.epihealth.probe.data.HomeProfile

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HomeSetupScreen(
    cities: List<CityOption>,
    selectedCityId: String,
    homeProfile: HomeProfile,
    useDeviceGps: Boolean,
    gpsStatusText: String?,
    baseUrl: String,
    connectionTestResult: String?,
    connectionOk: Boolean?,
    onSelectCity: (String) -> Unit,
    onUpdateHome: (HomeProfile) -> Unit,
    onToggleGps: (Boolean) -> Unit,
    onUpdateBaseUrl: (String) -> Unit,
    onTestConnection: () -> Unit
) {
    var showDevBox by remember { mutableStateOf(false) }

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
                text = "My Home",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.SemiBold,
                color = TextPrimaryDark
            )

            Surface(
                shape = RoundedCornerShape(20.dp),
                color = CardDark,
                border = BorderStroke(1.dp, CardBorderDark),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Text(
                        text = "City & Location",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimaryDark
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        cities.forEach { city ->
                            FilterChip(
                                selected = city.cityId == selectedCityId,
                                onClick = { onSelectCity(city.cityId) },
                                label = { Text(city.displayName) }
                            )
                        }
                    }
                    HorizontalDivider(color = CardBorderDark)
                    SwitchRow(
                        title = "Use approximate device location",
                        subtitle = "For local weather & AQI only (never sent in barriers).",
                        checked = useDeviceGps,
                        onCheckedChange = onToggleGps
                    )
                    if (!gpsStatusText.isNullOrBlank()) {
                        Text(
                            text = gpsStatusText,
                            style = MaterialTheme.typography.labelSmall,
                            color = TextMutedDark
                        )
                    }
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
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Text(
                        text = "Room & Cooling",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = TextPrimaryDark
                    )
                    Text(
                        text = "Shapes your Night card and power-cut backup steps.",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondaryDark
                    )

                    SwitchRow(
                        title = "Top floor",
                        subtitle = "Room holds extra daytime heat.",
                        checked = homeProfile.topFloor,
                        onCheckedChange = { onUpdateHome(homeProfile.copy(topFloor = it)) }
                    )
                    HorizontalDivider(color = CardBorderDark)

                    SwitchRow(
                        title = "Metal / tin roof",
                        subtitle = "Heats up fast and cools slowly.",
                        checked = homeProfile.metalRoof,
                        onCheckedChange = { onUpdateHome(homeProfile.copy(metalRoof = it)) }
                    )
                    HorizontalDivider(color = CardBorderDark)

                    SwitchRow(
                        title = "Frequent power cuts",
                        subtitle = "Always show no-electricity sleep tips.",
                        checked = homeProfile.frequentPowerCuts,
                        onCheckedChange = { onUpdateHome(homeProfile.copy(frequentPowerCuts = it)) }
                    )
                    HorizontalDivider(color = CardBorderDark)

                    Text(
                        text = "Cooling available",
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                        color = TextPrimaryDark
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        listOf(
                            "none" to "None",
                            "fan" to "Fan",
                            "evaporative_cooler" to "Cooler",
                            "ac" to "AC"
                        ).forEach { (key, label) ->
                            FilterChip(
                                selected = homeProfile.cooling == key,
                                onClick = { onUpdateHome(homeProfile.copy(cooling = key)) },
                                label = { Text(label) }
                            )
                        }
                    }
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
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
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
                                text = "Backend Server",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.SemiBold,
                                color = TextPrimaryDark
                            )
                            Text(
                                text = baseUrl,
                                style = MaterialTheme.typography.bodySmall,
                                color = TextMutedDark,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        TextButton(onClick = { showDevBox = !showDevBox }) {
                            Text(
                                text = if (showDevBox) "Hide" else "Configure",
                                color = AccentSky,
                                maxLines = 1,
                                softWrap = false
                            )
                        }
                    }

                    if (showDevBox) {
                        OutlinedTextField(
                            value = baseUrl,
                            onValueChange = onUpdateBaseUrl,
                            label = { Text("Server URL") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            OutlinedButton(
                                onClick = { onUpdateBaseUrl("http://127.0.0.1:8000") },
                                border = BorderStroke(1.dp, CardBorderDark),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("USB Phone", maxLines = 1, softWrap = false)
                            }
                            OutlinedButton(
                                onClick = { onUpdateBaseUrl("http://10.0.2.2:8000") },
                                border = BorderStroke(1.dp, CardBorderDark),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("Emulator", maxLines = 1, softWrap = false)
                            }
                        }

                        Button(onClick = onTestConnection, shape = RoundedCornerShape(50)) {
                            Text("Test Connection", maxLines = 1, softWrap = false)
                        }

                        if (!connectionTestResult.isNullOrBlank()) {
                            Text(
                                text = connectionTestResult,
                                style = MaterialTheme.typography.bodySmall,
                                color = if (connectionOk == true) SafeEmeraldDot else DangerRedDark
                            )
                        }
                    }
                }
            }

            Spacer(modifier = Modifier.height(12.dp))
        }
    }
}

@Composable
private fun SwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                color = TextPrimaryDark
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = TextSecondaryDark
            )
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}
