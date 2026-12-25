"""Unit tests for TTL cache, city configs, SACHET RSS adapter, and FastAPI endpoints."""

from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

from epihealth_probe.alerts import SachetAlertClient, parse_cap_feed_items
from epihealth_probe.api import create_app
from epihealth_probe.cache import TTLCache
from epihealth_probe.city_config import OfficialAlertsConfig, load_city_config
from epihealth_probe.clients import OpenAQClient, OpenMeteoClient
from epihealth_probe.service import AdvisoryService

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)


def test_ttl_cache_expiration_with_deterministic_clock():
    now = [100.0]
    cache = TTLCache[str, int](default_ttl_seconds=60, clock=lambda: now[0])

    cache.set("k1", 42)
    assert cache.get("k1") == 42
    now[0] = 159.0
    assert cache.get("k1") == 42
    now[0] = 160.0
    assert cache.get("k1") is None
    stats = cache.stats()
    assert stats["hits"] == 2
    assert stats["misses"] == 1


def test_configurable_city_loading(tmp_path):
    custom_city = tmp_path / "surat.json"
    custom_city.write_text(
        """{
          "city_id": "surat",
          "display_name": "Surat",
          "state": "Gujarat",
          "country": "India",
          "center": {"latitude": 21.1702, "longitude": 72.8311},
          "geofence_file": "data/ahmedabad_sample_zones.geojson",
          "heat_action_plan": {
            "plan_name": "Surat HAP",
            "levels": [
              {"level": "WHITE", "label": "Normal", "severity": "SAFE", "max_temp_c": 40.0}
            ]
          }
        }""",
        encoding="utf-8",
    )
    cfg = load_city_config("surat", cities_dir=tmp_path)
    assert cfg.display_name == "Surat"
    assert cfg.heat_action_plan.plan_name == "Surat HAP"


