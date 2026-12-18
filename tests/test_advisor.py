"""Unit tests for deterministic rule-based health and dietary advisor."""

from epihealth_probe.advisor import evaluate_advisory, load_rules
from epihealth_probe.models import (
    CPCBAQIResult,
    MatchedHazardZone,
    SafetyStatus,
    WeatherObservation,
)


def _aqi(val: int) -> CPCBAQIResult:
    return CPCBAQIResult(overall_aqi=val, category="Test", prominent_pollutant="pm25")


def test_safe_baseline():
    rules = load_rules()
    res = evaluate_advisory(
        _aqi(35),
        WeatherObservation(
            temperature_c=26.0,
            apparent_temperature_c=26.5,
            relative_humidity_pct=45.0,
            precipitation_mm=0.0,
            uv_index=3.0,
        ),
        matched_zones=[],
        rules=rules,
    )
    assert res.zone_safety_status == SafetyStatus.SAFE
    assert "AQI_GOOD_BASELINE" in res.matched_rule_ids


def test_smog_only_poor_and_very_poor():
    rules = load_rules()
    weather = WeatherObservation(
        temperature_c=22.0,
        apparent_temperature_c=22.0,
        relative_humidity_pct=40.0,
        precipitation_mm=0.0,
        uv_index=2.0,
    )
    poor = evaluate_advisory(_aqi(240), weather, [], rules=rules)
    assert poor.zone_safety_status == SafetyStatus.UNHEALTHY
    assert "AQI_POOR_UNHEALTHY" in poor.matched_rule_ids
    assert any("N95" in p for p in poor.precautions)
    assert any("amla" in d.lower() for d in poor.dietary_hydration_guidance)

    very_poor = evaluate_advisory(_aqi(340), weather, [], rules=rules)
    assert very_poor.zone_safety_status == SafetyStatus.HIGH_RISK
    assert "AQI_VERY_POOR_HIGH_RISK" in very_poor.matched_rule_ids


def test_heatwave_only():
    rules = load_rules()
    res = evaluate_advisory(
        _aqi(40),
        WeatherObservation(
            temperature_c=41.0,
            apparent_temperature_c=43.0,
            relative_humidity_pct=30.0,
            precipitation_mm=0.0,
            uv_index=8.5,
        ),
        [],
        rules=rules,
    )
    assert res.zone_safety_status == SafetyStatus.HIGH_RISK
    assert "HEAT_HIGH_RISK_HEATWAVE" in res.matched_rule_ids
    assert "UV_HIGH_EXPOSURE" in res.matched_rule_ids
    assert "AQI_GOOD_BASELINE" not in res.matched_rule_ids
    assert any("ORS" in d for d in res.dietary_hydration_guidance)


def test_compound_smog_and_heatwave():
    rules = load_rules()
    res = evaluate_advisory(
        _aqi(180),
        WeatherObservation(
            temperature_c=36.0,
            apparent_temperature_c=37.5,
            relative_humidity_pct=40.0,
            precipitation_mm=0.0,
            uv_index=5.0,
        ),
        [],
        rules=rules,
    )
    assert res.zone_safety_status == SafetyStatus.HIGH_RISK
    assert "COMPOUND_SMOG_AND_HEAT" in res.matched_rule_ids
    assert "AQI_MODERATE_UNHEALTHY" in res.matched_rule_ids
    assert "HEAT_CAUTION_STRESS" in res.matched_rule_ids


def test_monsoon_waterlogging_and_humid_vector():
    rules = load_rules()
    res = evaluate_advisory(
        _aqi(45),
        WeatherObservation(
            temperature_c=29.0,
            apparent_temperature_c=33.0,
            relative_humidity_pct=85.0,
            precipitation_mm=6.0,
            uv_index=2.0,
        ),
        [],
        rules=rules,
    )
    assert res.zone_safety_status == SafetyStatus.CAUTION
    assert "MONSOON_WATERLOGGING_PRECIP" in res.matched_rule_ids
    assert "MONSOON_HUMID_VECTOR_RISK" in res.matched_rule_ids
    assert any("boiled" in d.lower() for d in res.dietary_hydration_guidance)


def test_geofence_override_on_good_ambient_aqi():
    rules = load_rules()
    weather = WeatherObservation(
        temperature_c=27.0,
        apparent_temperature_c=27.0,
        relative_humidity_pct=50.0,
        precipitation_mm=0.0,
        uv_index=3.0,
    )
    pm_zone = MatchedHazardZone(
        zone_id="ahd_demo_pm_corridor_01",
        name="PM Corridor",
        hazard_type="pm_corridor",
        severity=SafetyStatus.UNHEALTHY,
        is_synthetic_demo=True,
    )
    res = evaluate_advisory(_aqi(25), weather, [pm_zone], rules=rules)
    assert res.zone_safety_status == SafetyStatus.UNHEALTHY
    assert "GEOFENCE_PM_CORRIDOR" in res.matched_rule_ids
    assert "AQI_GOOD_BASELINE" not in res.matched_rule_ids
