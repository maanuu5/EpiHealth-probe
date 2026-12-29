package org.epihealth.probe.data

import com.google.gson.Gson
import com.google.gson.GsonBuilder
import com.google.gson.annotations.SerializedName

data class HomeProfile(
    @SerializedName("top_floor") val topFloor: Boolean = false,
    @SerializedName("metal_roof") val metalRoof: Boolean = false,
    val cooling: String = "fan",
    @SerializedName("frequent_power_cuts") val frequentPowerCuts: Boolean = false
)

data class PlanRequest(
    @SerializedName("city_id") val cityId: String = "ahmedabad",
    @SerializedName("home_profile") val homeProfile: HomeProfile = HomeProfile(),
    val lat: Double? = null,
    val lon: Double? = null
)

data class CurrentStatusBanner(
    @SerializedName("city_id") val cityId: String = "",
    @SerializedName("city_name") val cityName: String = "",
    @SerializedName("is_demo_scenario") val isDemoScenario: Boolean = false,
    @SerializedName("scenario_name") val scenarioName: String? = null,
    @SerializedName("temp_c") val tempC: Double? = null,
    @SerializedName("daily_max_temperature_c") val dailyMaxTemperatureC: Double? = null,
    @SerializedName("heat_alert_label") val heatAlertLabel: String? = null,
    @SerializedName("overall_aqi") val overallAqi: Int? = null,
    @SerializedName("aqi_status_note") val aqiStatusNote: String? = null,
    @SerializedName("averaging_periods") val averagingPeriods: Map<String, String> = emptyMap(),
    @SerializedName("dominant_pollutant") val dominantPollutant: String? = null,
    @SerializedName("dominant_sub_index") val dominantSubIndex: Int? = null,
    @SerializedName("sub_indices") val subIndices: Map<String, Int> = emptyMap(),
    @SerializedName("air_data_status") val airDataStatus: String = "missing",
    @SerializedName("air_assessment_label") val airAssessmentLabel: String = "",
    @SerializedName("is_hybrid") val isHybrid: Boolean = false,
    @SerializedName("pollutant_sources") val pollutantSources: Map<String, String> = emptyMap(),
    @SerializedName("air_source") val airSource: String = "",
    @SerializedName("observed_at_iso") val observedAtIso: String = "",
    @SerializedName("coverage_note") val coverageNote: String? = null
)

data class PlanStep(
    @SerializedName("step_id") val stepId: String = "",
    val block: String = "",
    val category: String = "",
    val action: String = "",
    val reason: String = "",
    @SerializedName("window_guidance") val windowGuidance: String = "brief_vent_only",
    @SerializedName("heat_level") val heatLevel: String = "missing",
    @SerializedName("air_level") val airLevel: String = "missing",
    @SerializedName("best_window_hours") val bestWindowHours: List<Int>? = null,
    @SerializedName("power_cut_action") val powerCutAction: String? = null,
    @SerializedName("confidence_note") val confidenceNote: String? = null,
    @SerializedName("fallback_available") val fallbackAvailable: Boolean = true
)

data class OfficialAlertItem(
    val identifier: String? = null,
    val headline: String = "",
    @SerializedName("published_at") val publishedAt: String? = null,
    @SerializedName("matched_area") val matchedArea: String? = null
)

data class OfficialAlertStatus(
    val source: String = "",
    val status: String = "NONE_ACTIVE",
    val alerts: List<OfficialAlertItem> = emptyList(),
    @SerializedName("fallback_used") val fallbackUsed: Boolean = false,
    val note: String? = null
)

data class DailyPlanResponse(
    val status: CurrentStatusBanner = CurrentStatusBanner(),
    @SerializedName("best_outdoor_window") val bestOutdoorWindow: String? = null,
    val steps: List<PlanStep> = emptyList(),
    @SerializedName("official_alerts") val officialAlerts: OfficialAlertStatus? = null,
    @SerializedName("dietary_hydration_guidance") val dietaryHydrationGuidance: List<String> = emptyList(),
    @SerializedName("data_notes") val dataNotes: List<String> = emptyList(),
    val disclaimer: String = "General preventive guidance, not personal medical advice.",
    val sources: List<String> = emptyList()
)

data class FallbackRequest(
    @SerializedName("step_id") val stepId: String,
    val category: String,
    @SerializedName("heat_level") val heatLevel: String,
    @SerializedName("air_level") val airLevel: String,
    val reason: String,
    @SerializedName("best_window_hours") val bestWindowHours: List<Int>? = null,
    val home: HomeProfile? = null
)

data class FallbackOutcome(
    @SerializedName("original_step_id") val originalStepId: String = "",
    val reason: String = "",
    @SerializedName("safe_option_available") val safeOptionAvailable: Boolean = true,
    @SerializedName("next_best_action") val nextBestAction: String = "",
    val explanation: String = "",
    @SerializedName("show_danger_signs") val showDangerSigns: Boolean = false,
    @SerializedName("danger_signs") val dangerSigns: List<String> = emptyList()
)

data class BarrierEvent(
    @SerializedName("area_id") val areaId: String,
    val reason: String,
    @SerializedName("date_iso") val dateIso: String,
    val consented: Boolean
)

data class BarrierRecordResponse(
    val recorded: Boolean = false
)

data class CityOption(
    @SerializedName("city_id") val cityId: String = "ahmedabad",
    @SerializedName("display_name") val displayName: String = "Ahmedabad",
    val state: String = "",
    val country: String = "",
    @SerializedName("threshold_profile") val thresholdProfile: String = "cpcb"
)

data class CitiesListResponse(
    val cities: List<CityOption> = emptyList()
)

data class CachedPlanSnapshot(
    val plan: DailyPlanResponse,
    val savedAtLabel: String
)

object PlannerJson {
    val gson: Gson = GsonBuilder().create()

    fun parsePlan(json: String): DailyPlanResponse =
        gson.fromJson(json, DailyPlanResponse::class.java)

    fun parseFallback(json: String): FallbackOutcome =
        gson.fromJson(json, FallbackOutcome::class.java)

    fun parseCities(json: String): List<CityOption> =
        gson.fromJson(json, CitiesListResponse::class.java).cities

    fun serializeBarrierEvent(event: BarrierEvent): String =
        gson.toJson(event)

    fun serializePlanSnapshot(plan: DailyPlanResponse, savedAtLabel: String): String =
        gson.toJson(CachedPlanSnapshot(plan = plan, savedAtLabel = savedAtLabel))

    fun parsePlanSnapshot(json: String): CachedPlanSnapshot? = try {
        gson.fromJson(json, CachedPlanSnapshot::class.java)
    } catch (_: Exception) {
        null
    }
}
