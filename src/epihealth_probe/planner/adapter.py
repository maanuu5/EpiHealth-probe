"""Adapter wiring existing AdvisoryService + cached 48h Open-Meteo hourly forecasts."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from epihealth_probe.cache import TTLCache
from epihealth_probe.city_config import load_city_config
from epihealth_probe.clients import (
    OPEN_METEO_AQ_URL,
    OPEN_METEO_WEATHER_URL,
    ExternalAPIError,
    _request_with_retry,
)
from epihealth_probe.models import DataSourceType, ProbeLocationReport
from epihealth_probe.planner.config import (
    DEFAULT_DISCLAIMER,
    DEFAULT_SOURCES,
    thresholds_for_city,
)
from epihealth_probe.planner.day_night import build_daily_plan_steps
from epihealth_probe.planner.models import (
    CurrentStatusBanner,
    DailyPlanResponse,
    DataStatus,
    HourlyForecast,
    PlanRequest,
)
from epihealth_probe.planner.scenarios import build_demo_scenario_plan
from epihealth_probe.service import AdvisoryService

logger = logging.getLogger(__name__)


class HourlyForecastClient:
    """Fetches and TTL-caches 48-hour hourly temp/humidity/PM2.5 forecasts from Open-Meteo."""

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        cache: TTLCache[tuple[str, float, float], list[HourlyForecast]] | None = None,
    ) -> None:
        self._external_client = http_client
        self._cache = cache or TTLCache[tuple[str, float, float], list[HourlyForecast]](
            default_ttl_seconds=900
        )

    def fetch_48h_hourly(
        self,
        lat: float,
        lon: float,
        *,
        timezone_name: str = "Asia/Kolkata",
        now_utc: datetime | None = None,
    ) -> tuple[list[HourlyForecast], list[str]]:
        """Fetch today + tomorrow hourly forecast series marked as DataStatus.ESTIMATED."""
        key = (timezone_name, round(lat, 3), round(lon, 3))
        cached = self._cache.get(key)
        if cached is not None:
            return cached, []

        warnings: list[str] = []
        own_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=15.0)
        try:
            weather_hourly: dict[str, list] = {}
            aq_hourly: dict[str, list] = {}

            try:
                w_resp = _request_with_retry(
                    client,
                    "GET",
                    OPEN_METEO_WEATHER_URL,
                    params={
                        "latitude": round(lat, 4),
                        "longitude": round(lon, 4),
                        "timezone": timezone_name,
                        "hourly": "temperature_2m,apparent_temperature,relative_humidity_2m",
                        "forecast_days": 2,
                    },
                )
                w_json = w_resp.json()
                if not w_json.get("error"):
                    weather_hourly = w_json.get("hourly") or {}
            except (ExternalAPIError, httpx.HTTPError, ValueError) as exc:
                warnings.append(f"48h weather forecast unavailable ({exc}); relying on current status.")

            try:
                aq_resp = _request_with_retry(
                    client,
                    "GET",
                    OPEN_METEO_AQ_URL,
                    params={
                        "latitude": round(lat, 4),
                        "longitude": round(lon, 4),
                        "timezone": timezone_name,
                        "hourly": "pm2_5",
                        "forecast_days": 2,
                    },
                )
                aq_json = aq_resp.json()
                if not aq_json.get("error"):
                    aq_hourly = aq_json.get("hourly") or {}
            except (ExternalAPIError, httpx.HTTPError, ValueError) as exc:
                warnings.append(f"48h PM2.5 forecast unavailable ({exc}); planning from temperature only.")

            forecasts = _merge_hourly_payloads(
                weather_hourly=weather_hourly,
                aq_hourly=aq_hourly,
                timezone_name=timezone_name,
                now_utc=now_utc,
            )
            if forecasts:
                self._cache.set(key, forecasts, ttl_seconds=900)
            return forecasts, warnings
        finally:
            if own_client:
                client.close()


def _merge_hourly_payloads(
    *,
    weather_hourly: dict[str, list],
    aq_hourly: dict[str, list],
    timezone_name: str,
    now_utc: datetime | None = None,
) -> list[HourlyForecast]:
    w_times: list[str] = weather_hourly.get("time") or []
    w_temps: list[float | None] = weather_hourly.get("temperature_2m") or []
    w_app: list[float | None] = weather_hourly.get("apparent_temperature") or []
    w_hum: list[float | None] = weather_hourly.get("relative_humidity_2m") or []

    aq_times: list[str] = aq_hourly.get("time") or []
    aq_pm: list[float | None] = aq_hourly.get("pm2_5") or []
    pm_by_time: dict[str, float | None] = {
        str(t): (float(v) if v is not None else None)
        for t, v in zip(aq_times, aq_pm)
    }

    base_times = w_times if w_times else aq_times
    if not base_times:
        return []

    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        tz = timezone.utc

    ref_utc = now_utc or datetime.now(timezone.utc)
    local_today = ref_utc.astimezone(tz).date()
    if w_times:
        try:
            first_dt = datetime.fromisoformat(str(w_times[0]))
            if abs((first_dt.date() - local_today).days) > 2:
                local_today = first_dt.date()
        except ValueError:
            pass

    merged: list[HourlyForecast] = []
    for idx, raw_time in enumerate(base_times):
        t_str = str(raw_time)
        try:
            dt = datetime.fromisoformat(t_str)
        except ValueError:
            continue
        day_offset = (dt.date() - local_today).days
        if day_offset < 0 or day_offset > 2:
            continue

        temp_val = float(w_temps[idx]) if idx < len(w_temps) and w_temps[idx] is not None else None
        app_val = float(w_app[idx]) if idx < len(w_app) and w_app[idx] is not None else None
        hum_val = float(w_hum[idx]) if idx < len(w_hum) and w_hum[idx] is not None else None
        pm_val = pm_by_time.get(t_str)

        merged.append(
            HourlyForecast(
                hour=dt.hour,
                day_offset=day_offset,
                temp_c=temp_val,
                apparent_temp_c=app_val,
                humidity_pct=hum_val,
                pm25_ugm3=pm_val,
                temp_status=DataStatus.MISSING if temp_val is None else DataStatus.ESTIMATED,
                pm25_status=DataStatus.MISSING if pm_val is None else DataStatus.ESTIMATED,
            )
        )
    return merged


def _banner_from_report(report: ProbeLocationReport, *, city_name: str, city_id: str) -> CurrentStatusBanner:
    prov = report.provenance
    cpcb = report.cpcb_aqi
    src = prov.air_quality_source

    is_hybrid = src == DataSourceType.HYBRID_OPENAQ_OPEN_METEO
    if src == DataSourceType.NONE:
        air_status = DataStatus.MISSING
        assessment_label = "Unavailable"
    elif src == DataSourceType.OPEN_METEO_FALLBACK:
        air_status = DataStatus.ESTIMATED
        assessment_label = "Modeled Estimate (Open-Meteo)"
    elif is_hybrid:
        air_status = DataStatus.PROVISIONAL
        assessment_label = "Provisional Hybrid"
    elif cpcb.is_provisional:
        air_status = DataStatus.PROVISIONAL
        assessment_label = "Provisional Ground"
    else:
        air_status = DataStatus.OFFICIAL
        assessment_label = "Valid 24h Ground"

    dom_param = cpcb.prominent_pollutant
    dom_sub_idx: int | None = None
    if dom_param and dom_param in cpcb.sub_indices:
        dom_sub_idx = cpcb.sub_indices[dom_param].sub_index
    elif cpcb.sub_indices:
        best_sub = max(cpcb.sub_indices.values(), key=lambda s: s.sub_index)
        dom_param = best_sub.parameter
        dom_sub_idx = best_sub.sub_index

    friendly_sources = {
        param: ("Ground" if origin == "OPENAQ_GROUND" else "Modeled")
        for param, origin in prov.pollutant_sources.items()
    }

    heat_label: str | None = None
    if report.heat_alert is not None:
        ha = report.heat_alert
        heat_label = f"{ha.level.value}: {ha.label} ({ha.threshold_description})"

    obs_dt = prov.observation_timestamp_utc or report.timestamp_utc
    coverage_note = (
        prov.fallback_reason if prov.outside_city_coverage else None
    )

    return CurrentStatusBanner(
        city_id=city_id,
        city_name=city_name,
        is_demo_scenario=False,
        scenario_name=None,
        temp_c=report.weather.temperature_c,
        daily_max_temperature_c=report.weather.daily_max_temperature_c,
        heat_alert_label=heat_label,
        overall_aqi=cpcb.overall_aqi,
        aqi_status_note=cpcb.status_note,
        averaging_periods=dict(prov.averaging_periods),
        dominant_pollutant=dom_param,
        dominant_sub_index=dom_sub_idx,
        sub_indices={k: s.sub_index for k, s in cpcb.sub_indices.items()},
        air_data_status=air_status,
        air_assessment_label=assessment_label,
        is_hybrid=is_hybrid,
        pollutant_sources=friendly_sources,
        air_source=src.value,
        observed_at_iso=obs_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        coverage_note=coverage_note,
    )


def build_daily_plan_response(
    req: PlanRequest,
    *,
    service: AdvisoryService,
    forecast_client: HourlyForecastClient,
    scenario: str = "live",
) -> DailyPlanResponse:
    """Build DailyPlanResponse from demo scenario or live AdvisoryService + 48h forecast."""
    city_cfg = load_city_config(req.city_id, cities_dir=service.cities_dir)
    if scenario.strip().lower() != "live":
        return build_demo_scenario_plan(scenario, city_cfg, req.home_profile)

    lat = req.lat if req.lat is not None else city_cfg.center.latitude
    lon = req.lon if req.lon is not None else city_cfg.center.longitude

    report = service.get_advisory(lat, lon, city_id=city_cfg.city_id)
    banner = _banner_from_report(
        report,
        city_name=city_cfg.display_name,
        city_id=city_cfg.city_id,
    )

    hours, forecast_warnings = forecast_client.fetch_48h_hourly(
        lat, lon, timezone_name=city_cfg.timezone
    )
    thresholds = thresholds_for_city(city_cfg)
    steps, best_window = build_daily_plan_steps(hours, req.home_profile, thresholds)

    notes: list[str] = []
    if banner.coverage_note:
        notes.append(banner.coverage_note)
    if banner.is_hybrid:
        notes.append(
            "Hybrid AQI active: measured OpenAQ ground readings are kept and missing gases are filled from Open-Meteo."
        )
    elif report.provenance.fallback_reason and not banner.coverage_note:
        notes.append(report.provenance.fallback_reason)
    if banner.aqi_status_note:
        notes.append(banner.aqi_status_note)
    notes.append("Hourly 4-block recommendations use forecast estimates paired with live status monitoring.")
    notes.extend(forecast_warnings)

    return DailyPlanResponse(
        status=banner,
        best_outdoor_window=best_window,
        steps=steps,
        official_alerts=report.official_alerts,
        dietary_hydration_guidance=list(report.advisory.dietary_hydration_guidance),
        data_notes=notes,
        disclaimer=DEFAULT_DISCLAIMER,
        sources=list(DEFAULT_SOURCES),
    )
