"""Profile-driven planner thresholds and indoor heat/privacy constants."""

from __future__ import annotations

from dataclasses import dataclass, field

from epihealth_probe.city_config import CityConfig, HourlyHeatBandsConfig
from epihealth_probe.planner.models import HazardLevel


@dataclass(frozen=True)
class PlannerThresholds:
    """City-configurable thresholds for hourly heat, PM2.5, night heat, and k-anonymity."""

    threshold_profile: str = "cpcb"
    pm25_low_max: float = 60.0
    pm25_moderate_max: float = 90.0
    pm25_high_max: float = 120.0
    heat_bands: HourlyHeatBandsConfig = field(default_factory=HourlyHeatBandsConfig)
    warm_night_c: float = 26.0
    dangerous_fan_indoor_c: float = 40.0
    evap_high_humidity_pct: float = 65.0
    top_floor_offset_c: float = 2.0
    metal_roof_offset_c: float = 2.5
    max_indoor_offset_c: float = 4.5
    min_barrier_group_size: int = 5


DEFAULT_DISCLAIMER = "General preventive guidance, not personal medical advice."
DEFAULT_SOURCES = [
    "India CPCB National AQI",
    "AMC / IMD Heat Action Plan",
    "MoHFW Extreme Heat Advisory",
    "WHO Air Quality & Heat Guidelines",
]


def thresholds_for_city(city_config: CityConfig | None) -> PlannerThresholds:
    """Resolve hourly planner thresholds from a CityConfig with CPCB or WHO profile."""
    if city_config is None:
        return PlannerThresholds()

    profile = (city_config.threshold_profile or "cpcb").strip().lower()
    if profile == "who":
        return PlannerThresholds(
            threshold_profile="who",
            pm25_low_max=25.0,
            pm25_moderate_max=50.0,
            pm25_high_max=75.0,
            heat_bands=city_config.hourly_heat_bands,
        )

    return PlannerThresholds(
        threshold_profile="cpcb",
        pm25_low_max=60.0,
        pm25_moderate_max=90.0,
        pm25_high_max=120.0,
        heat_bands=city_config.hourly_heat_bands,
    )


def classify_heat(temp_c: float | None, thresholds: PlannerThresholds) -> HazardLevel:
    """Classify effective hourly temperature using configured hourly heat bands."""
    if temp_c is None:
        return HazardLevel.MISSING
    bands = thresholds.heat_bands
    if temp_c >= bands.extreme_min_c or temp_c > bands.high_max_c:
        return HazardLevel.EXTREME
    if temp_c > bands.moderate_max_c:
        return HazardLevel.HIGH
    if temp_c > bands.low_max_c:
        return HazardLevel.MODERATE
    return HazardLevel.LOW


def classify_pm25(pm25_ugm3: float | None, thresholds: PlannerThresholds) -> HazardLevel:
    """Classify hourly PM2.5 using CPCB (default Indian) or WHO cutoffs."""
    if pm25_ugm3 is None or pm25_ugm3 < 0:
        return HazardLevel.MISSING
    if pm25_ugm3 <= thresholds.pm25_low_max:
        return HazardLevel.LOW
    if pm25_ugm3 <= thresholds.pm25_moderate_max:
        return HazardLevel.MODERATE
    if pm25_ugm3 <= thresholds.pm25_high_max:
        return HazardLevel.HIGH
    return HazardLevel.EXTREME
