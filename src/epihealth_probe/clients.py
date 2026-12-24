"""HTTP clients, city-pool caching, and multi-station IDW/median aggregation."""

from __future__ import annotations

import logging
import math
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from epihealth_probe.cache import TTLCache
from epihealth_probe.city_config import CityConfig
from epihealth_probe.cpcb_aqi import calculate_cpcb_aqi, co_ug_m3_to_mg_m3
from epihealth_probe.models import (
    DataSourceType,
    FreshnessStatus,
    OpenAQStationSummary,
    PollutantInputs,
    ProvenanceRecord,
    SensorReading,
    WeatherObservation,
)

logger = logging.getLogger(__name__)

OPENAQ_BASE_URL = "https://api.openaq.org/v3"
OPEN_METEO_AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
OPEN_METEO_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

# Approximate molecular weights (g/mol) for ppb/ppm -> ug/m3 at 25 C, 1 atm (molar vol 24.45 L).
_MOLAR_VOL_25C = 24.45
_MOL_WEIGHTS: dict[str, float] = {
    "no2": 46.0055,
    "so2": 64.066,
    "o3": 48.0,
    "co": 28.0101,
}

_PARAM_ALIASES: dict[str, str] = {
    "pm25": "pm25",
    "pm2.5": "pm25",
    "pm2_5": "pm25",
    "pm10": "pm10",
    "no2": "no2",
    "so2": "so2",
    "o3": "o3",
    "co": "co",
}

CPCB_PARAMETERS: tuple[str, ...] = ("pm25", "pm10", "no2", "so2", "o3", "co")


class ExternalAPIError(RuntimeError):
    """Raised when an external API returns an HTTP or payload-level error."""


