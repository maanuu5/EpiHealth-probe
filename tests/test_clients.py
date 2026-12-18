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
