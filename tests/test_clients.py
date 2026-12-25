"""Unit tests for OpenAQ v3 + Open-Meteo clients and mocked fallback behavior."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from epihealth_probe.clients import (
    OpenAQClient,
    OpenMeteoClient,
    resolve_environmental_data,
)
from epihealth_probe.models import DataSourceType, FreshnessStatus

NOW = datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc)


def _open_meteo_aq_payload(co_ug_m3: float = 1200.0) -> dict:
    # 24 past hours + 1 forecast hour
    times = [
        (NOW - timedelta(hours=23 - i)).strftime("%Y-%m-%dT%H:00")
        for i in range(25)
    ]
    current_time = times[23]
    return {
        "current": {
            "time": current_time,
            "pm2_5": 80.0,
            "pm10": 140.0,
            "nitrogen_dioxide": 42.0,
            "sulphur_dioxide": 15.0,
            "carbon_monoxide": co_ug_m3,
            "ozone": 60.0,
            "uv_index": 4.2,
            "us_aqi": 162,
            "european_aqi": 78,
        },
        "hourly": {
            "time": times,
            "pm2_5": [70.0] * 25,
            "pm10": [130.0] * 25,
            "nitrogen_dioxide": [40.0] * 25,
            "sulphur_dioxide": [12.0] * 25,
            "carbon_monoxide": [co_ug_m3] * 25,
            "ozone": [55.0] * 25,
            "uv_index": [4.0] * 25,
        },
    }


def _open_meteo_weather_payload() -> dict:
    return {
        "current": {
            "temperature_2m": 28.5,
            "relative_humidity_2m": 42.0,
            "apparent_temperature": 27.8,
            "precipitation": 0.0,
            "weather_code": 1,
        }
    }


def _make_mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_missing_openaq_key_falls_back_to_open_meteo():
    def handler(request: httpx.Request) -> httpx.Response:
        if "air-quality-api.open-meteo.com" in str(request.url):
            return httpx.Response(200, json=_open_meteo_aq_payload(co_ug_m3=1500.0))
        if "api.open-meteo.com" in str(request.url):
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL called without API key: {request.url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        pollutants, is_prov, weather, prov, stations = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert prov.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    assert prov.fallback_reason == "OPENAQ_API_KEY unset"
    assert is_prov is True
    assert stations == []
    assert pollutants.pm25 == pytest.approx(70.0)
    # 1500 ug/m3 -> 1.5 mg/m3
    assert pollutants.co == pytest.approx(1.5)
    assert weather.uv_index == pytest.approx(4.2)
    assert prov.open_meteo_us_aqi == 162


def test_empty_openaq_stations_falls_back():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.openaq.org/v3/locations" in url:
            return httpx.Response(200, json={"results": []})
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        _, _, _, prov, stations = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert stations == []
    assert prov.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    assert "No OpenAQ stations" in (prov.fallback_reason or "")


def test_stale_openaq_readings_fall_back_to_open_meteo():
    stale_ts = (NOW - timedelta(hours=14)).isoformat().replace("+00:00", "Z")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 101,
                            "name": "Stale Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.03, "longitude": 72.55},
                            "distance": 1200.0,
                            "datetimeLast": {"utc": stale_ts},
                            "sensors": [
                                {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
                                {"id": 3, "parameter": {"name": "no2", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/101/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 1, "value": 99.0, "datetime": {"utc": stale_ts}},
                        {"sensorsId": 2, "value": 150.0, "datetime": {"utc": stale_ts}},
                        {"sensorsId": 3, "value": 45.0, "datetime": {"utc": stale_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        pollutants, _, _, prov, stations = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert len(stations) == 1
    assert stations[0].freshness == FreshnessStatus.STALE
    assert prov.openaq_stations_stale == 1
    assert prov.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    assert "No FRESH" in (prov.fallback_reason or "")
    assert pollutants.pm25 == pytest.approx(70.0)


def test_openaq_429_and_500_retry_and_fallback():
    calls = {"locations": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.openaq.org/v3/locations" in url:
            calls["locations"] += 1
            if calls["locations"] == 1:
                return httpx.Response(429, headers={"Retry-After": "1"})
            return httpx.Response(503)
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=sleeps.append)
        om = OpenMeteoClient(http_client=http_client)
        _, _, _, prov, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert calls["locations"] == 3  # initial + 2 retries
    assert len(sleeps) == 2
    assert prov.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    assert "HTTP 503" in (prov.fallback_reason or "")


def test_fresh_openaq_ground_used_when_min_criteria_met():
    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 202,
                            "name": "Fresh Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.035, "longitude": 72.553},
                            "distance": 450.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 10, "parameter": {"name": "pm25", "units": "µg/m³"}},
                                {"id": 11, "parameter": {"name": "no2", "units": "µg/m³"}},
                                {"id": 12, "parameter": {"name": "co", "units": "µg/m³"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/202/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 10, "value": 85.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 11, "value": 52.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 12, "value": 1800.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        pollutants, is_prov, _, prov, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert prov.air_quality_source == DataSourceType.OPENAQ_GROUND
    assert prov.fallback_reason is None
    assert is_prov is True
    assert pollutants.pm25 == pytest.approx(85.0)
    assert pollutants.no2 == pytest.approx(52.0)
    assert pollutants.co == pytest.approx(1.8)


def test_damped_idw_and_median_multi_station_aggregation():
    from epihealth_probe.clients import aggregate_fresh_openaq_pollutants
    from epihealth_probe.models import OpenAQStationSummary, SensorReading

    # Station 1 at ~0 km (at target), value=30; Station 2 at ~1.11 km north, value=90
    s1 = OpenAQStationSummary(
        location_id=1,
        name="Very Close Station",
        latitude=23.0000,
        longitude=72.5000,
        readings=[
            SensorReading(
                sensor_id=11,
                parameter="pm25",
                unit="ug/m3",
                value=30.0,
                freshness=FreshnessStatus.FRESH,
            )
        ],
    )
    s2 = OpenAQStationSummary(
        location_id=2,
        name="Nearby Station",
        latitude=23.0100,  # ~1.1119 km
        longitude=72.5000,
        readings=[
            SensorReading(
                sensor_id=21,
                parameter="pm25",
                unit="ug/m3",
                value=90.0,
                freshness=FreshnessStatus.FRESH,
            )
        ],
    )
    s3 = OpenAQStationSummary(
        location_id=3,
        name="Third Station",
        latitude=23.0200,
        longitude=72.5000,
        readings=[
            SensorReading(
                sensor_id=31,
                parameter="pm25",
                unit="ug/m3",
                value=120.0,
                freshness=FreshnessStatus.FRESH,
            )
        ],
    )

    idw_res, idw_meta = aggregate_fresh_openaq_pollutants(
        [s1, s2], target_lat=23.0000, target_lon=72.5000, method="idw", idw_min_distance_km=1.0
    )
    # w1 = 1 / (0 + 1) = 1.0, w2 = 1 / (1.1119 + 1) ~= 0.4735 -> ~49.28 (not 30.0!)
    assert 48.0 < (idw_res.pm25 or 0.0) < 52.0
    assert idw_meta["stations_used_count"] == 2
    assert idw_meta["aggregation_method"] == "idw_latest"

    med_res, med_meta = aggregate_fresh_openaq_pollutants(
        [s1, s2, s3], target_lat=23.0000, target_lon=72.5000, method="median"
    )
    assert med_res.pm25 == pytest.approx(90.0)
    assert med_meta["aggregation_method"] == "median_latest"


def test_openaq_hours_24h_and_rate_limit_fallback():
    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    hourly_rows = [{"value": 75.0, "parameter": {"units": "ug/m3"}} for _ in range(18)]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 301,
                            "name": "Ref Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.03, "longitude": 72.55},
                            "distance": 500.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 501, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 502, "parameter": {"name": "no2", "units": "ug/m3"}},
                                {"id": 503, "parameter": {"name": "so2", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/301/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 501, "value": 40.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 502, "value": 25.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 503, "value": 10.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "/v3/sensors/501/hours" in url:
            return httpx.Response(200, json={"results": hourly_rows})
        if "/v3/sensors/502/hours" in url or "/v3/sensors/503/hours" in url:
            return httpx.Response(200, json={"results": hourly_rows})
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(
            api_key="test-key", http_client=http_client, sleep_fn=lambda _: None, enable_hours=True
        )
        om = OpenMeteoClient(http_client=http_client)
        pollutants, is_prov, _, prov, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert prov.air_quality_source == DataSourceType.OPENAQ_GROUND
    assert prov.aggregation_method == "idw_24h"
    assert prov.hours_endpoints_queried == 3
    assert is_prov is False  # >= 16 hourly buckets across used sensors
    assert pollutants.pm25 == pytest.approx(75.0)

    # Now simulate HTTP 429 on /hours -> falls back gracefully to fresh /latest (provisional)
    def handler_429(request: httpx.Request) -> httpx.Response:
        if "/hours" in str(request.url):
            return httpx.Response(429)
        return handler(request)

    with _make_mock_client(handler_429) as http_client:
        oaq = OpenAQClient(
            api_key="test-key", http_client=http_client, sleep_fn=lambda _: None, enable_hours=True
        )
        om = OpenMeteoClient(http_client=http_client)
        pollutants_rl, is_prov_rl, _, prov_rl, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert prov_rl.air_quality_source == DataSourceType.OPENAQ_GROUND
    assert prov_rl.aggregation_method == "idw_latest"
    assert is_prov_rl is True
    assert pollutants_rl.pm25 == pytest.approx(40.0)


def test_city_pool_cache_avoids_repeat_openaq_calls():
    from epihealth_probe.cache import TTLCache
    from epihealth_probe.city_config import load_city_config

    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    openaq_location_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal openaq_location_calls
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            openaq_location_calls += 1
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 401,
                            "name": "Navrangpura St",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.0369, "longitude": 72.5542},
                            "distance": 100.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 601, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 602, "parameter": {"name": "pm10", "units": "ug/m3"}},
                                {"id": 603, "parameter": {"name": "no2", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/401/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 601, "value": 55.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 602, "value": 110.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 603, "value": 30.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    city_cfg = load_city_config("ahmedabad")
    pool_cache = TTLCache(default_ttl_seconds=900)

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        _, _, _, prov1, _ = resolve_environmental_data(
            23.0369,
            72.5542,
            openaq_client=oaq,
            open_meteo_client=om,
            city_config=city_cfg,
            city_pool_cache=pool_cache,
            now_utc=NOW,
        )
        _, _, _, prov2, _ = resolve_environmental_data(
            23.0225,
            72.5714,
            openaq_client=oaq,
            open_meteo_client=om,
            city_config=city_cfg,
            city_pool_cache=pool_cache,
            now_utc=NOW,
        )

    assert openaq_location_calls == 1
    assert prov1.city_pool_cache_hit is False
    assert prov2.city_pool_cache_hit is True


def test_outside_city_coverage_radius_never_reuses_city_pool_cache():
    from epihealth_probe.cache import TTLCache
    from epihealth_probe.city_config import load_city_config

    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    openaq_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal openaq_calls
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            openaq_calls += 1
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 401,
                            "name": "Navrangpura St",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.0369, "longitude": 72.5542},
                            "distance": 100.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 601, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 602, "parameter": {"name": "pm10", "units": "ug/m3"}},
                                {"id": 603, "parameter": {"name": "no2", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/401/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 601, "value": 99.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 602, "value": 180.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 603, "value": 45.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    city_cfg = load_city_config("ahmedabad")
    pool_cache = TTLCache(default_ttl_seconds=900)

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(api_key="test-key", http_client=http_client, sleep_fn=lambda _: None)
        om = OpenMeteoClient(http_client=http_client)
        # Warm Ahmedabad city pool cache
        _, _, _, prov_ahd, _ = resolve_environmental_data(
            23.0369,
            72.5542,
            openaq_client=oaq,
            open_meteo_client=om,
            city_config=city_cfg,
            city_pool_cache=pool_cache,
            now_utc=NOW,
        )
        assert prov_ahd.air_quality_source == DataSourceType.OPENAQ_GROUND

        # Query New Delhi (~776 km away) against city=ahmedabad -> must NOT reuse Ahmedabad pool!
        poll_out, is_prov_out, _, prov_out, stations_out = resolve_environmental_data(
            28.6139,
            77.2090,
            openaq_client=oaq,
            open_meteo_client=om,
            city_config=city_cfg,
            city_pool_cache=pool_cache,
            now_utc=NOW,
        )

    assert openaq_calls == 1
    assert prov_out.outside_city_coverage is True
    assert (prov_out.distance_from_city_center_km or 0.0) > 700.0
    assert prov_out.city_pool_cache_hit is False
    assert prov_out.stations_used_count == 0
    assert stations_out == []
    assert prov_out.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    assert is_prov_out is True
    assert poll_out.pm25 == pytest.approx(70.0)  # Open-Meteo local AQ, NOT Ahmedabad's 99.0!


def test_pollutant_specific_24h_vs_8h_averaging_and_chronological_sort():
    """Verify PM/NO2/SO2 use 24h mean while CO/O3 use 8h rolling max over sorted hours."""
    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    # Build 24 chronological hours for CO: first 16 hours low (500 ug/m3), last 8 hours high (2500 ug/m3).
    # Then reverse the list to verify OpenAQClient sorts chronologically before 8h rolling max.
    co_rows_chronological = []
    pm25_rows = []
    no2_rows = []
    for i in range(24):
        t_from = (NOW - timedelta(hours=24 - i)).isoformat().replace("+00:00", "Z")
        t_to = (NOW - timedelta(hours=23 - i)).isoformat().replace("+00:00", "Z")
        period = {"datetimeFrom": {"utc": t_from}, "datetimeTo": {"utc": t_to}}
        co_val = 500.0 if i < 16 else 2500.0
        co_rows_chronological.append(
            {"value": co_val, "parameter": {"units": "ug/m3"}, "period": period}
        )
        pm25_rows.append(
            {"value": 60.0, "parameter": {"units": "ug/m3"}, "period": period}
        )
        no2_rows.append(
            {"value": 40.0, "parameter": {"units": "ug/m3"}, "period": period}
        )

    co_rows_reversed = list(reversed(co_rows_chronological))

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 901,
                            "name": "Chrono Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.03, "longitude": 72.55},
                            "distance": 300.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 911, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 912, "parameter": {"name": "no2", "units": "ug/m3"}},
                                {"id": 913, "parameter": {"name": "co", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/901/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 911, "value": 40.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 912, "value": 20.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 913, "value": 1000.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "/v3/sensors/911/hours" in url:
            return httpx.Response(200, json={"results": pm25_rows})
        if "/v3/sensors/912/hours" in url:
            return httpx.Response(200, json={"results": no2_rows})
        if "/v3/sensors/913/hours" in url:
            return httpx.Response(200, json={"results": co_rows_reversed})
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload())
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(
            api_key="test-key", http_client=http_client, sleep_fn=lambda _: None, enable_hours=True
        )
        om = OpenMeteoClient(http_client=http_client)
        pollutants, is_prov, _, prov, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert is_prov is False
    assert pollutants.pm25 == pytest.approx(60.0)
    assert pollutants.no2 == pytest.approx(40.0)
    # Peak 8h window is 2500 ug/m3 = 2.5 mg/m3 (whereas 24h mean would be 1.167 mg/m3)
    assert pollutants.co == pytest.approx(2.5)
    assert prov.averaging_periods == {
        "pm25": "24h_mean",
        "no2": "24h_mean",
        "co": "8h_rolling_max",
    }
    assert prov.observation_timestamp_utc is not None


def test_incomplete_openaq_uses_hybrid_blend_instead_of_full_switch():
    """Verify <3 OpenAQ ground pollutants keep ground data and supplement missing from Open-Meteo."""
    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.openaq.org/v3/locations?"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 808,
                            "name": "PM-Only Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.035, "longitude": 72.553},
                            "distance": 300.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 811, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 812, "parameter": {"name": "pm10", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/808/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 811, "value": 92.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 812, "value": 165.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_aq_payload(co_ug_m3=1400.0))
        if "api.open-meteo.com" in url:
            return httpx.Response(200, json=_open_meteo_weather_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    with _make_mock_client(handler) as http_client:
        oaq = OpenAQClient(
            api_key="test-key", http_client=http_client, sleep_fn=lambda _: None, enable_hours=False
        )
        om = OpenMeteoClient(http_client=http_client)
        pollutants, is_prov, _, prov, _ = resolve_environmental_data(
            23.0369, 72.5542, openaq_client=oaq, open_meteo_client=om, now_utc=NOW
        )

    assert prov.air_quality_source == DataSourceType.HYBRID_OPENAQ_OPEN_METEO
    assert is_prov is True
    assert prov.stations_used_count == 1
    assert prov.used_station_ids == [808]
    # Retained real ground PM values (NOT replaced by Open-Meteo's 70.0 / 130.0)
    assert pollutants.pm25 == pytest.approx(92.0)
    assert pollutants.pm10 == pytest.approx(165.0)
    # Missing gases filled from Open-Meteo
    assert pollutants.no2 == pytest.approx(40.0)
    assert pollutants.co == pytest.approx(1.4)
    assert prov.pollutant_sources["pm25"] == "OPENAQ_GROUND"
    assert prov.pollutant_sources["pm10"] == "OPENAQ_GROUND"
    assert prov.pollutant_sources["no2"] == "OPEN_METEO_MODELED"
    assert prov.pollutant_sources["co"] == "OPEN_METEO_MODELED"
    assert prov.open_meteo_cpcb_aqi is not None
