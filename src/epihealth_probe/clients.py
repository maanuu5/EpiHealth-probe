"""HTTP clients for OpenAQ v3, Open-Meteo Air Quality, and Open-Meteo Weather."""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from epihealth_probe.cpcb_aqi import co_ug_m3_to_mg_m3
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


class ExternalAPIError(RuntimeError):
    """Raised when an external API returns an HTTP or payload-level error."""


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
) -> tuple[FreshnessStatus, float | None]:
    """Classify reading/station freshness: FRESH <= 6h, STALE <= 72h, INACTIVE > 72h."""
    if dt_utc is None:
        return FreshnessStatus.INACTIVE, None
    ref = now_utc or datetime.now(timezone.utc)
    age_hours = max(0.0, (ref - dt_utc).total_seconds() / 3600.0)
    if age_hours <= 6.0:
        return FreshnessStatus.FRESH, round(age_hours, 2)
    if age_hours <= 72.0:
        return FreshnessStatus.STALE, round(age_hours, 2)
    return FreshnessStatus.INACTIVE, round(age_hours, 2)


def normalize_concentration(parameter: str, value: float, unit: str) -> tuple[float | None, str | None]:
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
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 0.75 * (2**attempt)
                sleep_fn(min(delay, 5.0))
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            last_exc = exc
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


