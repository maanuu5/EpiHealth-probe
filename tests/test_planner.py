"""Deterministic unit and FastAPI endpoint tests for epihealth_probe.planner."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from epihealth_probe.alerts import SachetAlertClient
from epihealth_probe.api import create_app
from epihealth_probe.city_config import load_city_config
from epihealth_probe.clients import OpenAQClient, OpenMeteoClient
from epihealth_probe.planner.adapter import HourlyForecastClient
from epihealth_probe.planner.barriers import BarrierAggregator
from epihealth_probe.planner.config import PlannerThresholds, thresholds_for_city
from epihealth_probe.planner.day_night import build_daily_plan_steps, partition_hours
from epihealth_probe.planner.fallbacks import SALT_FLUID_CAVEAT, evaluate_fallback
from epihealth_probe.planner.models import (
    ActionCategory,
    BarrierEvent,
    BarrierReason,
    CoolingType,
    DataStatus,
    FallbackRequest,
    HazardLevel,
    HomeProfile,
    HourlyForecast,
    TimeBlock,
    WindowGuidance,
)
from epihealth_probe.service import AdvisoryService


def _make_day_hours(
    *,
    morning_t: float = 26.0,
    midday_t: float = 29.0,
    evening_t: float = 27.0,
    night_t: float = 23.0,
    morning_pm: float | None = 35.0,
    midday_pm: float | None = 40.0,
    evening_pm: float | None = 42.0,
    night_pm: float | None = 35.0,
    humidity: float = 45.0,
    include_day0_early_hot_bait: bool = False,
) -> list[HourlyForecast]:
    rows: list[HourlyForecast] = []
    for hr in range(24):
        if 0 <= hr <= 4:
            t = 45.0 if include_day0_early_hot_bait else night_t
            pm = night_pm
        elif 5 <= hr <= 10:
            t, pm = morning_t, morning_pm
        elif 11 <= hr <= 16:
            t, pm = midday_t, midday_pm
        elif 17 <= hr <= 20:
            t, pm = evening_t, evening_pm
        else:
            t, pm = night_t, night_pm
        rows.append(
            HourlyForecast(
                hour=hr,
                day_offset=0,
                temp_c=t,
                apparent_temp_c=t,
                humidity_pct=humidity,
                pm25_ugm3=pm,
                temp_status=DataStatus.MISSING if t is None else DataStatus.ESTIMATED,
                pm25_status=DataStatus.MISSING if pm is None else DataStatus.ESTIMATED,
            )
        )
    for hr in range(5):
        rows.append(
            HourlyForecast(
                hour=hr,
                day_offset=1,
                temp_c=night_t,
                apparent_temp_c=night_t,
                humidity_pct=humidity,
                pm25_ugm3=night_pm,
                temp_status=DataStatus.MISSING if night_t is None else DataStatus.ESTIMATED,
                pm25_status=DataStatus.MISSING if night_pm is None else DataStatus.ESTIMATED,
            )
        )
    return rows


def test_01_clean_cool_day_opens_windows_and_normal_outdoor():
    hours = _make_day_hours()
    steps, best_win = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    by_block = {s.block: s for s in steps}
    assert best_win is not None
    assert by_block[TimeBlock.MORNING].window_guidance == WindowGuidance.OPEN
    assert by_block[TimeBlock.MIDDAY].category == ActionCategory.NORMAL_OUTDOOR


def test_02_cool_day_poor_pm25_closes_windows():
    hours = _make_day_hours(morning_pm=105.0, midday_pm=130.0, evening_pm=115.0)
    steps, _ = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    by_block = {s.block: s for s in steps}
    assert by_block[TimeBlock.MIDDAY].category == ActionCategory.LIMIT_EXERTION_AIR
    assert by_block[TimeBlock.MIDDAY].window_guidance == WindowGuidance.CLOSE
    assert "N95" in by_block[TimeBlock.MIDDAY].action


def test_03_hot_day_clean_air_closes_midday_opens_morning_evening():
    hours = _make_day_hours(morning_t=30.0, midday_t=42.5, evening_t=32.0, midday_pm=35.0)
    steps, _ = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    by_block = {s.block: s for s in steps}
    assert by_block[TimeBlock.MIDDAY].category == ActionCategory.AVOID_MIDDAY_HEAT
    assert by_block[TimeBlock.MIDDAY].window_guidance == WindowGuidance.CLOSE
    assert by_block[TimeBlock.MORNING].window_guidance == WindowGuidance.OPEN


def test_04_heat_pm25_clash_resolves_without_contradictions():
    hours = _make_day_hours(
        morning_t=31.0,
        midday_t=42.5,
        evening_t=40.5,
        morning_pm=55.0,
        midday_pm=165.0,
        evening_pm=130.0,
    )
    steps, best_win = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    by_block = {s.block: s for s in steps}
    assert best_win == "05:00-07:00"
    assert by_block[TimeBlock.MIDDAY].category == ActionCategory.CONFLICT_HEAT_AND_AIR
    assert by_block[TimeBlock.MIDDAY].window_guidance == WindowGuidance.CLOSE
    assert by_block[TimeBlock.EVENING].category == ActionCategory.CONFLICT_HEAT_AND_AIR
    assert by_block[TimeBlock.EVENING].window_guidance == WindowGuidance.BRIEF_VENT_ONLY
    assert best_win in by_block[TimeBlock.MIDDAY].action


def test_05_cpcb_vs_who_threshold_profiles():
    ahd_cfg = load_city_config("ahmedabad")
    who_cfg = ahd_cfg.model_copy(update={"threshold_profile": "who"})

    hours = _make_day_hours(midday_pm=70.0)
    ahd_steps, _ = build_daily_plan_steps(hours, HomeProfile(), thresholds_for_city(ahd_cfg))
    who_steps, _ = build_daily_plan_steps(hours, HomeProfile(), thresholds_for_city(who_cfg))

    ahd_mid = next(s for s in ahd_steps if s.block == TimeBlock.MIDDAY)
    who_mid = next(s for s in who_steps if s.block == TimeBlock.MIDDAY)
    assert ahd_mid.air_level == HazardLevel.MODERATE
    assert who_mid.air_level == HazardLevel.HIGH


def test_06_amc_daily_max_vs_hourly_heat_separation():
    ahd_cfg = load_city_config("ahmedabad")
    thresholds = thresholds_for_city(ahd_cfg)
    # 40.5 C afternoon is <= AMC 41.0 WHITE daily max, yet HIGH under hourly_heat_bands
    hours = _make_day_hours(midday_t=40.5)
    steps, _ = build_daily_plan_steps(hours, HomeProfile(), thresholds)
    mid = next(s for s in steps if s.block == TimeBlock.MIDDAY)
    assert mid.heat_level == HazardLevel.HIGH
    assert mid.category == ActionCategory.AVOID_MIDDAY_HEAT


def test_07_midnight_rollover_excludes_day0_early_morning():
    hours = _make_day_hours(night_t=24.0, include_day0_early_hot_bait=True)
    grouped = partition_hours(hours)
    night_temps = [h.temp_c for h in grouped[TimeBlock.NIGHT]]
    assert len(night_temps) == 8  # day0 21..23 (3) + day1 0..4 (5)
    assert all(t == 24.0 for t in night_temps)


def test_08_missing_pm25_generates_heat_plan_with_note():
    hours = _make_day_hours(midday_t=42.0, morning_pm=None, midday_pm=None, evening_pm=None, night_pm=None)
    steps, _ = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    mid = next(s for s in steps if s.block == TimeBlock.MIDDAY)
    assert mid.air_level == HazardLevel.MISSING
    assert mid.category == ActionCategory.AVOID_MIDDAY_HEAT
    assert "air quality data is unavailable" in (mid.confidence_note or "").lower()


def test_09_missing_temp_generates_air_plan_with_note():
    hours = [
        HourlyForecast(
            hour=h.hour,
            day_offset=h.day_offset,
            temp_c=None,
            apparent_temp_c=None,
            pm25_ugm3=110.0,
            temp_status=DataStatus.MISSING,
            pm25_status=DataStatus.ESTIMATED,
        )
        for h in _make_day_hours()
    ]
    steps, _ = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    mid = next(s for s in steps if s.block == TimeBlock.MIDDAY)
    assert mid.heat_level == HazardLevel.MISSING
    assert mid.category == ActionCategory.LIMIT_EXERTION_AIR
    assert "temperature data is unavailable" in (mid.confidence_note or "").lower()


def test_10_missing_both_temp_and_pm25_does_not_crash():
    hours = [
        HourlyForecast(
            hour=h.hour,
            day_offset=h.day_offset,
            temp_c=None,
            apparent_temp_c=None,
            pm25_ugm3=None,
            temp_status=DataStatus.MISSING,
            pm25_status=DataStatus.MISSING,
        )
        for h in _make_day_hours()
    ]
    steps, best_win = build_daily_plan_steps(hours, HomeProfile(), PlannerThresholds())
    assert len(steps) == 4
    assert best_win is None
    assert steps[0].window_guidance == WindowGuidance.BRIEF_VENT_ONLY


def _mock_live_service_and_forecast(
    *,
    openaq_sensors: list[dict],
    openaq_latest: list[dict],
    hourly_hours_ok: bool = False,
):
    now = datetime.now(timezone.utc)
    fresh_ts = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    aq_times = [(now - timedelta(hours=23 - i)).strftime("%Y-%m-%dT%H:00") for i in range(25)]
    f_times = [
        (now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00")
        for i in range(48)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.openaq.org/v3/locations?" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 910,
                            "name": "Navrangpura Test",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.0369, "longitude": 72.5542},
                            "distance": 200.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": openaq_sensors,
                        }
                    ]
                },
            )
        if "/v3/locations/910/latest" in url:
            for item in openaq_latest:
                item["datetime"] = {"utc": fresh_ts}
            return httpx.Response(200, json={"results": openaq_latest})
        if "/hours" in url:
            if not hourly_hours_ok:
                return httpx.Response(200, json={"results": []})
            rows = []
            for i in range(20):
                t_from = (now - timedelta(hours=20 - i)).isoformat().replace("+00:00", "Z")
                t_to = (now - timedelta(hours=19 - i)).isoformat().replace("+00:00", "Z")
                rows.append(
                    {
                        "value": 62.0,
                        "parameter": {"units": "ug/m3"},
                        "period": {"datetimeFrom": {"utc": t_from}, "datetimeTo": {"utc": t_to}},
                    }
                )
            return httpx.Response(200, json={"results": rows})
        if "air-quality-api.open-meteo.com" in url and "forecast_days=2" in url:
            return httpx.Response(
                200,
                json={"hourly": {"time": f_times, "pm2_5": [45.0] * 48}},
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {"time": aq_times[23], "uv_index": 3.0, "us_aqi": 110, "european_aqi": 55},
                    "hourly": {
                        "time": aq_times,
                        "pm2_5": [45.0] * 25,
                        "pm10": [85.0] * 25,
                        "nitrogen_dioxide": [30.0] * 25,
                        "sulphur_dioxide": [12.0] * 25,
                        "carbon_monoxide": [900.0] * 25,
                        "ozone": [42.0] * 25,
                    },
                },
            )
        if "api.open-meteo.com" in url and "forecast_days=2" in url:
            return httpx.Response(
                200,
                json={
                    "hourly": {
                        "time": f_times,
                        "temperature_2m": [32.0] * 48,
                        "apparent_temperature": [33.0] * 48,
                        "relative_humidity_2m": [40.0] * 48,
                    }
                },
            )
        if "api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 31.0,
                        "relative_humidity_2m": 40.0,
                        "apparent_temperature": 31.5,
                        "precipitation": 0.0,
                        "weather_code": 1,
                    },
                    "daily": {"temperature_2m_max": [36.0]},
                },
            )
        if "sachet.ndma.gov.in" in url:
            return httpx.Response(
                200,
                text='<dl><dd><a href="https://sachet.example/1">Heat alert for Ahmedabad district.</a></dd></dl>',
            )
        if "cap-sources.s3.amazonaws.com" in url:
            return httpx.Response(200, text="<rss version='2.0'><channel></channel></rss>")
        raise AssertionError(f"Unexpected URL: {url}")

    hc = httpx.Client(transport=httpx.MockTransport(handler))
    service = AdvisoryService(
        openaq_client=OpenAQClient(
            api_key="test-key", http_client=hc, sleep_fn=lambda _: None, enable_hours=hourly_hours_ok
        ),
        open_meteo_client=OpenMeteoClient(http_client=hc),
        sachet_client=SachetAlertClient(http_client=hc),
    )
    forecast_client = HourlyForecastClient(http_client=hc)
    return hc, service, forecast_client


def test_11_hybrid_transparency_passthrough(tmp_path):
    hc, service, f_client = _mock_live_service_and_forecast(
        openaq_sensors=[
            {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
            {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
        ],
        openaq_latest=[
            {"sensorsId": 1, "value": 88.0},
            {"sensorsId": 2, "value": 160.0},
        ],
    )
    with hc:
        app = create_app(
            service=service,
            forecast_client=f_client,
            barrier_aggregator=BarrierAggregator(storage_path=tmp_path / "b.jsonl"),
        )
        client = TestClient(app)
        res = client.post("/api/v1/plan", json={"city_id": "ahmedabad"})

    assert res.status_code == 200
    st = res.json()["status"]
    assert st["is_hybrid"] is True
    assert st["air_assessment_label"] == "Provisional Hybrid"
    assert st["pollutant_sources"]["pm25"] == "Ground"
    assert st["pollutant_sources"]["no2"] == "Modeled"


def test_12_cpcb_averaging_and_withheld_note_passthrough(tmp_path):
    hc, service, f_client = _mock_live_service_and_forecast(
        openaq_sensors=[
            {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
            {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
        ],
        openaq_latest=[
            {"sensorsId": 1, "value": 88.0},
            {"sensorsId": 2, "value": 160.0},
        ],
    )
    with hc:
        app = create_app(
            service=service,
            forecast_client=f_client,
            barrier_aggregator=BarrierAggregator(storage_path=tmp_path / "b.jsonl"),
        )
        client = TestClient(app)
        live_st = client.post("/api/v1/plan", json={"city_id": "ahmedabad"}).json()["status"]
        p_body = client.post(
            "/api/v1/plan?scenario=missing_air_partial",
            json={"city_id": "ahmedabad"},
        ).json()

    assert live_st["averaging_periods"]["co"] == "8h_rolling_max"
    assert live_st["averaging_periods"]["no2"] == "24h_mean"
    assert p_body["status"]["overall_aqi"] is None
    assert p_body["status"]["sub_indices"]["pm25"] > 0
    assert p_body["status"]["sub_indices"]["pm10"] > 0
    assert "at least 3 pollutants" in p_body["status"]["aqi_status_note"]


def test_13_existing_advisory_alerts_and_dietary_passthrough(tmp_path):
    hc, service, f_client = _mock_live_service_and_forecast(
        openaq_sensors=[
            {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
            {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
        ],
        openaq_latest=[
            {"sensorsId": 1, "value": 88.0},
            {"sensorsId": 2, "value": 160.0},
        ],
    )
    with hc:
        app = create_app(
            service=service,
            forecast_client=f_client,
            barrier_aggregator=BarrierAggregator(storage_path=tmp_path / "b.jsonl"),
        )
        body = TestClient(app).post("/api/v1/plan", json={"city_id": "ahmedabad"}).json()

    assert body["official_alerts"]["status"] == "ACTIVE_ALERTS"
    assert len(body["dietary_hydration_guidance"]) >= 1


def test_14_night_plan_top_floor_metal_roof_estimate_label():
    hours = _make_day_hours(night_t=30.0)
    home = HomeProfile(top_floor=True, metal_roof=True, cooling=CoolingType.FAN)
    steps, _ = build_daily_plan_steps(hours, home, PlannerThresholds())
    night = next(s for s in steps if s.block == TimeBlock.NIGHT)
    assert "34.5 C" in night.action
    assert "estimate" in (night.confidence_note or "").lower()
    assert "no room sensor" in (night.confidence_note or "").lower()
    assert "lower floor" in night.action.lower()


def test_15_night_plan_40c_or_above_warns_against_fan_only():
    hours = _make_day_hours(night_t=36.0)
    home = HomeProfile(top_floor=True, metal_roof=True, cooling=CoolingType.FAN)
    steps, _ = build_daily_plan_steps(hours, home, PlannerThresholds())
    night = next(s for s in steps if s.block == TimeBlock.NIGHT)
    assert night.category == ActionCategory.NIGHT_EXTREME_HEAT
    assert night.heat_level == HazardLevel.EXTREME
    assert "do not rely on an electric fan alone" in night.action.lower()


def test_16_night_plan_evaporative_cooler_high_humidity_warns():
    hours = _make_day_hours(night_t=30.0, humidity=72.0)
    home = HomeProfile(cooling=CoolingType.EVAPORATIVE_COOLER)
    steps, _ = build_daily_plan_steps(hours, home, PlannerThresholds())
    night = next(s for s in steps if s.block == TimeBlock.NIGHT)
    assert "humidity" in night.action.lower()
    assert "muggy" in night.action.lower()


def test_17_night_plan_frequent_power_cuts_populates_action():
    hours = _make_day_hours(night_t=31.0)
    home = HomeProfile(frequent_power_cuts=True)
    steps, _ = build_daily_plan_steps(hours, home, PlannerThresholds())
    night = next(s for s in steps if s.block == TimeBlock.NIGHT)
    assert night.power_cut_action is not None
    assert "wet cloth" in night.power_cut_action.lower()


def test_18_fallback_exhaustive_all_pairs():
    for cat in ActionCategory:
        for reason in BarrierReason:
            out = evaluate_fallback(
                FallbackRequest(
                    step_id="step_test",
                    category=cat,
                    heat_level=HazardLevel.HIGH,
                    air_level=HazardLevel.MODERATE,
                    reason=reason,
                    best_window_hours=[6, 7],
                )
            )
            assert out.next_best_action.strip()
            assert out.explanation.strip()


def test_19_fallback_fluid_salt_restriction_caveat():
    out = evaluate_fallback(
        FallbackRequest(
            step_id="step_midday",
            category=ActionCategory.AVOID_MIDDAY_HEAT,
            heat_level=HazardLevel.HIGH,
            air_level=HazardLevel.LOW,
            reason=BarrierReason.NO_WATER,
            best_window_hours=[6, 7],
        )
    )
    assert "ORS" in out.next_best_action or "salted" in out.next_best_action.lower()
    assert SALT_FLUID_CAVEAT in out.next_best_action

    mild_work = evaluate_fallback(
        FallbackRequest(
            step_id="step_morning",
            category=ActionCategory.NORMAL_OUTDOOR,
            heat_level=HazardLevel.LOW,
            air_level=HazardLevel.LOW,
            reason=BarrierReason.WORK,
        )
    )
    assert mild_work.safe_option_available is True
    assert "risks are currently low" in mild_work.next_best_action.lower()


def test_20_fallback_hard_safety_floors():
    day_floor = evaluate_fallback(
        FallbackRequest(
            step_id="step_midday",
            category=ActionCategory.CONFLICT_HEAT_AND_AIR,
            heat_level=HazardLevel.EXTREME,
            air_level=HazardLevel.HIGH,
            reason=BarrierReason.WORK,
        )
    )
    assert day_floor.safe_option_available is False
    assert day_floor.show_danger_signs is True
    assert len(day_floor.danger_signs) >= 2

    night_floor = evaluate_fallback(
        FallbackRequest(
            step_id="step_night",
            category=ActionCategory.NIGHT_EXTREME_HEAT,
            heat_level=HazardLevel.EXTREME,
            air_level=HazardLevel.LOW,
            reason=BarrierReason.NO_POWER,
        )
    )
    assert night_floor.safe_option_available is False
    assert night_floor.show_danger_signs is True
    assert "emergency" in " ".join(night_floor.danger_signs).lower()


def test_21_optional_gps_on_plan_surfaces_35km_coverage_guard(tmp_path):
    hc, service, f_client = _mock_live_service_and_forecast(
        openaq_sensors=[
            {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
            {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
            {"id": 3, "parameter": {"name": "no2", "units": "ug/m3"}},
        ],
        openaq_latest=[
            {"sensorsId": 1, "value": 60.0},
            {"sensorsId": 2, "value": 110.0},
            {"sensorsId": 3, "value": 25.0},
        ],
    )
    with hc:
        app = create_app(
            service=service,
            forecast_client=f_client,
            barrier_aggregator=BarrierAggregator(storage_path=tmp_path / "b.jsonl"),
        )
        client = TestClient(app)
        res = client.post(
            "/api/v1/plan",
            json={"city_id": "ahmedabad", "lat": 28.6139, "lon": 77.2090},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["status"]["coverage_note"] is not None
    assert "coverage radius" in body["status"]["coverage_note"].lower()


def test_22_barrier_privacy_rejects_pii_and_gps(tmp_path):
    agg = BarrierAggregator(storage_path=tmp_path / "barriers.jsonl")
    client = TestClient(create_app(barrier_aggregator=agg))
    for bad_payload in [
        {"area_id": "navrangpura", "reason": "work", "date_iso": "2026-12-29", "consented": True, "lat": 23.0},
        {"area_id": "navrangpura", "reason": "work", "date_iso": "2026-12-29", "consented": True, "user_id": "u1"},
    ]:
        r = client.post("/api/v1/barriers", json=bad_payload)
        assert r.status_code == 422


def test_23_barrier_consent_k_anonymity_and_window_days(tmp_path):
    agg = BarrierAggregator(storage_path=tmp_path / "barriers.jsonl")
    client = TestClient(create_app(barrier_aggregator=agg))

    # consented=False never stored
    r_no = client.post(
        "/api/v1/barriers",
        json={"area_id": "navrangpura", "reason": "work", "date_iso": "2026-12-29", "consented": False},
    )
    assert r_no.status_code == 200
    assert r_no.json()["recorded"] is False

    for _ in range(3):
        agg.record(BarrierEvent(area_id="bopal", reason=BarrierReason.NO_SHADE, date_iso="2026-12-28", consented=True))
    for _ in range(5):
        agg.record(BarrierEvent(area_id="navrangpura", reason=BarrierReason.WORK, date_iso="2026-12-28", consented=True))
    for _ in range(2):
        agg.record(BarrierEvent(area_id="old_zone", reason=BarrierReason.COST, date_iso="2026-12-01", consented=True))

    summary = agg.summarize(window_days=7, reference_date="2026-12-29", min_group_size=5)
    assert summary.suppressed_group_count == 1
    assert len(summary.groups) == 1
    assert summary.groups[0].area_id == "navrangpura"
    assert summary.groups[0].count == 5


def test_24_fastapi_planner_endpoints_smoke(tmp_path):
    hc, service, f_client = _mock_live_service_and_forecast(
        openaq_sensors=[{"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}}],
        openaq_latest=[{"sensorsId": 1, "value": 55.0}],
    )
    with hc:
        app = create_app(
            service=service,
            forecast_client=f_client,
            barrier_aggregator=BarrierAggregator(storage_path=tmp_path / "b.jsonl"),
        )
        client = TestClient(app)

        cities_res = client.get("/api/v1/cities")
        assert cities_res.status_code == 200
        assert any(c["city_id"] == "ahmedabad" for c in cities_res.json()["cities"])

        clash_res = client.post(
            "/api/v1/plan?scenario=heat_smog_clash",
            json={"city_id": "ahmedabad", "home_profile": {"frequent_power_cuts": True}},
        )
        assert clash_res.status_code == 200
        clash = clash_res.json()
        assert clash["status"]["is_demo_scenario"] is True
        assert len(clash["steps"]) == 4

        fb_res = client.post(
            "/api/v1/plan/fallback",
            json={
                "step_id": "step_midday",
                "category": "conflict_heat_and_air",
                "heat_level": "extreme",
                "air_level": "high",
                "reason": "work",
            },
        )
        assert fb_res.status_code == 200
        assert fb_res.json()["safe_option_available"] is False

        b_res = client.post(
            "/api/v1/barriers",
            json={"area_id": "navrangpura", "reason": "work", "date_iso": "2026-12-29", "consented": True},
        )
        assert b_res.status_code == 200
        assert b_res.json() == {"recorded": True}

        s_res = client.get("/api/v1/barriers/summary?window_days=7&min_group_size=5")
        assert s_res.status_code == 200
        assert "suppressed_group_count" in s_res.json()