class RateLimitError(ExternalAPIError):
    """Raised specifically when OpenAQ returns HTTP 429."""


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two coordinates in kilometers."""
    r_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * r_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def parse_iso_utc(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def classify_freshness(
    dt_utc: datetime | None,
    now_utc: datetime | None = None,
    *,
    fresh_hours: float = 6.0,
    stale_hours: float = 72.0,
) -> tuple[FreshnessStatus, float | None]:
    """Classify reading/station freshness: FRESH <= 6h, STALE <= 72h, INACTIVE > 72h."""
    if dt_utc is None:
        return FreshnessStatus.INACTIVE, None
    ref = now_utc or datetime.now(timezone.utc)
    age_hours = max(0.0, (ref - dt_utc).total_seconds() / 3600.0)
    if age_hours <= fresh_hours:
        return FreshnessStatus.FRESH, round(age_hours, 2)
    if age_hours <= stale_hours:
        return FreshnessStatus.STALE, round(age_hours, 2)
    return FreshnessStatus.INACTIVE, round(age_hours, 2)


def normalize_concentration(
    parameter: str, value: float, unit: str
) -> tuple[float | None, str | None]:
    """Normalize an OpenAQ reading to CPCB units (ug/m3; mg/m3 for CO)."""
    canonical = _PARAM_ALIASES.get(parameter.lower().strip())
    if not canonical or value < 0:
        return None, None

    norm_unit = (
        unit.lower()
        .strip()
        .replace("µ", "u")
        .replace("μ", "u")
        .replace("³", "3")
        .replace(" ", "")
    )

    if canonical == "co":
        if norm_unit in {"mg/m3", "mg/m^3"}:
            return value, None
        if norm_unit in {"ug/m3", "ug/m^3"}:
            return co_ug_m3_to_mg_m3(value), None
        if norm_unit == "ppm":
            return value * (_MOL_WEIGHTS["co"] / _MOLAR_VOL_25C), None
        if norm_unit == "ppb":
            return (value / 1000.0) * (_MOL_WEIGHTS["co"] / _MOLAR_VOL_25C), None
        return None, f"Unsupported unit '{unit}' for parameter '{canonical}'"

    # Particulate matter and non-CO gases: target ug/m3
    if norm_unit in {"ug/m3", "ug/m^3"}:
        return value, None
    if norm_unit in {"mg/m3", "mg/m^3"}:
        return value * 1000.0, None
    if canonical in _MOL_WEIGHTS:
        if norm_unit == "ppb":
            return value * (_MOL_WEIGHTS[canonical] / _MOLAR_VOL_25C), None
        if norm_unit == "ppm":
            return value * 1000.0 * (_MOL_WEIGHTS[canonical] / _MOLAR_VOL_25C), None
    return None, f"Unsupported unit '{unit}' for parameter '{canonical}'"


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    max_retries: int = 2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Execute an HTTP request with retry/backoff on 429 and transient 5xx responses."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = client.request(method, url, params=params, headers=headers)
            if resp.status_code in {429, 502, 503, 504} and attempt < max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else 0.75 * (2**attempt)
                )
                sleep_fn(min(delay, 5.0))
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            if exc.response.status_code == 429 and attempt >= max_retries:
                raise RateLimitError(f"HTTP 429 rate-limited from {url}") from exc
            if exc.response.status_code not in {429, 502, 503, 504} or attempt >= max_retries:
                raise ExternalAPIError(
                    f"HTTP {exc.response.status_code} from {url}"
                ) from exc
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise ExternalAPIError(f"Request error calling {url}: {exc}") from exc
            sleep_fn(0.5 * (2**attempt))

    raise ExternalAPIError(f"Failed request to {url}: {last_exc}")


def _mean_valid(values: list[float | None]) -> float | None:
    clean = [float(v) for v in values if v is not None and v >= 0]
    if not clean:
        return None
    return sum(clean) / len(clean)


def _rolling_8h_max(values: list[float | None]) -> float | None:
    """Compute maximum 8-hour rolling average over an hourly series."""
    if not values:
        return None
    if len(values) < 8:
        return _mean_valid(values)
    max_avg: float | None = None
    for i in range(0, len(values) - 7):
        window = [float(v) for v in values[i : i + 8] if v is not None and v >= 0]
        if len(window) >= 6:
            avg = sum(window) / len(window)
            if max_avg is None or avg > max_avg:
                max_avg = avg
    return max_avg if max_avg is not None else _mean_valid(values)


def compute_cpcb_metric_from_hourly(
    canonical_param: str,
    hourly_values: list[float],
) -> tuple[float | None, str | None]:
    """Compute CPCB-aligned 24h mean (PM/NO2/SO2) or 8h rolling max (CO/O3) from hourly series."""
    if not hourly_values:
        return None, None
    series: list[float | None] = [v for v in hourly_values if v >= 0]
    if not series:
        return None, None
    if canonical_param == "co":
        return _rolling_8h_max(series), "8h_rolling_max"
    if canonical_param == "o3":
        o3_8h = _rolling_8h_max(series)
        o3_1h_max = max(v for v in series if v is not None)
        if o3_1h_max > 208.0:
            return o3_1h_max, "1h_max"
        return o3_8h, "8h_rolling_max"
    return _mean_valid(series), "24h_mean"


class OpenAQClient:
    """Client for OpenAQ v3 ground-truth air quality station discovery, latest, and 24h hours."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_stations_to_query: int = 5,
        max_stations_hours: int = 3,
        enable_hours: bool = False,
        fresh_hours: float = 6.0,
        stale_hours: float = 72.0,
    ) -> None:
        self.api_key = (
            api_key if api_key is not None else os.getenv("OPENAQ_API_KEY", "")
        ).strip()
        self._external_client = http_client
        self._sleep_fn = sleep_fn
        self.max_stations_to_query = max_stations_to_query
        self.max_stations_hours = max_stations_hours
        self.enable_hours = enable_hours
        self.fresh_hours = fresh_hours
        self.stale_hours = stale_hours

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def _fetch_sensor_hours(
        self,
        client: httpx.Client,
        sensor_id: int,
        canonical_param: str,
        unit: str,
        datetime_from_iso: str,
    ) -> tuple[float | None, int, str | None, datetime | None, str | None]:
        """Query /v3/sensors/{id}/hours, sort chronologically, and compute CPCB 24h/8h metric."""
        resp = _request_with_retry(
            client,
            "GET",
            f"{OPENAQ_BASE_URL}/sensors/{sensor_id}/hours",
            params={"datetime_from": datetime_from_iso, "limit": 24},
            headers=self._headers(),
            max_retries=1,
            sleep_fn=self._sleep_fn,
        )
        results = resp.json().get("results", [])
        parsed_rows: list[tuple[datetime, int, float]] = []
        latest_dt: datetime | None = None
        warn: str | None = None
        fallback_dt = datetime.min.replace(tzinfo=timezone.utc)

        for idx, row in enumerate(results):
            val = row.get("value")
            if val is None or float(val) < 0:
                continue
            row_unit = str((row.get("parameter") or {}).get("units") or unit)
            norm_val, w = normalize_concentration(canonical_param, float(val), row_unit)
            if w:
                warn = w
                continue
            if norm_val is None:
                continue

            period = row.get("period") or {}
            dt_to = parse_iso_utc((period.get("datetimeTo") or {}).get("utc"))
            dt_from = parse_iso_utc((period.get("datetimeFrom") or {}).get("utc"))
            row_dt = dt_to or dt_from
            if row_dt is not None and (latest_dt is None or row_dt > latest_dt):
                latest_dt = row_dt
            parsed_rows.append((row_dt or fallback_dt, idx, norm_val))

        parsed_rows.sort(key=lambda item: (item[0], item[1]))
        normalized = [item[2] for item in parsed_rows]
        metric, period_label = compute_cpcb_metric_from_hourly(canonical_param, normalized)
        return metric, len(normalized), period_label, latest_dt, warn

    def fetch_nearby_stations(
        self,
        lat: float,
        lon: float,
        *,
        radius_m: int = 25000,
        limit: int = 100,
        now_utc: datetime | None = None,
        enable_hours: bool | None = None,
        max_stations_to_query: int | None = None,
        max_stations_hours: int | None = None,
        fresh_hours: float | None = None,
        stale_hours: float | None = None,
    ) -> tuple[list[OpenAQStationSummary], float, list[str], int]:
        """Discover stations within 25 km and query latest + optional 24h sensor histories."""
        if not self.api_key:
            raise ExternalAPIError("OPENAQ_API_KEY is not set.")
        if radius_m <= 0 or radius_m > 25000:
            raise ValueError("OpenAQ v3 radius must be in (0, 25000] meters.")

        ref_now = now_utc or datetime.now(timezone.utc)
        use_hours = self.enable_hours if enable_hours is None else enable_hours
        eff_fresh_hours = self.fresh_hours if fresh_hours is None else fresh_hours
        eff_stale_hours = self.stale_hours if stale_hours is None else stale_hours
        n_latest = (
            self.max_stations_to_query
            if max_stations_to_query is None
            else max_stations_to_query
        )
        n_hours = self.max_stations_hours if max_stations_hours is None else max_stations_hours
        warnings: list[str] = []
        hours_queried = 0
        t0 = time.perf_counter()

        own_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=15.0)
        try:
            loc_resp = _request_with_retry(
                client,
                "GET",
                f"{OPENAQ_BASE_URL}/locations",
                params={
                    "coordinates": f"{lat:.4f},{lon:.4f}",
                    "radius": radius_m,
                    "limit": limit,
                },
                headers=self._headers(),
                sleep_fn=self._sleep_fn,
            )
            payload = loc_resp.json()
            raw_locations = payload.get("results", [])

            stations: list[OpenAQStationSummary] = []
            for loc in raw_locations:
                coords = loc.get("coordinates") or {}
                dt_last_str = (loc.get("datetimeLast") or {}).get("utc")
                dt_last = parse_iso_utc(dt_last_str)
                freshness, _ = classify_freshness(
                    dt_last,
                    ref_now,
                    fresh_hours=eff_fresh_hours,
                    stale_hours=eff_stale_hours,
                )

                sensor_map: dict[int, tuple[str, str]] = {}
                for sensor in loc.get("sensors") or []:
                    sid = sensor.get("id")
                    param = sensor.get("parameter") or {}
                    pname = str(param.get("name") or "")
                    punit = str(param.get("units") or "")
                    if sid is not None and pname:
                        sensor_map[int(sid)] = (pname, punit)

                provider = (loc.get("provider") or {}).get("name")
                stations.append(
                    OpenAQStationSummary(
                        location_id=int(loc["id"]),
                        name=str(loc.get("name") or f"Location {loc['id']}"),
                        provider_name=str(provider) if provider else None,
                        latitude=float(coords.get("latitude", lat)),
                        longitude=float(coords.get("longitude", lon)),
                        distance_m=(
                            float(loc["distance"]) if loc.get("distance") is not None else None
                        ),
                        datetime_last_utc=dt_last,
                        freshness=freshness,
                        sensor_map=sensor_map,
                    )
                )

            freshness_rank = {
                FreshnessStatus.FRESH: 0,
                FreshnessStatus.STALE: 1,
                FreshnessStatus.INACTIVE: 2,
            }
            candidates = sorted(
                stations,
                key=lambda s: (
                    freshness_rank[s.freshness],
                    s.distance_m if s.distance_m is not None else float("inf"),
                ),
            )
            to_query = [
                s for s in candidates if s.freshness != FreshnessStatus.INACTIVE
            ][:n_latest]
            if not to_query and candidates:
                to_query = candidates[: min(2, n_latest)]

            for idx, station in enumerate(to_query):
                if idx > 0:
                    self._sleep_fn(0.15)
                try:
                    latest_resp = _request_with_retry(
                        client,
                        "GET",
                        f"{OPENAQ_BASE_URL}/locations/{station.location_id}/latest",
                        headers=self._headers(),
                        sleep_fn=self._sleep_fn,
                    )
                    latest_results = latest_resp.json().get("results", [])
                except ExternalAPIError as exc:
                    warnings.append(
                        f"OpenAQ /latest failed for station {station.location_id} ({station.name}): {exc}"
                    )
                    continue

                readings: list[SensorReading] = []
                for item in latest_results:
                    sid = int(item.get("sensorsId", -1))
                    pname, punit = station.sensor_map.get(sid, ("unknown", ""))
                    val = item.get("value")
                    if val is None or pname == "unknown":
                        continue
                    dt_utc = parse_iso_utc((item.get("datetime") or {}).get("utc"))
                    r_freshness, age_h = classify_freshness(
                        dt_utc,
                        ref_now,
                        fresh_hours=eff_fresh_hours,
                        stale_hours=eff_stale_hours,
                    )
                    readings.append(
                        SensorReading(
                            sensor_id=sid,
                            parameter=pname,
                            unit=punit,
                            value=float(val),
                            timestamp_utc=dt_utc,
                            age_hours=age_h,
                            freshness=r_freshness,
                        )
                    )
                station.readings = readings

            # Query 24h /v3/sensors/{id}/hours only for top N fresh stations and CPCB sensors.
            if use_hours and n_hours > 0:
                datetime_from_iso = (ref_now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
                fresh_with_cpcb: list[OpenAQStationSummary] = []
                for st in to_query:
                    has_fresh_cpcb = any(
                        r.freshness == FreshnessStatus.FRESH
                        and _PARAM_ALIASES.get(r.parameter.lower().strip()) in CPCB_PARAMETERS
                        for r in st.readings
                    )
                    if has_fresh_cpcb:
                        fresh_with_cpcb.append(st)
                    if len(fresh_with_cpcb) >= n_hours:
                        break

                tasks: list[tuple[OpenAQStationSummary, int, str, str]] = []
                for st in fresh_with_cpcb:
                    seen_params: set[str] = set()
                    for r in st.readings:
                        if r.freshness != FreshnessStatus.FRESH:
                            continue
                        canon = _PARAM_ALIASES.get(r.parameter.lower().strip())
                        if not canon or canon in seen_params:
                            continue
                        seen_params.add(canon)
                        tasks.append((st, r.sensor_id, canon, r.unit))

                if tasks:
                    rate_limited = False
                    # Bounded concurrency (max 3 workers) avoids burst 429s on OpenAQ.
                    if self._external_client is not None:
                        # MockTransport / injected client: run sequentially in caller thread.
                        for st, sid, canon, unit in tasks:
                            if rate_limited:
                                break
                            try:
                                hours_queried += 1
                                metric, count, period_label, latest_dt, warn = self._fetch_sensor_hours(
                                    client, sid, canon, unit, datetime_from_iso
                                )
                                if warn:
                                    warnings.append(f"Station {st.location_id}: {warn}")
                                if metric is not None and count > 0:
                                    st.hourly_averages[canon] = round(metric, 4)
                                    st.hourly_sample_counts[canon] = count
                                    if period_label:
                                        st.hourly_periods[canon] = period_label
                                    if latest_dt is not None:
                                        st.hourly_latest_utc[canon] = latest_dt
                            except RateLimitError as exc:
                                rate_limited = True
                                warnings.append(
                                    f"OpenAQ /hours rate-limited ({exc}); falling back to fresh /latest readings."
                                )
                            except ExternalAPIError as exc:
                                warnings.append(
                                    f"OpenAQ /hours skipped for sensor {sid}: {exc}"
                                )
                    else:
                        with ThreadPoolExecutor(max_workers=3) as pool:
                            fut_map = {
                                pool.submit(
                                    self._fetch_sensor_hours,
                                    client,
                                    sid,
                                    canon,
                                    unit,
                                    datetime_from_iso,
                                ): (st, sid, canon)
                                for st, sid, canon, unit in tasks
                            }
                            for fut in as_completed(fut_map):
                                st, sid, canon = fut_map[fut]
                                hours_queried += 1
                                try:
                                    metric, count, period_label, latest_dt, warn = fut.result()
                                    if warn:
                                        warnings.append(f"Station {st.location_id}: {warn}")
                                    if metric is not None and count > 0:
                                        st.hourly_averages[canon] = round(metric, 4)
                                        st.hourly_sample_counts[canon] = count
                                        if period_label:
                                            st.hourly_periods[canon] = period_label
                                        if latest_dt is not None:
                                            st.hourly_latest_utc[canon] = latest_dt
                                except RateLimitError as exc:
                                    if not rate_limited:
                                        rate_limited = True
                                        warnings.append(
                                            f"OpenAQ /hours rate-limited ({exc}); using fresh /latest readings."
                                        )
                                except ExternalAPIError as exc:
                                    warnings.append(
                                        f"OpenAQ /hours skipped for sensor {sid}: {exc}"
                                    )

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return stations, latency_ms, warnings, hours_queried
        finally:
            if own_client:
                client.close()


def _check_open_meteo_error(payload: dict[str, Any], url: str) -> None:
    if payload.get("error"):
        reason = payload.get("reason") or "Unknown Open-Meteo error"
        raise ExternalAPIError(f"Open-Meteo payload error from {url}: {reason}")


class OpenMeteoClient:
    """Client for Open-Meteo Air Quality and Weather Forecast APIs (no API key required)."""

    def __init__(self, *, http_client: httpx.Client | None = None) -> None:
        self._external_client = http_client

    def fetch_air_quality(
        self,
        lat: float,
        lon: float,
        *,
        timezone_name: str = "Asia/Kolkata",
    ) -> tuple[PollutantInputs, dict[str, int | float | None], float]:
        """Fetch Open-Meteo Air Quality and compute 24h means / 8h rolling maxima."""
        t0 = time.perf_counter()
        own_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=15.0)
        try:
            resp = _request_with_retry(
                client,
                "GET",
                OPEN_METEO_AQ_URL,
                params={
                    "latitude": round(lat, 4),
                    "longitude": round(lon, 4),
                    "timezone": timezone_name,
                    "past_hours": 24,
                    "forecast_hours": 1,
                    "current": (
                        "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,"
                        "carbon_monoxide,ozone,uv_index,us_aqi,european_aqi"
                    ),
                    "hourly": (
                        "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,"
                        "carbon_monoxide,ozone,uv_index"
                    ),
                },
            )
            payload = resp.json()
            _check_open_meteo_error(payload, OPEN_METEO_AQ_URL)

            current = payload.get("current") or {}
            hourly = payload.get("hourly") or {}
            times: list[str] = hourly.get("time") or []
            current_time = current.get("time")

            cutoff_idx = len(times)
            if current_time and current_time in times:
                cutoff_idx = times.index(current_time) + 1
            elif len(times) > 24:
                cutoff_idx = 24
            start_idx = max(0, cutoff_idx - 24)

            def _window(field: str) -> list[float | None]:
                series = hourly.get(field) or []
                return series[start_idx:cutoff_idx]

            pm25 = _mean_valid(_window("pm2_5"))
            pm10 = _mean_valid(_window("pm10"))
            no2 = _mean_valid(_window("nitrogen_dioxide"))
            so2 = _mean_valid(_window("sulphur_dioxide"))

            co_ug_8h_max = _rolling_8h_max(_window("carbon_monoxide"))
            co_mg = co_ug_m3_to_mg_m3(co_ug_8h_max) if co_ug_8h_max is not None else None

            o3_series = _window("ozone")
            o3_8h_max = _rolling_8h_max(o3_series)
            o3_1h_valid = [float(v) for v in o3_series if v is not None and v >= 0]
            o3_1h_max = max(o3_1h_valid) if o3_1h_valid else None
            o3 = o3_1h_max if (o3_1h_max is not None and o3_1h_max > 208.0) else o3_8h_max

            pollutants = PollutantInputs(
                pm25=round(pm25, 2) if pm25 is not None else None,
                pm10=round(pm10, 2) if pm10 is not None else None,
                no2=round(no2, 2) if no2 is not None else None,
                so2=round(so2, 2) if so2 is not None else None,
                o3=round(o3, 2) if o3 is not None else None,
                co=round(co_mg, 4) if co_mg is not None else None,
            )
            periods: dict[str, str] = {}
            if pollutants.pm25 is not None:
                periods["pm25"] = "24h_mean"
            if pollutants.pm10 is not None:
                periods["pm10"] = "24h_mean"
            if pollutants.no2 is not None:
                periods["no2"] = "24h_mean"
            if pollutants.so2 is not None:
                periods["so2"] = "24h_mean"
            if pollutants.co is not None:
                periods["co"] = "8h_rolling_max"
            if pollutants.o3 is not None:
                periods["o3"] = (
                    "1h_max" if (o3_1h_max is not None and o3_1h_max > 208.0) else "8h_rolling_max"
                )

            obs_ts_utc: datetime | None = None
            if current_time:
                try:
                    parsed_local = datetime.fromisoformat(str(current_time))
                    if parsed_local.tzinfo is None:
                        try:
                            tz = ZoneInfo(timezone_name)
                        except ZoneInfoNotFoundError:
                            tz = timezone.utc
                        parsed_local = parsed_local.replace(tzinfo=tz)
                    obs_ts_utc = parsed_local.astimezone(timezone.utc)
                except ValueError:
                    obs_ts_utc = None

            extras: dict[str, Any] = {
                "uv_index": current.get("uv_index"),
                "us_aqi": current.get("us_aqi"),
                "european_aqi": current.get("european_aqi"),
                "averaging_periods": periods,
                "observation_timestamp_utc": obs_ts_utc,
            }
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return pollutants, extras, latency_ms
        finally:
            if own_client:
                client.close()

    def fetch_weather(
        self,
        lat: float,
        lon: float,
        *,
        timezone_name: str = "Asia/Kolkata",
    ) -> tuple[WeatherObservation, float]:
        """Fetch current weather and today's daily max temperature from Open-Meteo Forecast."""
        t0 = time.perf_counter()
        own_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=15.0)
        try:
            resp = _request_with_retry(
                client,
                "GET",
                OPEN_METEO_WEATHER_URL,
                params={
                    "latitude": round(lat, 4),
                    "longitude": round(lon, 4),
                    "timezone": timezone_name,
                    "current": (
                        "temperature_2m,relative_humidity_2m,"
                        "apparent_temperature,precipitation,weather_code"
                    ),
                    "daily": "temperature_2m_max",
                    "forecast_days": 1,
                },
            )
            payload = resp.json()
            _check_open_meteo_error(payload, OPEN_METEO_WEATHER_URL)
            current = payload.get("current") or {}
            daily = payload.get("daily") or {}
            daily_max_list = daily.get("temperature_2m_max") or []
            daily_max = (
                float(daily_max_list[0])
                if daily_max_list and daily_max_list[0] is not None
                else None
            )

            obs = WeatherObservation(
                temperature_c=current.get("temperature_2m"),
                relative_humidity_pct=current.get("relative_humidity_2m"),
                apparent_temperature_c=current.get("apparent_temperature"),
                daily_max_temperature_c=daily_max,
                precipitation_mm=current.get("precipitation"),
                weather_code=current.get("weather_code"),
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return obs, latency_ms
        finally:
            if own_client:
                client.close()


def aggregate_fresh_openaq_pollutants(
    stations: list[OpenAQStationSummary],
    *,
    target_lat: float | None = None,
    target_lon: float | None = None,
    method: str = "idw",
    idw_min_distance_km: float = 1.0,
) -> tuple[PollutantInputs, dict[str, Any]]:
    """Aggregate fresh OpenAQ pollutants across multiple stations via damped IDW or median.

    Prefers hourly averages (`station.hourly_averages`: 24h mean for PM/NO2/SO2, 8h rolling
    max for CO/O3) when available and falls back to normalized fresh (`<= 6h`) `/latest`
    readings per station-parameter pair.
    """
    warnings: list[str] = []
    # param -> list of (station_id, distance_km, value, used_hours, sample_count, period_label, obs_dt)
    samples: dict[
        str, list[tuple[int, float, float, bool, int, str, datetime | None]]
    ] = {p: [] for p in CPCB_PARAMETERS}
    readings_used = 0
    readings_skipped_stale = 0

    for station in stations:
        if target_lat is not None and target_lon is not None:
            dist_km = haversine_km(target_lat, target_lon, station.latitude, station.longitude)
        elif station.distance_m is not None:
            dist_km = station.distance_m / 1000.0
        else:
            dist_km = 1.0

        fresh_latest_by_param: dict[str, tuple[float, datetime | None]] = {}
        for reading in station.readings:
            canonical = _PARAM_ALIASES.get(reading.parameter.lower().strip())
            if reading.freshness != FreshnessStatus.FRESH:
                if canonical in CPCB_PARAMETERS:
                    readings_skipped_stale += 1
                continue
            if not canonical or canonical in fresh_latest_by_param:
                continue
            norm_val, warn = normalize_concentration(
                reading.parameter, reading.value, reading.unit
            )
            if warn:
                warnings.append(f"Station {station.location_id}: {warn}")
                continue
            if norm_val is not None:
                fresh_latest_by_param[canonical] = (norm_val, reading.timestamp_utc)

        for param in CPCB_PARAMETERS:
            if param in station.hourly_averages:
                default_period = "8h_rolling_max" if param in {"co", "o3"} else "24h_mean"
                period_lbl = station.hourly_periods.get(param, default_period)
                obs_dt = station.hourly_latest_utc.get(param) or (
                    fresh_latest_by_param[param][1]
                    if param in fresh_latest_by_param
                    else station.datetime_last_utc
                )
                samples[param].append(
                    (
                        station.location_id,
                        dist_km,
                        station.hourly_averages[param],
                        True,
                        station.hourly_sample_counts.get(param, 0),
                        period_lbl,
                        obs_dt,
                    )
                )
                readings_used += 1
            elif param in fresh_latest_by_param:
                val_latest, obs_dt = fresh_latest_by_param[param]
                samples[param].append(
                    (
                        station.location_id,
                        dist_km,
                        val_latest,
                        False,
                        1,
                        "latest_instantaneous",
                        obs_dt or station.datetime_last_utc,
                    )
                )
                readings_used += 1

    aggregated: dict[str, float] = {}
    averaging_periods: dict[str, str] = {}
    used_station_ids: set[int] = set()
    used_hourly_flags: list[bool] = []
    hourly_sufficient_flags: list[bool] = []
    obs_timestamps: list[datetime] = []

    use_median = method.strip().lower() == "median"
    floor_km = max(0.1, idw_min_distance_km)

    for param, entries in samples.items():
        if not entries:
            continue
        min_req_hours = 6 if param in {"co", "o3"} else 16
        param_periods: set[str] = set()
        for sid, _, _, is_hourly, h_count, period_lbl, obs_dt in entries:
            used_station_ids.add(sid)
            used_hourly_flags.append(is_hourly)
            param_periods.add(period_lbl)
            if is_hourly:
                hourly_sufficient_flags.append(h_count >= min_req_hours)
            if obs_dt is not None:
                obs_timestamps.append(obs_dt)

        if len(param_periods) == 1:
            averaging_periods[param] = next(iter(param_periods))
        else:
            averaging_periods[param] = "mixed_hourly_latest"

        if use_median:
            val = statistics.median(e[2] for e in entries)
        else:
            # Damped IDW weight: 1 / (distance_km + idw_min_distance_km)
            weights = [1.0 / (max(0.0, e[1]) + floor_km) for e in entries]
            total_w = sum(weights)
            val = sum(w * e[2] for w, e in zip(weights, entries)) / total_w
        aggregated[param] = round(val, 4)

    all_hourly = bool(used_hourly_flags) and all(used_hourly_flags)
    any_hourly = any(used_hourly_flags)
    sufficient_hourly = (
        all_hourly and bool(hourly_sufficient_flags) and all(hourly_sufficient_flags)
    )
    if any_hourly and all_hourly:
        method_label = f"{'median' if use_median else 'idw'}_24h"
    elif any_hourly:
        method_label = f"{'median' if use_median else 'idw'}_mixed_24h_latest"
    else:
        method_label = f"{'median' if use_median else 'idw'}_latest"

    latest_obs = max(obs_timestamps) if obs_timestamps else None
    meta = {
        "warnings": warnings,
        "used_station_ids": sorted(used_station_ids),
        "stations_used_count": len(used_station_ids),
        "readings_used_count": readings_used,
        "readings_skipped_stale_count": readings_skipped_stale,
        "aggregation_method": method_label if aggregated else None,
        "averaging_periods": averaging_periods,
        "observation_timestamp_utc": latest_obs,
        "is_provisional": not sufficient_hourly,
    }
    return PollutantInputs(**aggregated), meta


def resolve_environmental_data(
    lat: float,
    lon: float,
    *,
    openaq_client: OpenAQClient,
    open_meteo_client: OpenMeteoClient,
    city_config: CityConfig | None = None,
    city_pool_cache: TTLCache[str, dict[str, Any]] | None = None,
    now_utc: datetime | None = None,
) -> tuple[
    PollutantInputs,
    bool,
    WeatherObservation,
    ProvenanceRecord,
    list[OpenAQStationSummary],
]:
    """Fetch OpenAQ ground stations (with optional city-level cache) + Open-Meteo fallback & weather."""
    warnings: list[str] = []
    stations: list[OpenAQStationSummary] = []
    openaq_latency_ms: float | None = None
    openaq_failure_reason: str | None = None
    hours_queried = 0
    city_pool_cache_hit = False

    agg_method = (
        city_config.station_pool.aggregation_method if city_config else "idw"
    )
    idw_floor_km = (
        city_config.station_pool.idw_min_distance_km if city_config else 1.0
    )
    tz_name = city_config.timezone if city_config else "Asia/Kolkata"
    dist_from_city_km: float | None = None
    outside_city_coverage = False
    if city_config is not None:
        dist_from_city_km = round(
            haversine_km(
                lat,
                lon,
                city_config.center.latitude,
                city_config.center.longitude,
            ),
            2,
        )
        if dist_from_city_km > city_config.station_pool.coverage_radius_km:
            outside_city_coverage = True

    if outside_city_coverage and city_config is not None:
        msg = (
            f"Coordinates ({lat:.4f}, {lon:.4f}) are {dist_from_city_km:.1f} km from "
            f"{city_config.display_name} center (coverage radius "
            f"{city_config.station_pool.coverage_radius_km:.0f} km); skipped "
            f"{city_config.display_name} OpenAQ station pool and fell back to Open-Meteo."
        )
        logger.info(msg)
        warnings.append(msg)
        openaq_failure_reason = msg
    elif not openaq_client.api_key:
        msg = "OPENAQ_API_KEY not configured; skipping OpenAQ and using Open-Meteo fallback."
        logger.warning(msg)
        warnings.append(msg)
        openaq_failure_reason = "OPENAQ_API_KEY unset"
    else:
        pool_key = (
            f"{city_config.city_id}:{city_config.station_pool.radius_m}"
            if city_config is not None
            else None
        )
        cached_pool = (
            city_pool_cache.get_entry(pool_key)
            if (city_pool_cache is not None and pool_key is not None)
            else None
        )
        if cached_pool is not None:
            city_pool_cache_hit = True
            stations = cached_pool.value["stations"]
            openaq_latency_ms = 0.0
            hours_queried = cached_pool.value.get("hours_queried", 0)
            warnings.extend(cached_pool.value.get("warnings", []))
        else:
            pool_lat = city_config.center.latitude if city_config else lat
            pool_lon = city_config.center.longitude if city_config else lon
            radius_m = city_config.station_pool.radius_m if city_config else 25000
            limit = city_config.station_pool.max_stations_discover if city_config else 100
            max_latest = (
                city_config.station_pool.max_stations_latest
                if city_config
                else openaq_client.max_stations_to_query
            )
            max_hours = (
                city_config.station_pool.max_stations_hours
                if city_config
                else openaq_client.max_stations_hours
            )
            fresh_h = (
                city_config.station_pool.freshness_hours
                if city_config
                else openaq_client.fresh_hours
            )
            stale_h = (
                city_config.station_pool.stale_hours
                if city_config
                else openaq_client.stale_hours
            )
            try:
                stations, openaq_latency_ms, aq_warnings, hours_queried = (
                    openaq_client.fetch_nearby_stations(
                        pool_lat,
                        pool_lon,
                        radius_m=radius_m,
                        limit=limit,
                        now_utc=now_utc,
                        max_stations_to_query=max_latest,
                        max_stations_hours=max_hours,
                        fresh_hours=fresh_h,
                        stale_hours=stale_h,
                    )
                )
                warnings.extend(aq_warnings)
                if city_pool_cache is not None and pool_key is not None and city_config is not None:
                    city_pool_cache.set(
                        pool_key,
                        {
                            "stations": stations,
                            "warnings": aq_warnings,
                            "hours_queried": hours_queried,
                        },
                        ttl_seconds=city_config.station_pool.city_cache_ttl_seconds,
                    )
            except ExternalAPIError as exc:
                msg = f"OpenAQ request failed ({exc}); falling back to Open-Meteo."
                logger.warning(msg)
                warnings.append(msg)
                openaq_failure_reason = str(exc)

    fresh_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.FRESH)
    stale_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.STALE)
    inactive_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.INACTIVE)
    queried_ids = [s.location_id for s in stations if s.readings]

    meteo_pollutants: PollutantInputs | None = None
    meteo_extras: dict[str, int | float | None] = {}
    meteo_aq_latency: float | None = None
    try:
        meteo_pollutants, meteo_extras, meteo_aq_latency = open_meteo_client.fetch_air_quality(
            lat, lon, timezone_name=tz_name
        )
    except ExternalAPIError as exc:
        warnings.append(f"Open-Meteo Air Quality failed: {exc}")

    weather = WeatherObservation()
    meteo_weather_latency: float | None = None
    try:
        weather, meteo_weather_latency = open_meteo_client.fetch_weather(
            lat, lon, timezone_name=tz_name
        )
    except ExternalAPIError as exc:
        warnings.append(f"Open-Meteo Weather failed: {exc}")

    if meteo_extras.get("uv_index") is not None:
        weather.uv_index = float(meteo_extras["uv_index"])  # type: ignore[arg-type]

    meteo_periods: dict[str, str] = dict(meteo_extras.get("averaging_periods") or {})
    open_meteo_cpcb_aqi: int | None = None
    if meteo_pollutants is not None:
        open_meteo_cpcb_aqi = calculate_cpcb_aqi(
            meteo_pollutants,
            averaging_periods=meteo_periods,
        ).overall_aqi

    openaq_pollutants, agg_meta = aggregate_fresh_openaq_pollutants(
        stations,
        target_lat=lat,
        target_lon=lon,
        method=agg_method,
        idw_min_distance_km=idw_floor_km,
    )
    warnings.extend(agg_meta["warnings"])
    openaq_params = [
        k for k in CPCB_PARAMETERS if getattr(openaq_pollutants, k) is not None
    ]
    openaq_meets_min = len(openaq_params) >= 3 and (
        "pm25" in openaq_params or "pm10" in openaq_params
    )

    pollutant_sources: dict[str, str] = {}
    if openaq_meets_min:
        source = DataSourceType.OPENAQ_GROUND
        pollutants_used = openaq_pollutants
        pollutant_sources = {k: "OPENAQ_GROUND" for k in openaq_params}
        fallback_reason = None
        is_provisional = bool(agg_meta["is_provisional"])
        used_station_ids = agg_meta["used_station_ids"]
        stations_used_count = agg_meta["stations_used_count"]
        aggregation_method = agg_meta["aggregation_method"]
        averaging_periods = agg_meta["averaging_periods"]
        obs_timestamp_utc = agg_meta["observation_timestamp_utc"]
    elif openaq_params and meteo_pollutants is not None:
        # Hybrid path: retain fresh OpenAQ ground readings and fill only missing CPCB
        # pollutants from Open-Meteo instead of discarding local measurements.
        merged_values: dict[str, float] = {}
        averaging_periods = {}
        ground_periods: dict[str, str] = dict(agg_meta["averaging_periods"] or {})
        supplemented_params: list[str] = []
        for param in CPCB_PARAMETERS:
            ground_val = getattr(openaq_pollutants, param)
            if ground_val is not None:
                merged_values[param] = ground_val
                pollutant_sources[param] = "OPENAQ_GROUND"
                if param in ground_periods:
                    averaging_periods[param] = ground_periods[param]
            else:
                modeled_val = getattr(meteo_pollutants, param)
                if modeled_val is not None:
                    merged_values[param] = modeled_val
                    pollutant_sources[param] = "OPEN_METEO_MODELED"
                    supplemented_params.append(param)
                    if param in meteo_periods:
                        averaging_periods[param] = meteo_periods[param]

        pollutants_used = PollutantInputs(**merged_values)
        is_provisional = True
        used_station_ids = agg_meta["used_station_ids"]
        stations_used_count = agg_meta["stations_used_count"]
        obs_timestamp_utc = (
            agg_meta["observation_timestamp_utc"]
            or meteo_extras.get("observation_timestamp_utc")
        )
        base_method = agg_meta["aggregation_method"] or agg_method
        if supplemented_params:
            source = DataSourceType.HYBRID_OPENAQ_OPEN_METEO
            aggregation_method = f"hybrid_{base_method}_plus_open_meteo"
            fallback_reason = (
                f"Incomplete OpenAQ ground set ({openaq_params}); retained ground "
                f"readings and supplemented {supplemented_params} from Open-Meteo AQ."
            )
        else:
            source = DataSourceType.OPENAQ_GROUND
            aggregation_method = base_method
            fallback_reason = (
                f"Incomplete OpenAQ ground set ({openaq_params}); no additional "
                "pollutants available from Open-Meteo AQ."
            )
    elif meteo_pollutants is not None:
        source = DataSourceType.OPEN_METEO_FALLBACK
        pollutants_used = meteo_pollutants
        pollutant_sources = {
            k: "OPEN_METEO_MODELED"
            for k in CPCB_PARAMETERS
            if getattr(meteo_pollutants, k) is not None
        }
        is_provisional = True
        used_station_ids = []
        stations_used_count = 0
        aggregation_method = "open_meteo_24h_8h"
        averaging_periods = meteo_periods
        obs_timestamp_utc = meteo_extras.get("observation_timestamp_utc")
        if openaq_failure_reason:
            fallback_reason = openaq_failure_reason
        elif not stations:
            fallback_reason = "No OpenAQ stations found within 25 km."
        else:
            eff_fresh_h = (
                city_config.station_pool.freshness_hours
                if city_config
                else openaq_client.fresh_hours
            )
            fallback_reason = (
                f"No FRESH (<={eff_fresh_h:.0f}h) OpenAQ pollutant readings "
                f"(stations total={len(stations)}, fresh={fresh_stations}, "
                f"stale={stale_stations}, inactive={inactive_stations})."
            )
    else:
        source = DataSourceType.OPENAQ_GROUND if openaq_params else DataSourceType.NONE
        pollutants_used = openaq_pollutants
        pollutant_sources = {k: "OPENAQ_GROUND" for k in openaq_params}
        is_provisional = True
        used_station_ids = agg_meta["used_station_ids"]
        stations_used_count = agg_meta["stations_used_count"]
        aggregation_method = agg_meta["aggregation_method"]
        averaging_periods = agg_meta["averaging_periods"]
        obs_timestamp_utc = agg_meta["observation_timestamp_utc"]
        fallback_reason = openaq_failure_reason or "Both OpenAQ and Open-Meteo AQ unavailable."

    provenance = ProvenanceRecord(
        air_quality_source=source,
        fallback_reason=fallback_reason,
        aggregation_method=aggregation_method,
        averaging_periods=averaging_periods,
        pollutant_sources=pollutant_sources,
        observation_timestamp_utc=obs_timestamp_utc,
        openaq_stations_total=len(stations),
        openaq_stations_fresh=fresh_stations,
        openaq_stations_stale=stale_stations,
        openaq_stations_inactive=inactive_stations,
        stations_used_count=stations_used_count,
        used_station_ids=used_station_ids,
        stations_skipped_stale_count=stale_stations,
        stations_skipped_inactive_count=inactive_stations,
        readings_used_count=agg_meta["readings_used_count"],
        readings_skipped_stale_count=agg_meta["readings_skipped_stale_count"],
        hours_endpoints_queried=hours_queried,
        openaq_queried_station_ids=queried_ids,
        openaq_latency_ms=openaq_latency_ms,
        open_meteo_aq_latency_ms=meteo_aq_latency,
        open_meteo_weather_latency_ms=meteo_weather_latency,
        open_meteo_cpcb_aqi=open_meteo_cpcb_aqi,
        open_meteo_us_aqi=(
            int(meteo_extras["us_aqi"]) if meteo_extras.get("us_aqi") is not None else None
        ),
        open_meteo_european_aqi=(
            int(meteo_extras["european_aqi"])
            if meteo_extras.get("european_aqi") is not None
            else None
        ),
        city_pool_cache_hit=city_pool_cache_hit,
        distance_from_city_center_km=dist_from_city_km,
        outside_city_coverage=outside_city_coverage,
        warnings=warnings,
    )
    return pollutants_used, is_provisional, weather, provenance, stations
