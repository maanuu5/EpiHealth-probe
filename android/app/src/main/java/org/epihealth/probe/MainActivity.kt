package org.epihealth.probe

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Today
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import kotlinx.coroutines.launch
import org.epihealth.probe.data.BarrierEvent
import org.epihealth.probe.data.CityOption
import org.epihealth.probe.data.DailyPlanResponse
import org.epihealth.probe.data.FallbackOutcome
import org.epihealth.probe.data.FallbackRequest
import org.epihealth.probe.data.HomeProfile
import org.epihealth.probe.data.PlanRequest
import org.epihealth.probe.data.PlanStep
import org.epihealth.probe.data.PlannerApiClient
import org.epihealth.probe.data.PlannerJson
import org.epihealth.probe.ui.DangerSignsScreen
import org.epihealth.probe.ui.EpiHealthTheme
import org.epihealth.probe.ui.FallbackBottomSheet
import org.epihealth.probe.ui.HomeSetupScreen
import org.epihealth.probe.ui.TodayScreen
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            EpiHealthTheme {
                EpiHealthProbeApp(context = applicationContext)
            }
        }
    }
}

@Composable
private fun EpiHealthProbeApp(context: Context) {
    val prefs = remember { context.getSharedPreferences("epihealth_probe_prefs", Context.MODE_PRIVATE) }
    val apiClient = remember { PlannerApiClient() }
    val scope = rememberCoroutineScope()

    var selectedTab by remember { mutableIntStateOf(0) }
    var baseUrl by remember {
        mutableStateOf(prefs.getString("base_url", "http://127.0.0.1:8000") ?: "http://127.0.0.1:8000")
    }
    val hasExplicitBaseUrl = remember { prefs.contains("base_url") }
    var cityId by remember {
        mutableStateOf(prefs.getString("city_id", "ahmedabad") ?: "ahmedabad")
    }
    var homeProfile by remember {
        mutableStateOf(
            HomeProfile(
                topFloor = prefs.getBoolean("top_floor", false),
                metalRoof = prefs.getBoolean("metal_roof", false),
                cooling = prefs.getString("cooling", "fan") ?: "fan",
                frequentPowerCuts = prefs.getBoolean("frequent_power_cuts", false)
            )
        )
    }
    var useGps by remember { mutableStateOf(prefs.getBoolean("use_gps", false)) }
    var gpsStatus by remember { mutableStateOf<String?>(null) }

    var cities by remember { mutableStateOf(listOf(CityOption(cityId = "ahmedabad", displayName = "Ahmedabad"))) }
    var activeScenario by remember { mutableStateOf("live") }
    var plan by remember { mutableStateOf<DailyPlanResponse?>(null) }
    var offlineLabel by remember { mutableStateOf<String?>(null) }
    var isLoading by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }

    var connResult by remember { mutableStateOf<String?>(null) }
    var connOk by remember { mutableStateOf<Boolean?>(null) }

    // Fallback bottom sheet state
    var sheetStep by remember { mutableStateOf<PlanStep?>(null) }
    var selectedReason by remember { mutableStateOf<String?>(null) }
    var fallbackOutcome by remember { mutableStateOf<FallbackOutcome?>(null) }
    var fallbackLoading by remember { mutableStateOf(false) }
    var fallbackError by remember { mutableStateOf<String?>(null) }
    var barrierStatus by remember { mutableStateOf<String?>(null) }

    fun saveHomePrefs(hp: HomeProfile) {
        prefs.edit()
            .putBoolean("top_floor", hp.topFloor)
            .putBoolean("metal_roof", hp.metalRoof)
            .putString("cooling", hp.cooling)
            .putBoolean("frequent_power_cuts", hp.frequentPowerCuts)
            .apply()
    }

    fun resolveCoords(): Pair<Double?, Double?> {
        if (!useGps) return null to null
        val granted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.ACCESS_COARSE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) {
            gpsStatus = "Location permission not granted; using city center."
            return null to null
        }
        val loc = readLastKnownCoarseLocation(context)
        return if (loc != null) {
            gpsStatus = "Using approximate location (${String.format("%.2f, %.2f", loc.latitude, loc.longitude)})."
            loc.latitude to loc.longitude
        } else {
            gpsStatus = "No cached location fix yet; using city center."
            null to null
        }
    }

    fun loadPlan(scenario: String = activeScenario) {
        scope.launch {
            isLoading = true
            errorMsg = null
            val (lat, lon) = resolveCoords()
            val req = PlanRequest(cityId = cityId, homeProfile = homeProfile, lat = lat, lon = lon)
            val result = apiClient.fetchPlan(baseUrl, req, scenario)
            result.onSuccess { fetched ->
                plan = fetched
                offlineLabel = null
                val nowStr = LocalTime.now().format(DateTimeFormatter.ofPattern("HH:mm"))
                prefs.edit()
                    .putString("cached_plan_json", PlannerJson.serializePlanSnapshot(fetched, nowStr))
                    .apply()
            }.onFailure { exc ->
                val cached = prefs.getString("cached_plan_json", null)?.let {
                    PlannerJson.parsePlanSnapshot(it)
                }
                if (cached != null) {
                    plan = cached.plan
                    offlineLabel = cached.savedAtLabel
                } else {
                    errorMsg = exc.message ?: "Network unavailable"
                }
            }
            isLoading = false
        }
    }

    val locationLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            useGps = true
            prefs.edit().putBoolean("use_gps", true).apply()
            loadPlan()
        } else {
            useGps = false
            prefs.edit().putBoolean("use_gps", false).apply()
            gpsStatus = "Permission declined; using selected city center."
        }
    }

    LaunchedEffect(Unit) {
        if (!hasExplicitBaseUrl) {
            val usbOk = apiClient.checkHealth("http://127.0.0.1:8000").isSuccess
            if (!usbOk) {
                val emuOk = apiClient.checkHealth("http://10.0.2.2:8000").isSuccess
                if (emuOk) {
                    baseUrl = "http://10.0.2.2:8000"
                }
            }
        }
        apiClient.fetchCities(baseUrl).onSuccess { list ->
            if (list.isNotEmpty()) cities = list
        }
        loadPlan()
    }

    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Outlined.Today, contentDescription = "Today") },
                    label = { Text("Today") }
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    icon = { Icon(Icons.Outlined.Home, contentDescription = "My Home") },
                    label = { Text("My Home") }
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Outlined.Warning, contentDescription = "Danger Signs") },
                    label = { Text("Danger Signs") }
                )
            }
        }
    ) { paddingValues ->
        Box(modifier = Modifier.padding(paddingValues)) {
            when (selectedTab) {
                0 -> TodayScreen(
                    plan = plan,
                    isLoading = isLoading,
                    errorMessage = errorMsg,
                    offlineSavedLabel = offlineLabel,
                    activeScenario = activeScenario,
                    onSelectScenario = { next ->
                        activeScenario = next
                        loadPlan(next)
                    },
                    onRefresh = { loadPlan(activeScenario) },
                    onCantDoStep = { step ->
                        sheetStep = step
                        selectedReason = null
                        fallbackOutcome = null
                        fallbackError = null
                        barrierStatus = null
                    }
                )
                1 -> HomeSetupScreen(
                    cities = cities,
                    selectedCityId = cityId,
                    homeProfile = homeProfile,
                    useDeviceGps = useGps,
                    gpsStatusText = gpsStatus,
                    baseUrl = baseUrl,
                    connectionTestResult = connResult,
                    connectionOk = connOk,
                    onSelectCity = { nextCity ->
                        cityId = nextCity
                        prefs.edit().putString("city_id", nextCity).apply()
                        loadPlan()
                    },
                    onUpdateHome = { nextHome ->
                        homeProfile = nextHome
                        saveHomePrefs(nextHome)
                        loadPlan()
                    },
                    onToggleGps = { enable ->
                        if (!enable) {
                            useGps = false
                            prefs.edit().putBoolean("use_gps", false).apply()
                            gpsStatus = "Using selected city center."
                            loadPlan()
                        } else {
                            val granted = ContextCompat.checkSelfPermission(
                                context,
                                Manifest.permission.ACCESS_COARSE_LOCATION
                            ) == PackageManager.PERMISSION_GRANTED
                            if (granted) {
                                useGps = true
                                prefs.edit().putBoolean("use_gps", true).apply()
                                loadPlan()
                            } else {
                                locationLauncher.launch(Manifest.permission.ACCESS_COARSE_LOCATION)
                            }
                        }
                    },
                    onUpdateBaseUrl = { nextUrl ->
                        baseUrl = nextUrl
                        prefs.edit().putString("base_url", nextUrl).apply()
                    },
                    onTestConnection = {
                        scope.launch {
                            apiClient.checkHealth(baseUrl).onSuccess { msg ->
                                connOk = true
                                connResult = msg
                                apiClient.fetchCities(baseUrl).onSuccess { if (it.isNotEmpty()) cities = it }
                                loadPlan()
                            }.onFailure { err ->
                                connOk = false
                                connResult = "Failed: ${err.message}"
                            }
                        }
                    }
                )
                2 -> DangerSignsScreen()
            }
        }
    }

    val currentSheetStep = sheetStep
    if (currentSheetStep != null) {
        FallbackBottomSheet(
            step = currentSheetStep,
            areaId = plan?.status?.cityId ?: cityId,
            selectedReason = selectedReason,
            outcome = fallbackOutcome,
            isLoading = fallbackLoading,
            errorMessage = fallbackError,
            barrierStatusMessage = barrierStatus,
            onSelectReason = { reason ->
                selectedReason = reason
                barrierStatus = null
                fallbackError = null
                scope.launch {
                    fallbackLoading = true
                    val req = FallbackRequest(
                        stepId = currentSheetStep.stepId,
                        category = currentSheetStep.category,
                        heatLevel = currentSheetStep.heatLevel,
                        airLevel = currentSheetStep.airLevel,
                        reason = reason,
                        bestWindowHours = currentSheetStep.bestWindowHours,
                        home = homeProfile
                    )
                    apiClient.fetchFallback(baseUrl, req).onSuccess { out ->
                        fallbackOutcome = out
                    }.onFailure {
                        fallbackOutcome = null
                        fallbackError = "Offline — cannot reach server for step backup. Check the Danger Signs tab if symptoms appear."
                    }
                    fallbackLoading = false
                }
            },
            onSubmitBarrier = { reason, consented ->
                scope.launch {
                    val area = (plan?.status?.cityId ?: cityId).ifBlank { "ahmedabad" }
                    val ev = BarrierEvent(
                        areaId = area,
                        reason = reason,
                        dateIso = LocalDate.now().toString(),
                        consented = consented
                    )
                    apiClient.submitBarrier(baseUrl, ev).onSuccess { ok ->
                        barrierStatus = if (ok) {
                            "Shared anonymously for $area (aggregated only when 5+ people report)."
                        } else {
                            "Not recorded."
                        }
                    }.onFailure {
                        barrierStatus = "Offline — could not upload barrier."
                    }
                }
            },
            onDismiss = { sheetStep = null }
        )
    }
}

@SuppressLint("MissingPermission")
private fun readLastKnownCoarseLocation(context: Context): Location? {
    val lm = context.getSystemService(Context.LOCATION_SERVICE) as? LocationManager ?: return null
    val providers = listOf(LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER)
    return providers.mapNotNull { provider ->
        try {
            lm.getLastKnownLocation(provider)
        } catch (_: SecurityException) {
            null
        } catch (_: IllegalArgumentException) {
            null
        }
    }.maxByOrNull { it.time }
}
