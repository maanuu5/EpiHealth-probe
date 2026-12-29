"""Pydantic v2 schemas for Day/Night Planner, Fallbacks, and Privacy-Safe Barriers."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from epihealth_probe.models import OfficialAlertStatus


class TimeBlock(str, Enum):
    MORNING = "morning"
    MIDDAY = "midday"
    EVENING = "evening"
    NIGHT = "night"


class HazardLevel(str, Enum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    EXTREME = "extreme"
    MISSING = "missing"


class DataStatus(str, Enum):
    OFFICIAL = "official"
    ESTIMATED = "estimated"
    PROVISIONAL = "provisional"
    MISSING = "missing"


class WindowGuidance(str, Enum):
    OPEN = "open"
    CLOSE = "close"
    BRIEF_VENT_ONLY = "brief_vent_only"


class CoolingType(str, Enum):
    NONE = "none"
    FAN = "fan"
    EVAPORATIVE_COOLER = "evaporative_cooler"
    AC = "ac"


class ActionCategory(str, Enum):
    NORMAL_OUTDOOR = "normal_outdoor"
    LIMIT_EXERTION_AIR = "limit_exertion_air"
    AVOID_MIDDAY_HEAT = "avoid_midday_heat"
    CONFLICT_HEAT_AND_AIR = "conflict_heat_and_air"
    NIGHT_COOL_SLEEP = "night_cool_sleep"
    NIGHT_EXTREME_HEAT = "night_extreme_heat"


class BarrierReason(str, Enum):
    WORK = "work"
    NO_SHADE = "no_shade"
    COST = "cost"
    NO_POWER = "no_power"
    NO_WATER = "no_water"
    CAREGIVING = "caregiving"
    CANNOT_LEAVE_ROOM = "cannot_leave_room"


class HourlyForecast(BaseModel):
    hour: int = Field(..., ge=0, le=23)
    day_offset: int = Field(0, ge=0, le=2)
    temp_c: float | None = None
    apparent_temp_c: float | None = None
    humidity_pct: float | None = None
    pm25_ugm3: float | None = None
    pm25_status: DataStatus = DataStatus.ESTIMATED
    temp_status: DataStatus = DataStatus.ESTIMATED


class HomeProfile(BaseModel):
    top_floor: bool = False
    metal_roof: bool = False
    cooling: CoolingType = CoolingType.FAN
    frequent_power_cuts: bool = False


class PlanRequest(BaseModel):
    city_id: str = "ahmedabad"
    home_profile: HomeProfile = Field(default_factory=HomeProfile)
    lat: float | None = Field(None, ge=-90.0, le=90.0)
    lon: float | None = Field(None, ge=-180.0, le=180.0)


class CurrentStatusBanner(BaseModel):
    city_id: str
    city_name: str
    is_demo_scenario: bool = False
    scenario_name: str | None = None
    temp_c: float | None = None
    daily_max_temperature_c: float | None = None
    heat_alert_label: str | None = None
    overall_aqi: int | None = None
    aqi_status_note: str | None = None
    averaging_periods: dict[str, str] = Field(default_factory=dict)
    dominant_pollutant: str | None = None
    dominant_sub_index: int | None = None
    sub_indices: dict[str, int] = Field(default_factory=dict)
    air_data_status: DataStatus
    air_assessment_label: str
    is_hybrid: bool = False
    pollutant_sources: dict[str, str] = Field(default_factory=dict)
    air_source: str
    observed_at_iso: str
    coverage_note: str | None = None


class PlanStep(BaseModel):
    step_id: str
    block: TimeBlock
    category: ActionCategory
    action: str
    reason: str
    window_guidance: WindowGuidance
    heat_level: HazardLevel
    air_level: HazardLevel
    best_window_hours: list[int] | None = None
    power_cut_action: str | None = None
    confidence_note: str | None = None
    fallback_available: bool = True


class DailyPlanResponse(BaseModel):
    status: CurrentStatusBanner
    best_outdoor_window: str | None = None
    steps: list[PlanStep]
    official_alerts: OfficialAlertStatus | None = None
    dietary_hydration_guidance: list[str] = Field(default_factory=list)
    data_notes: list[str] = Field(default_factory=list)
    disclaimer: str
    sources: list[str]


class FallbackRequest(BaseModel):
    step_id: str
    category: ActionCategory
    heat_level: HazardLevel
    air_level: HazardLevel
    reason: BarrierReason
    best_window_hours: list[int] | None = None
    home: HomeProfile | None = None


class FallbackOutcome(BaseModel):
    original_step_id: str
    reason: BarrierReason
    safe_option_available: bool
    next_best_action: str
    explanation: str
    show_danger_signs: bool
    danger_signs: list[str] = Field(default_factory=list)


class BarrierEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    area_id: str
    reason: BarrierReason
    date_iso: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    consented: bool

    @field_validator("area_id")
    @classmethod
    def _validate_area_id(cls, val: str) -> str:
        cleaned = val.strip().lower()
        if not cleaned or len(cleaned) > 64:
            raise ValueError("area_id must be a non-empty coarse area identifier.")
        return cleaned


class BarrierSummaryRow(BaseModel):
    area_id: str
    reason: BarrierReason
    count: int
    window_days: int


class BarrierSummaryResponse(BaseModel):
    window_days: int
    min_group_size: int
    suppressed_group_count: int
    groups: list[BarrierSummaryRow] = Field(default_factory=list)
