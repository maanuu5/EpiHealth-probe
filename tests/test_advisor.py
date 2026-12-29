"""Unit tests for deterministic rule-based health, HAP heat alert, and dietary advisor."""

from epihealth_probe.advisor import (
    evaluate_advisory,
    evaluate_heat_action_plan,
    load_rules,
)
from epihealth_probe.city_config import load_city_config
from epihealth_probe.models import (
    CPCBAQIResult,
    HAPAlertLevel,
    MatchedHazardZone,
    OfficialAlertItem,
    OfficialAlertStatus,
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


def test_cofiring_aqi_and_geofence_deduplicates_dietary_guidance():
    rules = load_rules()
    weather = WeatherObservation(
        temperature_c=28.0,
        apparent_temperature_c=26.0,
        relative_humidity_pct=30.0,
        precipitation_mm=0.0,
        uv_index=2.0,
    )
    pm_zone = MatchedHazardZone(
        zone_id="ahd_demo_pm_corridor_01",
        name="PM Corridor",
        hazard_type="pm_corridor",
        severity=SafetyStatus.UNHEALTHY,
        is_synthetic_demo=True,
    )
    res = evaluate_advisory(_aqi(120), weather, [pm_zone], rules=rules)
    assert "AQI_MODERATE_UNHEALTHY" in res.matched_rule_ids
    assert "GEOFENCE_PM_CORRIDOR" in res.matched_rule_ids
    amla_lines = [d for d in res.dietary_hydration_guidance if "amla" in d.lower()]
    assert len(amla_lines) == 1


def test_ahmedabad_hap_continuous_boundaries():
    city_cfg = load_city_config("ahmedabad")
    cases = [
        (41.0, HAPAlertLevel.WHITE, SafetyStatus.SAFE),
        (41.05, HAPAlertLevel.YELLOW, SafetyStatus.CAUTION),
        (43.0, HAPAlertLevel.YELLOW, SafetyStatus.CAUTION),
        (43.05, HAPAlertLevel.ORANGE, SafetyStatus.UNHEALTHY),
        (44.9, HAPAlertLevel.ORANGE, SafetyStatus.UNHEALTHY),
        (45.0, HAPAlertLevel.RED, SafetyStatus.HIGH_RISK),
    ]
    for max_t, expected_level, expected_sev in cases:
        hap, _ = evaluate_heat_action_plan(
            WeatherObservation(temperature_c=38.0, daily_max_temperature_c=max_t),
            city_cfg,
        )
        assert hap.level == expected_level
        assert hap.severity == expected_sev


def test_hap_and_official_alert_integration():
    rules = load_rules()
    city_cfg = load_city_config("ahmedabad")
    weather = WeatherObservation(
        temperature_c=42.0,
        apparent_temperature_c=42.5,
        daily_max_temperature_c=45.2,
        relative_humidity_pct=25.0,
        precipitation_mm=0.0,
        uv_index=7.0,
    )
    hap, hap_cfg = evaluate_heat_action_plan(weather, city_cfg)
    assert hap.level == HAPAlertLevel.RED

    official = OfficialAlertStatus(
        source="NDMA SACHET / IMD CAP RSS",
        feed_url="https://example.com/rss.xml",
        status="ACTIVE_ALERTS",
        alerts=[
            OfficialAlertItem(
                identifier="imd-1",
                headline="Heatwave Orange Alert for Ahmedabad district",
            )
        ],
    )
    res = evaluate_advisory(
        _aqi(40),
        weather,
        [],
        rules=rules,
        heat_alert=hap,
        heat_level_cfg=hap_cfg,
        official_alerts=official,
    )
    assert res.zone_safety_status == SafetyStatus.HIGH_RISK
    assert "HAP_RED" in res.matched_rule_ids
    assert "OFFICIAL_CAP_ALERT" in res.matched_rule_ids
    # HEAT_HIGH_RISK_HEATWAVE and HAP_RED share heat_electrolytes topic -> deduplicated to 1 line
    ors_lines = [d for d in res.dietary_hydration_guidance if "ors" in d.lower()]
    assert len(ors_lines) == 1


def test_insufficient_cpcb_pollutants_reports_sub_indices_notice():
    from epihealth_probe.cpcb_aqi import calculate_cpcb_aqi
    from epihealth_probe.models import PollutantInputs

    partial_cpcb = calculate_cpcb_aqi(PollutantInputs(pm25=65.0, pm10=120.0))
    assert partial_cpcb.overall_aqi is None
    assert len(partial_cpcb.sub_indices) == 2

    res = evaluate_advisory(
        partial_cpcb,
        WeatherObservation(temperature_c=26.0, apparent_temperature_c=26.0),
        [],
        rules=load_rules(),
    )
    assert any("cannot be calculated" in p.lower() for p in res.precautions)


def test_heat_island_rule_skips_ors_on_mild_day_and_includes_caveat_when_warm():
    rules = load_rules()
    heat_zone = MatchedHazardZone(
        zone_id="ahd_demo_heat_island_02",
        name="Heat Island Zone",
        hazard_type="heat_island",
        severity=SafetyStatus.CAUTION,
        is_synthetic_demo=True,
    )

    mild = evaluate_advisory(
        _aqi(40),
        WeatherObservation(temperature_c=26.0, apparent_temperature_c=26.0),
        [heat_zone],
        rules=rules,
    )
    assert "GEOFENCE_HEAT_ISLAND" not in mild.matched_rule_ids
    assert not any("ORS" in d for d in mild.dietary_hydration_guidance)

    warm = evaluate_advisory(
        _aqi(40),
        WeatherObservation(temperature_c=33.0, apparent_temperature_c=34.0),
        [heat_zone],
        rules=rules,
    )
    assert "GEOFENCE_HEAT_ISLAND" in warm.matched_rule_ids
    assert any("ORS" in d and "salt restrictions" in d for d in warm.dietary_hydration_guidance)