class OpenAQClient:
    """Client for OpenAQ v3 ground-truth air quality station discovery and readings."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_stations_to_query: int = 5,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("OPENAQ_API_KEY", "")).strip()
        self._external_client = http_client
        self._sleep_fn = sleep_fn
        self.max_stations_to_query = max_stations_to_query

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def fetch_nearby_stations(
        self,
        lat: float,
        lon: float,
        *,
        radius_m: int = 25000,
        limit: int = 100,
        now_utc: datetime | None = None,
    ) -> tuple[list[OpenAQStationSummary], float, list[str]]:
        """Discover stations within 25 km and query latest readings for up to 5 closest recent stations."""
        if not self.api_key:
            raise ExternalAPIError("OPENAQ_API_KEY is not set.")
        if radius_m <= 0 or radius_m > 25000:
            raise ValueError("OpenAQ v3 radius must be in (0, 25000] meters.")

        ref_now = now_utc or datetime.now(timezone.utc)
        warnings: list[str] = []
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
                freshness, _ = classify_freshness(dt_last, ref_now)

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
            ][: self.max_stations_to_query]
            if not to_query and candidates:
                # Query closest stations even if metadata datetimeLast was inactive/missing to verify.
                to_query = candidates[: min(2, self.max_stations_to_query)]

            for idx, station in enumerate(to_query):
                if idx > 0:
                    self._sleep_fn(0.2)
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
                    r_freshness, age_h = classify_freshness(dt_utc, ref_now)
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

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return stations, latency_ms, warnings
        finally:
            if own_client:
                client.close()


def _check_open_meteo_error(payload: dict[str, Any], url: str) -> None:
    if payload.get("error"):
        reason = payload.get("reason") or "Unknown Open-Meteo error"
        raise ExternalAPIError(f"Open-Meteo payload error from {url}: {reason}")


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


class OpenMeteoClient:
    """Client for Open-Meteo Air Quality and Weather Forecast APIs (no API key required)."""

    def __init__(self, *, http_client: httpx.Client | None = None) -> None:
        self._external_client = http_client

    def fetch_air_quality(
        self,
        lat: float,
        lon: float,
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
                    "timezone": "Asia/Kolkata",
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

            # Exclude future forecast slots so the averaging window covers past <=24h.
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
            # Per CPCB O3 convention: 8h max up to 208 ug/m3; 1h max above 208 ug/m3.
            if o3_1h_max is not None and o3_1h_max > 208.0:
                o3 = o3_1h_max
            else:
                o3 = o3_8h_max

            pollutants = PollutantInputs(
                pm25=round(pm25, 2) if pm25 is not None else None,
                pm10=round(pm10, 2) if pm10 is not None else None,
                no2=round(no2, 2) if no2 is not None else None,
                so2=round(so2, 2) if so2 is not None else None,
                o3=round(o3, 2) if o3 is not None else None,
                co=round(co_mg, 4) if co_mg is not None else None,
            )
            extras: dict[str, int | float | None] = {
                "uv_index": current.get("uv_index"),
                "us_aqi": current.get("us_aqi"),
                "european_aqi": current.get("european_aqi"),
            }
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return pollutants, extras, latency_ms
        finally:
            if own_client:
                client.close()

    def fetch_weather(self, lat: float, lon: float) -> tuple[WeatherObservation, float]:
        """Fetch current weather conditions from Open-Meteo Forecast API."""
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
                    "timezone": "Asia/Kolkata",
                    "current": (
                        "temperature_2m,relative_humidity_2m,"
                        "apparent_temperature,precipitation,weather_code"
                    ),
                },
            )
            payload = resp.json()
            _check_open_meteo_error(payload, OPEN_METEO_WEATHER_URL)
            current = payload.get("current") or {}

            obs = WeatherObservation(
                temperature_c=current.get("temperature_2m"),
                relative_humidity_pct=current.get("relative_humidity_2m"),
                apparent_temperature_c=current.get("apparent_temperature"),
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
) -> tuple[PollutantInputs, list[str]]:
    """Aggregate normalized fresh (<= 6h) OpenAQ readings, prioritizing closest stations."""
    warnings: list[str] = []
    chosen: dict[str, float] = {}

    ordered = sorted(
        stations,
        key=lambda s: s.distance_m if s.distance_m is not None else float("inf"),
    )
    for station in ordered:
        for reading in station.readings:
            if reading.freshness != FreshnessStatus.FRESH:
                continue
            canonical = _PARAM_ALIASES.get(reading.parameter.lower().strip())
            if not canonical or canonical in chosen:
                continue
            norm_val, warn = normalize_concentration(
                reading.parameter, reading.value, reading.unit
            )
            if warn:
                warnings.append(f"Station {station.location_id}: {warn}")
                continue
            if norm_val is not None:
                chosen[canonical] = round(norm_val, 4)

    return PollutantInputs(**chosen), warnings


def resolve_environmental_data(
    lat: float,
    lon: float,
    *,
    openaq_client: OpenAQClient,
    open_meteo_client: OpenMeteoClient,
    now_utc: datetime | None = None,
) -> tuple[
    PollutantInputs,
    bool,
    WeatherObservation,
    ProvenanceRecord,
    list[OpenAQStationSummary],
]:
    """Fetch OpenAQ ground stations with automatic fallback to Open-Meteo AQ, plus Open-Meteo Weather."""
    warnings: list[str] = []
    stations: list[OpenAQStationSummary] = []
    openaq_latency_ms: float | None = None
    openaq_failure_reason: str | None = None

    if not openaq_client.api_key:
        msg = "OPENAQ_API_KEY not configured; skipping OpenAQ and using Open-Meteo fallback."
        logger.warning(msg)
        warnings.append(msg)
        openaq_failure_reason = "OPENAQ_API_KEY unset"
    else:
        try:
            stations, openaq_latency_ms, aq_warnings = openaq_client.fetch_nearby_stations(
                lat, lon, now_utc=now_utc
            )
            warnings.extend(aq_warnings)
        except ExternalAPIError as exc:
            msg = f"OpenAQ request failed ({exc}); falling back to Open-Meteo."
            logger.warning(msg)
            warnings.append(msg)
            openaq_failure_reason = str(exc)

    fresh_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.FRESH)
    stale_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.STALE)
    inactive_stations = sum(1 for s in stations if s.freshness == FreshnessStatus.INACTIVE)
    queried_ids = [s.location_id for s in stations if s.readings]

    # Always query Open-Meteo AQ (for comparison US AQI, UV index, and modeled fallback) + Weather.
    meteo_pollutants: PollutantInputs | None = None
    meteo_extras: dict[str, int | float | None] = {}
    meteo_aq_latency: float | None = None
    try:
        meteo_pollutants, meteo_extras, meteo_aq_latency = open_meteo_client.fetch_air_quality(
            lat, lon
        )
    except ExternalAPIError as exc:
        warnings.append(f"Open-Meteo Air Quality failed: {exc}")

    weather = WeatherObservation()
    meteo_weather_latency: float | None = None
    try:
        weather, meteo_weather_latency = open_meteo_client.fetch_weather(lat, lon)
    except ExternalAPIError as exc:
        warnings.append(f"Open-Meteo Weather failed: {exc}")

    if meteo_extras.get("uv_index") is not None:
        weather.uv_index = float(meteo_extras["uv_index"])  # type: ignore[arg-type]

    # Decide primary pollutant source: OpenAQ ground if >=3 pollutants incl. PM, else fallback.
    openaq_pollutants, norm_warnings = aggregate_fresh_openaq_pollutants(stations)
    warnings.extend(norm_warnings)
    openaq_params = [
        k for k in ("pm25", "pm10", "no2", "so2", "o3", "co")
        if getattr(openaq_pollutants, k) is not None
    ]
    openaq_meets_min = len(openaq_params) >= 3 and (
        "pm25" in openaq_params or "pm10" in openaq_params
    )

    if openaq_meets_min:
        source = DataSourceType.OPENAQ_GROUND
        pollutants_used = openaq_pollutants
        fallback_reason = None
        is_provisional = True  # OpenAQ /latest returns instantaneous readings, not >=16h mean.
    elif meteo_pollutants is not None:
        source = DataSourceType.OPEN_METEO_FALLBACK
        pollutants_used = meteo_pollutants
        is_provisional = True  # Modeled fallback.
        if openaq_failure_reason:
            fallback_reason = openaq_failure_reason
        elif not stations:
            fallback_reason = "No OpenAQ stations found within 25 km."
        elif not openaq_params:
            fallback_reason = (
                f"No FRESH (<=6h) OpenAQ pollutant readings "
                f"(stations total={len(stations)}, fresh={fresh_stations}, "
                f"stale={stale_stations}, inactive={inactive_stations})."
            )
        else:
            fallback_reason = (
                f"Fresh OpenAQ readings failed CPCB minimum criterion "
                f"(only found {openaq_params}); fell back to Open-Meteo AQ."
            )
    else:
        source = DataSourceType.NONE
        pollutants_used = openaq_pollutants
        is_provisional = True
        fallback_reason = openaq_failure_reason or "Both OpenAQ and Open-Meteo AQ unavailable."

    provenance = ProvenanceRecord(
        air_quality_source=source,
        fallback_reason=fallback_reason,
        openaq_stations_total=len(stations),
        openaq_stations_fresh=fresh_stations,
        openaq_stations_stale=stale_stations,
        openaq_stations_inactive=inactive_stations,
        openaq_queried_station_ids=queried_ids,
        openaq_latency_ms=openaq_latency_ms,
        open_meteo_aq_latency_ms=meteo_aq_latency,
        open_meteo_weather_latency_ms=meteo_weather_latency,
        open_meteo_us_aqi=(
            int(meteo_extras["us_aqi"]) if meteo_extras.get("us_aqi") is not None else None
        ),
        open_meteo_european_aqi=(
            int(meteo_extras["european_aqi"])
            if meteo_extras.get("european_aqi") is not None
            else None
        ),
        warnings=warnings,
    )
    return pollutants_used, is_provisional, weather, provenance, stations
