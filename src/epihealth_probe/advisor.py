"""Deterministic rule-based preventive health, HAP heat alert, and dietary advisor."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from epihealth_probe.city_config import CityConfig, HeatAlertLevelConfig
from epihealth_probe.models import (
    SAFETY_SEVERITY_ORDER,
    AdvisoryResult,
    CPCBAQIResult,
    HAPAlertLevel,
    HeatAlertStatus,
    MatchedHazardZone,
    OfficialAlertStatus,
    SafetyStatus,
    WeatherObservation,
)

DEFAULT_RULES_PATH = Path(__file__).resolve().parents[2] / "data" / "rules.json"


@dataclass(frozen=True)
class AdvisoryRule:
    rule_id: str
    title: str
    category: str
    severity: SafetyStatus
    conditions: dict[str, Any]
    precautions: list[str]
    dietary_hydration_guidance: list[str]
    reference_basis: list[str]
    dietary_topic: str | None = None


def load_rules(rules_path: str | Path = DEFAULT_RULES_PATH) -> list[AdvisoryRule]:
    """Load declarative advisory rules from JSON."""
    data = json.loads(Path(rules_path).read_text(encoding="utf-8"))
    rules: list[AdvisoryRule] = []
    for raw in data.get("rules", []):
        rules.append(
            AdvisoryRule(
                rule_id=str(raw["rule_id"]),
                title=str(raw["title"]),
                category=str(raw.get("category", "general")),
                severity=SafetyStatus(str(raw["severity"])),
                conditions=dict(raw.get("conditions") or {}),
                precautions=[str(x) for x in raw.get("precautions", [])],
                dietary_hydration_guidance=[
                    str(x) for x in raw.get("dietary_hydration_guidance", [])
                ],
                reference_basis=[str(x) for x in raw.get("reference_basis", [])],
                dietary_topic=(
                    str(raw["dietary_topic"]) if raw.get("dietary_topic") else None
                ),
            )
        )
    return rules


def evaluate_heat_action_plan(
    weather: WeatherObservation,
    city_config: CityConfig,
) -> tuple[HeatAlertStatus, HeatAlertLevelConfig | None]:
    """Evaluate Ahmedabad/city Heat Action Plan alert level using continuous thresholds.

    Continuous boundary convention on daily max temperature (falling back to current
    temperature_c if daily_max_temperature_c is unavailable):
      - WHITE:  T <= 41.0 C
      - YELLOW: 41.0 C < T <= 43.0 C
      - ORANGE: 43.0 C < T < 45.0 C
      - RED:    T >= 45.0 C
    """
    hap = city_config.heat_action_plan
    temp = (
        weather.daily_max_temperature_c
        if weather.daily_max_temperature_c is not None
        else weather.temperature_c
    )

    white_cfg = next(
        (lvl for lvl in hap.levels if lvl.level == HAPAlertLevel.WHITE),
        hap.levels[0],
    )
    if temp is None:
        return (
            HeatAlertStatus(
                level=white_cfg.level,
                label=white_cfg.label,
                severity=white_cfg.severity,
                daily_max_temperature_c=weather.daily_max_temperature_c,
                current_temperature_c=weather.temperature_c,
                apparent_temperature_c=weather.apparent_temperature_c,
                plan_name=hap.plan_name,
                threshold_description="Daily max temperature unavailable; defaulting to White.",
            ),
            white_cfg,
        )

    # Sort levels from highest min_temp_c downward so continuous brackets match cleanly.
    sorted_levels = sorted(
        hap.levels,
        key=lambda lv: lv.min_temp_c if lv.min_temp_c is not None else float("-inf"),
        reverse=True,
    )
    matched_cfg = white_cfg
    for idx, lvl in enumerate(sorted_levels):
        if lvl.min_temp_c is None:
            if lvl.max_temp_c is None or temp <= lvl.max_temp_c:
                matched_cfg = lvl
                break
        elif idx == 0:
            # Top bracket (RED): inclusive lower bound (>= 45.0 C).
            if temp >= lvl.min_temp_c:
                matched_cfg = lvl
                break
        else:
            # Intermediate brackets (ORANGE / YELLOW): strictly above lower bound (> 43.0 / > 41.0).
            if temp > lvl.min_temp_c:
                matched_cfg = lvl
                break

    if matched_cfg.min_temp_c is None and matched_cfg.max_temp_c is not None:
        desc = f"<= {matched_cfg.max_temp_c:.1f} C"
    elif matched_cfg.max_temp_c is None and matched_cfg.min_temp_c is not None:
        desc = f">= {matched_cfg.min_temp_c:.1f} C"
    elif matched_cfg.min_temp_c is not None and matched_cfg.max_temp_c is not None:
        lo_display = matched_cfg.min_temp_c + 0.1
        hi_display = (
            matched_cfg.max_temp_c - 0.1
            if matched_cfg.level == HAPAlertLevel.ORANGE
            else matched_cfg.max_temp_c
        )
        desc = f"{lo_display:.1f}-{hi_display:.1f} C"
    else:
        desc = "Configured HAP threshold"

    return (
        HeatAlertStatus(
            level=matched_cfg.level,
            label=matched_cfg.label,
            severity=matched_cfg.severity,
            daily_max_temperature_c=weather.daily_max_temperature_c,
            current_temperature_c=weather.temperature_c,
            apparent_temperature_c=weather.apparent_temperature_c,
            plan_name=hap.plan_name,
            threshold_description=desc,
        ),
        matched_cfg,
    )


def _rule_matches(
    conditions: dict[str, Any],
    *,
    cpcb_aqi: int | None,
    weather: WeatherObservation,
    matched_zones: list[MatchedHazardZone],
) -> bool:
    """Evaluate all declarative condition predicates for a single rule."""
    if not conditions:
        return False

    bounds_map: list[tuple[str, float | int | None, str]] = [
        ("cpcb_aqi_min", cpcb_aqi, "min"),
        ("cpcb_aqi_max", cpcb_aqi, "max"),
        ("apparent_temperature_c_min", weather.apparent_temperature_c, "min"),
        ("apparent_temperature_c_max", weather.apparent_temperature_c, "max"),
        ("temperature_c_min", weather.temperature_c, "min"),
        ("uv_index_min", weather.uv_index, "min"),
        ("precipitation_mm_min", weather.precipitation_mm, "min"),
        ("relative_humidity_pct_min", weather.relative_humidity_pct, "min"),
    ]
    for key, observed, bound_kind in bounds_map:
        if key not in conditions:
            continue
        if observed is None:
            return False
        threshold = float(conditions[key])
        if bound_kind == "min" and float(observed) < threshold:
            return False
        if bound_kind == "max" and float(observed) > threshold:
            return False

    if "hazard_zone_types_any" in conditions:
        allowed_types = set(conditions["hazard_zone_types_any"])
        zone_types = {z.hazard_type for z in matched_zones}
        if not (allowed_types & zone_types):
            return False

    if "hazard_zone_severities_any" in conditions:
        allowed_sevs = {str(s).upper() for s in conditions["hazard_zone_severities_any"]}
        zone_sevs = {z.severity.value for z in matched_zones}
        if not (allowed_sevs & zone_sevs):
            return False

    return True


def _dedupe_extend(target: list[str], items: list[str]) -> None:
    seen = set(target)
    for item in items:
        if item not in seen:
            seen.add(item)
            target.append(item)


def evaluate_advisory(
    cpcb_result: CPCBAQIResult,
    weather: WeatherObservation,
    matched_zones: list[MatchedHazardZone],
    rules: list[AdvisoryRule] | None = None,
    *,
    heat_alert: HeatAlertStatus | None = None,
    heat_level_cfg: HeatAlertLevelConfig | None = None,
    official_alerts: OfficialAlertStatus | None = None,
) -> AdvisoryResult:
    """Evaluate stressors, geofences, HAP alerts, and official alerts with topic deduplication."""
    active_rules = rules if rules is not None else load_rules()

    matched_rules = [
        rule
        for rule in active_rules
        if _rule_matches(
            rule.conditions,
            cpcb_aqi=cpcb_result.overall_aqi,
            weather=weather,
            matched_zones=matched_zones,
        )
    ]

    highest_status = SafetyStatus.SAFE
    for rule in matched_rules:
        if SAFETY_SEVERITY_ORDER[rule.severity] > SAFETY_SEVERITY_ORDER[highest_status]:
            highest_status = rule.severity
    for zone in matched_zones:
        if SAFETY_SEVERITY_ORDER[zone.severity] > SAFETY_SEVERITY_ORDER[highest_status]:
            highest_status = zone.severity
    if heat_alert is not None:
        if SAFETY_SEVERITY_ORDER[heat_alert.severity] > SAFETY_SEVERITY_ORDER[highest_status]:
            highest_status = heat_alert.severity
    if official_alerts is not None and official_alerts.status == "ACTIVE_ALERTS":
        for alert in official_alerts.alerts:
            hl = alert.headline.lower()
            alert_sev = (
                SafetyStatus.HIGH_RISK
                if ("red" in hl or "extreme" in hl or "severe" in hl)
                else (
                    SafetyStatus.UNHEALTHY
                    if ("orange" in hl or "heatwave" in hl or "heavy" in hl)
                    else SafetyStatus.CAUTION
                )
            )
            if SAFETY_SEVERITY_ORDER[alert_sev] > SAFETY_SEVERITY_ORDER[highest_status]:
                highest_status = alert_sev

    if highest_status != SafetyStatus.SAFE:
        effective_rules = [r for r in matched_rules if r.severity != SafetyStatus.SAFE]
    else:
        effective_rules = matched_rules

    # Order rules so primary stressor rules (air_quality/heat_uv/compound) take topic priority
    # over secondary geofence rules when deduplicating overlapping dietary advice.
    priority_order = {"compound": 0, "air_quality": 1, "heat_uv": 2, "monsoon_vector": 3, "geofence": 4}
    ordered_rules = sorted(
        effective_rules,
        key=lambda r: (
            priority_order.get(r.category, 5),
            -SAFETY_SEVERITY_ORDER[r.severity],
        ),
    )

    precautions: list[str] = []
    dietary_guidance: list[str] = []
    matched_rule_ids: list[str] = []
    reference_basis: list[str] = []
    seen_dietary_topics: set[str] = set()

    for rule in ordered_rules:
        matched_rule_ids.append(rule.rule_id)
        _dedupe_extend(precautions, rule.precautions)
        if rule.dietary_topic and rule.dietary_topic in seen_dietary_topics:
            pass  # Skip overlapping dietary advice for the same stressor topic.
        else:
            if rule.dietary_topic:
                seen_dietary_topics.add(rule.dietary_topic)
            _dedupe_extend(dietary_guidance, rule.dietary_hydration_guidance)
        _dedupe_extend(reference_basis, rule.reference_basis)

    # Merge Ahmedabad / city Heat Action Plan alert guidance (deduplicating heat_electrolytes).
    if heat_alert is not None and heat_level_cfg is not None and heat_alert.level != HAPAlertLevel.WHITE:
        matched_rule_ids.append(f"HAP_{heat_alert.level.value}")
        _dedupe_extend(precautions, heat_level_cfg.precautions)
        if "heat_electrolytes" not in seen_dietary_topics:
            seen_dietary_topics.add("heat_electrolytes")
            _dedupe_extend(dietary_guidance, heat_level_cfg.dietary_hydration_guidance)
        _dedupe_extend(reference_basis, [heat_alert.plan_name])

    # Merge active official IMD / NDMA SACHET CAP alerts if present.
    if official_alerts is not None and official_alerts.status == "ACTIVE_ALERTS":
        matched_rule_ids.append("OFFICIAL_CAP_ALERT")
        for alert in official_alerts.alerts[:3]:
            _dedupe_extend(
                precautions,
                [f"Official IMD/SACHET Alert: {alert.headline}"],
            )
        _dedupe_extend(reference_basis, [official_alerts.source])

    if matched_zones and not any(r.category == "geofence" for r in effective_rules):
        zone_names = ", ".join(z.name for z in matched_zones)
        _dedupe_extend(
            precautions,
            [
                f"Inside flagged hazard zone(s): {zone_names}. Minimize exposure and reroute if possible."
            ],
        )
        _dedupe_extend(reference_basis, ["EpiHealth Geofence Hazard Protocol"])

    if not cpcb_result.meets_cpcb_min_criteria and cpcb_result.status_note:
        _dedupe_extend(precautions, [cpcb_result.status_note])

    if not effective_rules and not matched_zones and (heat_alert is None or heat_alert.level == HAPAlertLevel.WHITE):
        _dedupe_extend(
            precautions,
            ["No acute environmental hazards detected; follow standard daily outdoor precautions."],
        )
        _dedupe_extend(
            dietary_guidance,
            ["Maintain regular hydration with clean water and balanced vegetarian seasonal produce."],
        )
        _dedupe_extend(reference_basis, ["ICMR-NIN Dietary Guidelines for Indians"])

    return AdvisoryResult(
        zone_safety_status=highest_status,
        precautions=precautions,
        dietary_hydration_guidance=dietary_guidance,
        matched_rule_ids=matched_rule_ids,
        reference_basis=reference_basis,
        matched_hazard_zones=matched_zones,
    )