def test_sachet_html_and_xml_parsing_etag_and_graceful_fallback():
    sachet_html = """
    <html><body><dl>
      <dd><a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=111">Heavy heatwave warning likely over Ahmedabad and Gandhinagar.</a></dd>
      <dt><span class="comments">Fri, 18 Dec 2026 10:00:00 GMT</span></dt>
      <dd><a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=222">Avalanche warning over Leh Ladakh.</a></dd>
      <dt><span class="comments">Fri, 18 Dec 2026 09:00:00 GMT</span></dt>
    </dl></body></html>
    """
    items = parse_cap_feed_items(sachet_html)
    assert len(items) == 2
    assert items[0].identifier == "111"
    assert "Ahmedabad" in items[0].headline

    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>Thunderstorm alert for Ahmedabad</title>
      <guid>imd-99</guid>
      <pubDate>Fri, 18 Dec 2026 11:00:00 GMT</pubDate>
    </item></channel></rss>"""
    xml_items = parse_cap_feed_items(rss_xml)
    assert len(xml_items) == 1
    assert xml_items[0].identifier == "imd-99"

    # Test ETag + 304 + TTL cache
    now = [10.0]
    call_count = 0
    saw_if_none_match = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        saw_if_none_match.append(request.headers.get("If-None-Match"))
        if call_count == 1:
            return httpx.Response(200, text=sachet_html, headers={"ETag": '"v1"'})
        return httpx.Response(304)

    cfg = OfficialAlertsConfig(
        sachet_feed_url="https://sachet.example/rss.xml",
        area_keywords=["ahmedabad"],
        cache_ttl_seconds=60,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as hc:
        client = SachetAlertClient(
            http_client=hc,
            feed_cache=TTLCache(default_ttl_seconds=60, clock=lambda: now[0]),
        )
        res1 = client.fetch_city_alerts(cfg)
        assert res1.status == "ACTIVE_ALERTS"
        assert len(res1.alerts) == 1
        assert res1.cached is False

        # Within TTL -> served from cache without HTTP call
        res2 = client.fetch_city_alerts(cfg)
        assert res2.cached is True
        assert call_count == 1

        # Expire TTL -> sends If-None-Match and handles 304
        now[0] = 80.0
        res3 = client.fetch_city_alerts(cfg)
        assert call_count == 2
        assert saw_if_none_match[1] == '"v1"'
        assert res3.status == "ACTIVE_ALERTS"

    # Test unreachable feed degrades gracefully
    def error_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    with httpx.Client(transport=httpx.MockTransport(error_handler)) as hc:
        client = SachetAlertClient(http_client=hc)
        err_res = client.fetch_city_alerts(cfg)
        assert err_res.status == "UNAVAILABLE"
        assert err_res.fallback_used is True


def test_fastapi_endpoints_and_advisory_caching():
    fresh_ts = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    times = [(NOW - timedelta(hours=23 - i)).strftime("%Y-%m-%dT%H:00") for i in range(25)]
    counts = {"openaq": 0, "meteo": 0, "sachet": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.openaq.org/v3/locations?" in url:
            counts["openaq"] += 1
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 77,
                            "name": "Navrangpura Ref",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.0369, "longitude": 72.5542},
                            "distance": 120.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
                                {"id": 3, "parameter": {"name": "no2", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/77/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 1, "value": 65.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 2, "value": 120.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 3, "value": 28.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            counts["meteo"] += 1
            return httpx.Response(
                200,
                json={
                    "current": {"time": times[23], "uv_index": 3.0, "us_aqi": 140, "european_aqi": 68},
                    "hourly": {
                        "time": times,
                        "pm2_5": [60.0] * 25,
                        "pm10": [110.0] * 25,
                        "nitrogen_dioxide": [25.0] * 25,
                        "sulphur_dioxide": [10.0] * 25,
                        "carbon_monoxide": [900.0] * 25,
                        "ozone": [40.0] * 25,
                        "uv_index": [3.0] * 25,
                    },
                },
            )
        if "api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 32.0,
                        "relative_humidity_2m": 30.0,
                        "apparent_temperature": 31.0,
                        "precipitation": 0.0,
                        "weather_code": 1,
                    },
                    "daily": {"temperature_2m_max": [42.0]},
                },
            )
        if "sachet.ndma.gov.in" in url:
            counts["sachet"] += 1
            return httpx.Response(200, text="<html><body><dl></dl></body></html>")
        if "cap-sources.s3.amazonaws.com" in url:
            return httpx.Response(200, text="<rss version='2.0'><channel></channel></rss>")
        raise AssertionError(f"Unexpected URL: {url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as hc:
        service = AdvisoryService(
            openaq_client=OpenAQClient(
                api_key="test-key", http_client=hc, sleep_fn=lambda _: None, enable_hours=False
            ),
            open_meteo_client=OpenMeteoClient(http_client=hc),
            sachet_client=SachetAlertClient(http_client=hc),
        )
        app = create_app(service=service)
        client = TestClient(app)

        assert client.get("/").status_code == 200
        health = client.get("/health")
        assert health.status_code == 200
        assert "ahmedabad" in health.json()["cities"]

        assert client.get("/cities/ahmedabad").status_code == 200
        assert client.get("/cities/unknown_city").status_code == 404

        r1 = client.get("/advisory?lat=23.0369&lon=72.5542&city=ahmedabad")
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["provenance"]["cache_hit"] is False
        assert body1["provenance"]["observation_timestamp_utc"] is not None
        assert "Estimated Location AQI" in body1["cpcb_aqi"]["assessment_type"]
        assert body1["heat_alert"]["level"] == "YELLOW"
        assert body1["advisory"]["zone_safety_status"] == "UNHEALTHY"

        # Second request for same rounded coordinate hits advisory cache with 0 API calls
        r2 = client.get("/advisory?lat=23.0369&lon=72.5542&city=ahmedabad")
        assert r2.status_code == 200
        assert r2.json()["provenance"]["cache_hit"] is True
        assert counts["openaq"] == 1
        assert counts["meteo"] == 1
        assert counts["sachet"] == 1

        # Remote landmark coordinate (New Delhi, ~776 km away) must bypass Ahmedabad pool & SACHET keywords
        r_remote = client.get("/advisory?lat=28.6139&lon=77.2090&city=ahmedabad")
        assert r_remote.status_code == 200
        remote_body = r_remote.json()
        assert remote_body["provenance"]["outside_city_coverage"] is True
        assert remote_body["provenance"]["city_pool_cache_hit"] is False
        assert remote_body["provenance"]["air_quality_source"] == "OPEN_METEO_FALLBACK"
        assert remote_body["official_alerts"]["status"] == "OUTSIDE_COVERAGE"
        assert "Outside Ahmedabad coverage" in remote_body["coordinate"]["label"]
        assert "Generic Heat Threshold Fallback" in remote_body["heat_alert"]["plan_name"]
        assert counts["openaq"] == 1
        assert counts["sachet"] == 1


def test_fastapi_hybrid_incomplete_openaq_response():
    live_now = datetime.now(timezone.utc)
    fresh_ts = (live_now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    times = [(live_now - timedelta(hours=23 - i)).strftime("%Y-%m-%dT%H:00") for i in range(25)]

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.openaq.org/v3/locations?" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 91,
                            "name": "Partial PM Station",
                            "provider": {"name": "CPCB"},
                            "coordinates": {"latitude": 23.0369, "longitude": 72.5542},
                            "distance": 150.0,
                            "datetimeLast": {"utc": fresh_ts},
                            "sensors": [
                                {"id": 1, "parameter": {"name": "pm25", "units": "ug/m3"}},
                                {"id": 2, "parameter": {"name": "pm10", "units": "ug/m3"}},
                            ],
                        }
                    ]
                },
            )
        if "/v3/locations/91/latest" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"sensorsId": 1, "value": 82.0, "datetime": {"utc": fresh_ts}},
                        {"sensorsId": 2, "value": 154.0, "datetime": {"utc": fresh_ts}},
                    ]
                },
            )
        if "air-quality-api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {"time": times[23], "uv_index": 3.5, "us_aqi": 120, "european_aqi": 60},
                    "hourly": {
                        "time": times,
                        "pm2_5": [50.0] * 25,
                        "pm10": [90.0] * 25,
                        "nitrogen_dioxide": [32.0] * 25,
                        "sulphur_dioxide": [14.0] * 25,
                        "carbon_monoxide": [1000.0] * 25,
                        "ozone": [44.0] * 25,
                        "uv_index": [3.5] * 25,
                    },
                },
            )
        if "api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 29.0,
                        "relative_humidity_2m": 38.0,
                        "apparent_temperature": 28.0,
                        "precipitation": 0.0,
                        "weather_code": 1,
                    },
                    "daily": {"temperature_2m_max": [33.0]},
                },
            )
        if "sachet.ndma.gov.in" in url:
            return httpx.Response(200, text="<html><body><dl></dl></body></html>")
        if "cap-sources.s3.amazonaws.com" in url:
            return httpx.Response(200, text="<rss version='2.0'><channel></channel></rss>")
        raise AssertionError(f"Unexpected URL: {url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as hc:
        service = AdvisoryService(
            openaq_client=OpenAQClient(
                api_key="test-key", http_client=hc, sleep_fn=lambda _: None, enable_hours=False
            ),
            open_meteo_client=OpenMeteoClient(http_client=hc),
            sachet_client=SachetAlertClient(http_client=hc),
        )
        client = TestClient(create_app(service=service))
        res = client.get("/advisory?lat=23.0369&lon=72.5542&city=ahmedabad")

    assert res.status_code == 200
    body = res.json()
    assert body["provenance"]["air_quality_source"] == "HYBRID_OPENAQ_OPEN_METEO"
    assert body["provenance"]["stations_used_count"] == 1
    assert body["provenance"]["open_meteo_cpcb_aqi"] is not None
    assert "Hybrid" in body["cpcb_aqi"]["assessment_type"]
    assert body["cpcb_aqi"]["sub_indices"]["pm25"]["source"] == "OPENAQ_GROUND"
    assert body["cpcb_aqi"]["sub_indices"]["pm25"]["concentration"] == 82.0
    assert body["cpcb_aqi"]["sub_indices"]["no2"]["source"] == "OPEN_METEO_MODELED"
    assert body["cpcb_aqi"]["sub_indices"]["no2"]["concentration"] == 32.0
