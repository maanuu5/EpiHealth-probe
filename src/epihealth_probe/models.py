"""Shared Pydantic schemas for Stage 1 probe and Stage 2 FastAPI reuse."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class FreshnessStatus(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    INACTIVE = "INACTIVE"


class SafetyStatus(str, Enum):
    SAFE = "SAFE"
    CAUTION = "CAUTION"
    UNHEALTHY = "UNHEALTHY"
    HIGH_RISK = "HIGH_RISK"


SAFETY_SEVERITY_ORDER: dict[SafetyStatus, int] = {
    SafetyStatus.SAFE: 0,
    SafetyStatus.CAUTION: 1,
    SafetyStatus.UNHEALTHY: 2,
    SafetyStatus.HIGH_RISK: 3,
}


class DataSourceType(str, Enum):
    OPENAQ_GROUND = "OPENAQ_GROUND"
    OPEN_METEO_FALLBACK = "OPEN_METEO_FALLBACK"
    NONE = "NONE"


class ProbeCoordinate(BaseModel):
    name: str
    label: str
    latitude: float
    longitude: float


class SensorReading(BaseModel):
    sensor_id: int
    parameter: str
    unit: str
    value: float
    timestamp_utc: datetime | None = None
    age_hours: float | None = None
    freshness: FreshnessStatus = FreshnessStatus.INACTIVE


class OpenAQStationSummary(BaseModel):
    location_id: int
    name: str
    provider_name: str | None = None
    latitude: float
    longitude: float
    distance_m: float | None = None
    datetime_last_utc: datetime | None = None
    freshness: FreshnessStatus = FreshnessStatus.INACTIVE
    sensor_map: dict[int, tuple[str, str]] = Field(default_factory=dict)
    readings: list[SensorReading] = Field(default_factory=list)


class PollutantInputs(BaseModel):
    """Normalized pollutant concentrations for CPCB AQI calculation.

    Units:
        pm25, pm10, no2, so2, o3: ug/m3
        co: mg/m3
    """

    pm25: float | None = None
    pm10: float | None = None
    no2: float | None = None
    so2: float | None = None
    o3: float | None = None
    co: float | None = None


class CPCBSubIndex(BaseModel):
    parameter: str
    concentration: float
    unit: str
    sub_index: int
    category: str
    exceeds_scale: bool = False


class CPCBAQIResult(BaseModel):
    overall_aqi: int | None = None
    category: str | None = None
    prominent_pollutant: str | None = None
    sub_indices: dict[str, CPCBSubIndex] = Field(default_factory=dict)
    meets_cpcb_min_criteria: bool = False
    is_provisional: bool = False
    exceeds_scale: bool = False


class WeatherObservation(BaseModel):
    temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    apparent_temperature_c: float | None = None
    precipitation_mm: float | None = None
    weather_code: int | None = None
    uv_index: float | None = None


class MatchedHazardZone(BaseModel):
    zone_id: str
    name: str
    hazard_type: str
    severity: SafetyStatus
    is_synthetic_demo: bool = True
    description: str = ""


class AdvisoryResult(BaseModel):
    zone_safety_status: SafetyStatus
    precautions: list[str] = Field(default_factory=list)
    dietary_hydration_guidance: list[str] = Field(default_factory=list)
    matched_rule_ids: list[str] = Field(default_factory=list)
    reference_basis: list[str] = Field(default_factory=list)
    matched_hazard_zones: list[MatchedHazardZone] = Field(default_factory=list)


class ProvenanceRecord(BaseModel):
    air_quality_source: DataSourceType
    fallback_reason: str | None = None
    openaq_stations_total: int = 0
    openaq_stations_fresh: int = 0
    openaq_stations_stale: int = 0
    openaq_stations_inactive: int = 0
    openaq_queried_station_ids: list[int] = Field(default_factory=list)
    openaq_latency_ms: float | None = None
    open_meteo_aq_latency_ms: float | None = None
    open_meteo_weather_latency_ms: float | None = None
    open_meteo_us_aqi: int | None = None
    open_meteo_european_aqi: int | None = None
    warnings: list[str] = Field(default_factory=list)


class ProbeLocationReport(BaseModel):
    coordinate: ProbeCoordinate
    timestamp_utc: datetime
    pollutants_used: PollutantInputs
    cpcb_aqi: CPCBAQIResult
    weather: WeatherObservation
    advisory: AdvisoryResult
    provenance: ProvenanceRecord
    openaq_stations: list[OpenAQStationSummary] = Field(default_factory=list)
