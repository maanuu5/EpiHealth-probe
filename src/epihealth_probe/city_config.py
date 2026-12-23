"""Configurable city profile loader for AQI, station pools, HAP thresholds, and presets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from epihealth_probe.models import HAPAlertLevel, SafetyStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CITIES_DIR = REPO_ROOT / "data" / "cities"


class CoordinateCenter(BaseModel):
    latitude: float
    longitude: float


class StationPoolConfig(BaseModel):
    radius_m: int = 25000
    coverage_radius_km: float = 35.0
    max_stations_discover: int = 100
    max_stations_latest: int = 10
    max_stations_hours: int = 4
    aggregation_method: Literal["idw", "median"] = "idw"
    idw_min_distance_km: float = 1.0
    freshness_hours: float = 6.0
    stale_hours: float = 72.0
    city_cache_ttl_seconds: int = 900
    advisory_cache_ttl_seconds: int = 600


class HeatAlertLevelConfig(BaseModel):
    level: HAPAlertLevel
    label: str
    severity: SafetyStatus
    min_temp_c: float | None = None
    max_temp_c: float | None = None
    precautions: list[str] = Field(default_factory=list)
    dietary_hydration_guidance: list[str] = Field(default_factory=list)


class HourlyHeatBandsConfig(BaseModel):
    low_max_c: float = 33.9
    moderate_max_c: float = 39.9
    high_max_c: float = 42.9
    extreme_min_c: float = 43.0


class HeatActionPlanConfig(BaseModel):
    plan_name: str
    metric: str = "daily_max_temperature_c"
    levels: list[HeatAlertLevelConfig]


class OfficialAlertsConfig(BaseModel):
    sachet_feed_url: str = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"
    imd_rss_fallback_url: str = "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml"
    area_keywords: list[str] = Field(default_factory=list)
    cache_ttl_seconds: int = 1200
    timeout_seconds: float = 4.0


class CityPreset(BaseModel):
    id: str
    label: str
    latitude: float
    longitude: float
    note: str = ""


class CityConfig(BaseModel):
    city_id: str
    display_name: str
    state: str
    country: str
    timezone: str = "Asia/Kolkata"
    center: CoordinateCenter
    aqi_framework: str = "CPCB"
    threshold_profile: Literal["cpcb", "who"] = "cpcb"
    geofence_file: str
    rules_file: str = "data/rules.json"
    station_pool: StationPoolConfig = Field(default_factory=StationPoolConfig)
    heat_action_plan: HeatActionPlanConfig
    hourly_heat_bands: HourlyHeatBandsConfig = Field(default_factory=HourlyHeatBandsConfig)
    official_alerts: OfficialAlertsConfig = Field(default_factory=OfficialAlertsConfig)
    presets: list[CityPreset] = Field(default_factory=list)

    def resolve_geofence_path(self, base_dir: Path = REPO_ROOT) -> Path:
        path = Path(self.geofence_file)
        return path if path.is_absolute() else base_dir / path

    def resolve_rules_path(self, base_dir: Path = REPO_ROOT) -> Path:
        path = Path(self.rules_file)
        return path if path.is_absolute() else base_dir / path


def load_city_config(
    city_id: str = "ahmedabad",
    cities_dir: Path = DEFAULT_CITIES_DIR,
) -> CityConfig:
    """Load a city configuration JSON file by city_id."""
    safe_id = city_id.strip().lower()
    if not safe_id.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"Invalid city identifier: {city_id!r}")
    config_path = cities_dir / f"{safe_id}.json"
    if not config_path.exists():
        raise FileNotFoundError(f"City configuration not found for '{safe_id}' at {config_path}")
    return CityConfig.model_validate(json.loads(config_path.read_text(encoding="utf-8")))


def list_available_cities(cities_dir: Path = DEFAULT_CITIES_DIR) -> list[str]:
    """List available city IDs configured under data/cities/."""
    if not cities_dir.exists():
        return []
    return sorted(p.stem for p in cities_dir.glob("*.json"))
