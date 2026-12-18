"""Deterministic rule-based preventive health and dietary/hydration advisor."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from epihealth_probe.models import (
    SAFETY_SEVERITY_ORDER,
    AdvisoryResult,
    CPCBAQIResult,
    MatchedHazardZone,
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
            )
        )
    return rules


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
) -> AdvisoryResult:
    """Evaluate environmental stressors and geofences against deterministic rules."""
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

    # Escalate safety status across matched rules and matched hazard zones.
    highest_status = SafetyStatus.SAFE
    for rule in matched_rules:
        if SAFETY_SEVERITY_ORDER[rule.severity] > SAFETY_SEVERITY_ORDER[highest_status]:
            highest_status = rule.severity
    for zone in matched_zones:
        if SAFETY_SEVERITY_ORDER[zone.severity] > SAFETY_SEVERITY_ORDER[highest_status]:
            highest_status = zone.severity

    # Suppress SAFE baseline wording if any adverse rule or hazard zone triggered.
    if highest_status != SafetyStatus.SAFE:
        effective_rules = [r for r in matched_rules if r.severity != SafetyStatus.SAFE]
    else:
        effective_rules = matched_rules

    precautions: list[str] = []
    dietary_guidance: list[str] = []
    matched_rule_ids: list[str] = []
    reference_basis: list[str] = []

    for rule in effective_rules:
        matched_rule_ids.append(rule.rule_id)
        _dedupe_extend(precautions, rule.precautions)
        _dedupe_extend(dietary_guidance, rule.dietary_hydration_guidance)
        _dedupe_extend(reference_basis, rule.reference_basis)

    # Ensure generic matched hazard zones still produce an explicit alert even if unnamed in rules.
    if matched_zones and not any(r.category == "geofence" for r in effective_rules):
        zone_names = ", ".join(z.name for z in matched_zones)
        _dedupe_extend(
            precautions,
            [f"Inside flagged hazard zone(s): {zone_names}. Minimize exposure and reroute if possible."],
        )
        _dedupe_extend(reference_basis, ["EpiHealth Geofence Hazard Protocol"])

    if not effective_rules and not matched_zones:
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
