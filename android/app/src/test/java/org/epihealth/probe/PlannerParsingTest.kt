package org.epihealth.probe

import org.epihealth.probe.data.BarrierEvent
import org.epihealth.probe.data.DailyPlanResponse
import org.epihealth.probe.data.PlannerJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PlannerParsingTest {

    @Test
    fun parsesPartialHybridPlanWithWithheldOverallAqi() {
        val json = """
            {
              "status": {
                "city_id": "ahmedabad",
                "city_name": "Ahmedabad",
                "is_demo_scenario": true,
                "scenario_name": "Missing / Partial Air Data (Demo)",
                "temp_c": 38.2,
                "daily_max_temperature_c": 40.5,
                "heat_alert_label": "WHITE: No Heat Alert (<= 41.0 C)",
                "overall_aqi": null,
                "aqi_status_note": "Overall AQI cannot be calculated: CPCB requires at least 3 pollutants including PM2.5 or PM10.",
                "averaging_periods": {"pm25": "24h_mean", "pm10": "24h_mean"},
                "dominant_pollutant": "pm25",
                "dominant_sub_index": 127,
                "sub_indices": {"pm25": 127, "pm10": 117},
                "air_data_status": "provisional",
                "air_assessment_label": "Provisional Hybrid",
                "is_hybrid": true,
                "pollutant_sources": {"pm25": "Ground", "pm10": "Ground", "no2": "Modeled"},
                "air_source": "HYBRID_OPENAQ_OPEN_METEO",
                "observed_at_iso": "2026-12-29T06:00:00Z"
              },
              "best_outdoor_window": "06:00-08:00",
              "steps": [
                {
                  "step_id": "step_midday",
                  "block": "midday",
                  "category": "avoid_midday_heat",
                  "action": "Close sunlit windows and hydrate.",
                  "reason": "High afternoon heat.",
                  "window_guidance": "close",
                  "heat_level": "high",
                  "air_level": "missing",
                  "fallback_available": true
                }
              ],
              "official_alerts": {
                "source": "NDMA SACHET",
                "status": "NONE_ACTIVE",
                "alerts": [],
                "fallback_used": false,
                "note": "No active alerts."
              },
              "dietary_hydration_guidance": [
                "Drink ORS or nimbu-pani regularly."
              ],
              "data_notes": ["Demo note"],
              "disclaimer": "General preventive guidance, not personal medical advice.",
              "sources": ["India CPCB National AQI"]
            }
        """.trimIndent()

        val parsed = PlannerJson.parsePlan(json)
        assertNull(parsed.status.overallAqi)
        assertTrue(parsed.status.isHybrid)
        assertEquals("Provisional Hybrid", parsed.status.airAssessmentLabel)
        assertEquals("Ground", parsed.status.pollutantSources["pm25"])
        assertEquals("Modeled", parsed.status.pollutantSources["no2"])
        assertEquals("pm25", parsed.status.dominantPollutant)
        assertEquals(127, parsed.status.dominantSubIndex)
        assertEquals(127, parsed.status.subIndices["pm25"])
        assertEquals(117, parsed.status.subIndices["pm10"])
        assertEquals("NONE_ACTIVE", parsed.officialAlerts?.status)
        assertEquals(1, parsed.dietaryHydrationGuidance.size)
        assertEquals(1, parsed.steps.size)
    }

    @Test
    fun parsesNonNullAqiAndAmcAlertLabel() {
        val json = """
            {
              "status": {
                "city_id": "ahmedabad",
                "city_name": "Ahmedabad",
                "is_demo_scenario": false,
                "temp_c": 41.2,
                "daily_max_temperature_c": 42.1,
                "heat_alert_label": "YELLOW: Hot Day Advisory (41.1-43.0 C)",
                "overall_aqi": 154,
                "dominant_pollutant": "pm10",
                "dominant_sub_index": 154,
                "air_data_status": "official",
                "air_assessment_label": "Valid 24h Ground",
                "is_hybrid": false,
                "air_source": "OPENAQ_GROUND",
                "observed_at_iso": "2026-12-29T06:00:00Z"
              },
              "steps": []
            }
        """.trimIndent()

        val parsed = PlannerJson.parsePlan(json)
        assertEquals(154, parsed.status.overallAqi)
        assertEquals("YELLOW: Hot Day Advisory (41.1-43.0 C)", parsed.status.heatAlertLabel)
        assertFalse(parsed.status.isHybrid)
    }

    @Test
    fun parsesFallbackSafeAndUnsafeDangerSignsOutcomes() {
        val unsafeJson = """
            {
              "original_step_id": "step_midday",
              "reason": "work",
              "safe_option_available": false,
              "next_best_action": "Take 15 min shade breaks. Follow your doctor's limits if you are on fluid or salt restrictions.",
              "explanation": "Extreme heat exceeds shade breaks alone.",
              "show_danger_signs": true,
              "danger_signs": [
                "Confusion or slurred speech -> contact local emergency services."
              ]
            }
        """.trimIndent()

        val unsafe = PlannerJson.parseFallback(unsafeJson)
        assertFalse(unsafe.safeOptionAvailable)
        assertTrue(unsafe.showDangerSigns)
        assertEquals(1, unsafe.dangerSigns.size)
        assertTrue(unsafe.nextBestAction.contains("fluid or salt restrictions"))

        val safeJson = """
            {
              "original_step_id": "step_night",
              "reason": "no_power",
              "safe_option_available": true,
              "next_best_action": "Use cool wet cloth on neck and wrists.",
              "explanation": "Evaporative skin cooling works without power.",
              "show_danger_signs": false,
              "danger_signs": []
            }
        """.trimIndent()
        val safe = PlannerJson.parseFallback(safeJson)
        assertTrue(safe.safeOptionAvailable)
        assertFalse(safe.showDangerSigns)
    }

    @Test
    fun cachesPlanOfflineSnapshotAndSerializesPrivacySafeBarrierEvent() {
        val samplePlan = DailyPlanResponse()
        val snapJson = PlannerJson.serializePlanSnapshot(samplePlan, "12:45")
        val restored = PlannerJson.parsePlanSnapshot(snapJson)
        assertEquals("12:45", restored?.savedAtLabel)

        val barrierJson = PlannerJson.serializeBarrierEvent(
            BarrierEvent(
                areaId = "ahmedabad",
                reason = "work",
                dateIso = "2026-12-29",
                consented = true
            )
        )
        assertTrue(barrierJson.contains("\"area_id\":\"ahmedabad\""))
        assertFalse(barrierJson.contains("lat"))
        assertFalse(barrierJson.contains("lon"))
        assertFalse(barrierJson.contains("user_id"))
    }
}
