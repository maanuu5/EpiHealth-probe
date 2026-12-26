"""Conflict-resolved Day + Home-Aware Night deterministic planner."""

from __future__ import annotations

from statistics import mean

from epihealth_probe.planner.config import (
    PlannerThresholds,
    classify_heat,
    classify_pm25,
)
from epihealth_probe.planner.models import (
    ActionCategory,
    DataStatus,
    HazardLevel,
    HomeProfile,
    HourlyForecast,
    PlanStep,
    TimeBlock,
    WindowGuidance,
    CoolingType,
)

INDOOR_ESTIMATE_NOTE = "Indoor room heat is an estimate based on your home setup (no room sensor)."
MISSING_AIR_NOTE = "Air quality data is unavailable; this step is based on temperature only."
MISSING_TEMP_NOTE = "Temperature data is unavailable; this step is based on air quality only."
MISSING_BOTH_NOTE = "Both forecast temperature and air quality are unavailable for this block."

_BLOCK_LABELS: dict[TimeBlock, str] = {
    TimeBlock.MORNING: "Morning (05:00-11:00)",
    TimeBlock.MIDDAY: "Midday (11:00-17:00)",
    TimeBlock.EVENING: "Evening (17:00-21:00)",
    TimeBlock.NIGHT: "Night (21:00-05:00)",
}


def _effective_temp(h: HourlyForecast) -> float | None:
    if h.apparent_temp_c is not None:
        return h.apparent_temp_c
    return h.temp_c


def partition_hours(hours: list[HourlyForecast]) -> dict[TimeBlock, list[HourlyForecast]]:
    """Partition 48h or 24h forecast hours into Morning, Midday, Evening, and tonight's Night."""
    has_tomorrow_early = any(h.day_offset == 1 and 0 <= h.hour <= 4 for h in hours)

    morning = [h for h in hours if h.day_offset == 0 and 5 <= h.hour <= 10]
    midday = [h for h in hours if h.day_offset == 0 and 11 <= h.hour <= 16]
    evening = [h for h in hours if h.day_offset == 0 and 17 <= h.hour <= 20]

    if has_tomorrow_early:
        night = [
            h
            for h in hours
            if (h.day_offset == 0 and 21 <= h.hour <= 23)
            or (h.day_offset == 1 and 0 <= h.hour <= 4)
        ]
    else:
        night = [
            h for h in hours if h.day_offset == 0 and (h.hour >= 21 or h.hour <= 4)
        ]

    return {
        TimeBlock.MORNING: morning,
        TimeBlock.MIDDAY: midday,
        TimeBlock.EVENING: evening,
        TimeBlock.NIGHT: night,
    }


def compute_best_outdoor_window(
    hours: list[HourlyForecast],
    thresholds: PlannerThresholds,
) -> tuple[list[int] | None, str | None]:
    """Find the safest 2-hour contiguous daytime window (05:00-20:00) minimizing combined risk."""
    day_hours = sorted(
        (h for h in hours if h.day_offset == 0 and 5 <= h.hour <= 20),
        key=lambda item: item.hour,
    )
    scores_by_hour: dict[int, float] = {}
    pm_scale = max(1.0, thresholds.pm25_high_max)

    for item in day_hours:
        eff_t = _effective_temp(item)
        if eff_t is None and item.pm25_ugm3 is None:
            continue
        heat_norm = (
            max(0.0, min(2.0, (eff_t - 20.0) / 25.0)) if eff_t is not None else 0.5
        )
        air_norm = (
            max(0.0, min(2.0, item.pm25_ugm3 / pm_scale))
            if item.pm25_ugm3 is not None and item.pm25_ugm3 >= 0
            else 0.5
        )
        scores_by_hour[item.hour] = 0.5 * heat_norm + 0.5 * air_norm

    if not scores_by_hour:
        return None, None

    sorted_hours = sorted(scores_by_hour)
    contiguous_pairs = [
        (h, h + 1) for h in sorted_hours if (h + 1) in scores_by_hour
    ]
    if contiguous_pairs:
        best_h1, best_h2 = min(
            contiguous_pairs,
            key=lambda pair: (scores_by_hour[pair[0]] + scores_by_hour[pair[1]]) / 2.0,
        )
        return [best_h1, best_h2], f"{best_h1:02d}:00-{best_h2 + 1:02d}:00"

    best_single = min(sorted_hours, key=lambda h: scores_by_hour[h])
    return [best_single], f"{best_single:02d}:00-{best_single + 1:02d}:00"


def _build_daytime_step(
    block: TimeBlock,
    block_hours: list[HourlyForecast],
    thresholds: PlannerThresholds,
    *,
    best_hours: list[int] | None,
    best_window_label: str | None,
) -> PlanStep:
    temps = [t for h in block_hours if (t := _effective_temp(h)) is not None]
    pms = [h.pm25_ugm3 for h in block_hours if h.pm25_ugm3 is not None and h.pm25_ugm3 >= 0]

    peak_temp = max(temps) if temps else None
    peak_pm = max(pms) if pms else None

    heat_level = classify_heat(peak_temp, thresholds)
    air_level = classify_pm25(peak_pm, thresholds)
    window_ref = best_window_label or "cooler low-traffic hours"

    confidence_notes: list[str] = []
    if heat_level == HazardLevel.MISSING and air_level == HazardLevel.MISSING:
        return PlanStep(
            step_id=f"step_{block.value}",
            block=block,
            category=ActionCategory.NORMAL_OUTDOOR,
            action="Follow local conditions calmly; avoid peak sun if hot or busy roads if hazy.",
            reason=f"{_BLOCK_LABELS[block]} forecast values are unavailable.",
            window_guidance=WindowGuidance.BRIEF_VENT_ONLY,
            heat_level=heat_level,
            air_level=air_level,
            best_window_hours=best_hours,
            confidence_note=MISSING_BOTH_NOTE,
            fallback_available=True,
        )

    if air_level == HazardLevel.MISSING:
        confidence_notes.append(MISSING_AIR_NOTE)
    if heat_level == HazardLevel.MISSING:
        confidence_notes.append(MISSING_TEMP_NOTE)

    heat_severe = heat_level in {HazardLevel.HIGH, HazardLevel.EXTREME}
    air_severe = air_level in {HazardLevel.HIGH, HazardLevel.EXTREME}

    if heat_severe and air_severe:
        category = ActionCategory.CONFLICT_HEAT_AND_AIR
        if block == TimeBlock.MIDDAY:
            window_guidance = WindowGuidance.CLOSE
            action = (
                f"Stay indoors with windows closed and shaded during midday heat and smog; "
                f"shift essential errands to {window_ref}."
            )
            reason = (
                f"Both heat (~{peak_temp:.0f} C) and PM2.5 (~{peak_pm:.0f} ug/m3) are {heat_level.value}/{air_level.value}, "
                f"so opening windows now would trap heat and smoke."
            )
        else:
            window_guidance = WindowGuidance.BRIEF_VENT_ONLY
            mask_note = " Wear a well-fitted N95/KN95 mask outdoors." if air_level == HazardLevel.EXTREME else ""
            action = (
                f"Use the cleanest outdoor window ({window_ref}) for urgent errands and brief 10-15 min airing, "
                f"then keep windows closed.{mask_note}"
            )
            reason = (
                f"Heat (~{peak_temp:.0f} C) and PM2.5 (~{peak_pm:.0f} ug/m3) overlap, so keep ventilation brief "
                f"during the safest hour rather than leaving windows wide open."
            )
    elif heat_severe:
        category = ActionCategory.AVOID_MIDDAY_HEAT
        if block == TimeBlock.MIDDAY:
            window_guidance = WindowGuidance.CLOSE
            action = (
                f"Close sunlit windows and curtains, pause heavy outdoor work, and drink water regularly; "
                f"move outdoor tasks to {window_ref}."
            )
            temp_desc = f"~{peak_temp:.0f} C" if peak_temp is not None else "high"
            reason = f"Midday heat reaches {temp_desc} ({heat_level.value} risk), while outdoor air is relatively manageable."
        else:
            window_guidance = WindowGuidance.OPEN
            action = (
                f"Handle outdoor errands early or late around {window_ref} and air out rooms while air is cooler."
            )
            reason = "Outdoor temperatures are easing in this block and air quality stays acceptable for ventilation."
    elif air_severe:
        category = ActionCategory.LIMIT_EXERTION_AIR
        window_guidance = WindowGuidance.CLOSE
        mask_cue = "wear a well-fitted N95/KN95 mask if stepping out." if air_level == HazardLevel.EXTREME else "avoid heavy outdoor exertion near traffic."
        pm_desc = f"~{peak_pm:.0f} ug/m3" if peak_pm is not None else "elevated"
        action = f"Keep windows closed during pollution peaks and {mask_cue}"
        reason = f"PM2.5 is {air_level.value} ({pm_desc}); closing windows reduces indoor particle buildup."
    else:
        category = ActionCategory.NORMAL_OUTDOOR
        window_guidance = WindowGuidance.OPEN
        action = f"Normal outdoor activity is reasonable; best window is {window_ref}. Keep rooms cross-ventilated."
        if heat_level == HazardLevel.MODERATE or air_level == HazardLevel.MODERATE:
            reason = "Conditions are moderate overall; stay hydrated and avoid lingering near heavy traffic."
        else:
            reason = "Both temperature and air quality remain low risk during this block."

    if any(
        (h.temp_status == DataStatus.ESTIMATED or h.pm25_status == DataStatus.ESTIMATED)
        for h in block_hours
    ):
        confidence_notes.append("Hourly plan values are forecast estimates.")

    return PlanStep(
        step_id=f"step_{block.value}",
        block=block,
        category=category,
        action=action,
        reason=reason,
        window_guidance=window_guidance,
        heat_level=heat_level,
        air_level=air_level,
        best_window_hours=best_hours,
        confidence_note=" ".join(confidence_notes) if confidence_notes else None,
        fallback_available=True,
    )


def _build_night_step(
    night_hours: list[HourlyForecast],
    home: HomeProfile,
    thresholds: PlannerThresholds,
) -> PlanStep:
    outdoor_temps = [
        t
        for h in night_hours
        if (t := (h.temp_c if h.temp_c is not None else h.apparent_temp_c)) is not None
    ]
    humidities = [h.humidity_pct for h in night_hours if h.humidity_pct is not None]
    pms = [h.pm25_ugm3 for h in night_hours if h.pm25_ugm3 is not None and h.pm25_ugm3 >= 0]

    base_temp = mean(outdoor_temps) if outdoor_temps else None
    avg_humidity = mean(humidities) if humidities else None
    peak_pm = max(pms) if pms else None
    air_level = classify_pm25(peak_pm, thresholds)

    offset = 0.0
    if home.top_floor:
        offset += thresholds.top_floor_offset_c
    if home.metal_roof:
        offset += thresholds.metal_roof_offset_c
    offset = min(offset, thresholds.max_indoor_offset_c)

    estimated_indoor = round(base_temp + offset, 1) if base_temp is not None else None
    air_poor = air_level in {HazardLevel.HIGH, HazardLevel.EXTREME}
    notes: list[str] = [INDOOR_ESTIMATE_NOTE]

    if estimated_indoor is None:
        heat_level = HazardLevel.MISSING
        notes.append(MISSING_TEMP_NOTE)
        if air_level == HazardLevel.MISSING:
            notes.append(MISSING_AIR_NOTE)
        window_guidance = WindowGuidance.CLOSE if air_poor else WindowGuidance.BRIEF_VENT_ONLY
        category = ActionCategory.NIGHT_COOL_SLEEP
        action = "Keep sleeping area hydrated and breathable; ventilate briefly only if outdoor air feels clean."
        reason = "Overnight outdoor temperature data is unavailable."
    else:
        if estimated_indoor >= thresholds.dangerous_fan_indoor_c:
            heat_level = HazardLevel.EXTREME
        elif estimated_indoor >= 34.0:
            heat_level = HazardLevel.HIGH
        elif estimated_indoor > thresholds.warm_night_c:
            heat_level = HazardLevel.MODERATE
        else:
            heat_level = HazardLevel.LOW

        if estimated_indoor >= thresholds.dangerous_fan_indoor_c:
            category = ActionCategory.NIGHT_EXTREME_HEAT
            window_guidance = WindowGuidance.CLOSE if air_poor else WindowGuidance.BRIEF_VENT_ONLY
            lower_cue = (
                " Move sleeping bedding to a cooler lower room if available."
                if (home.top_floor or home.metal_roof)
                else ""
            )
            if home.cooling == CoolingType.AC:
                action = (
                    f"Estimated room heat is ~{estimated_indoor:.1f} C: keep AC running on a steady moderate setting "
                    f"with windows shut, and cool skin with wet cloths if power dips.{lower_cue}"
                )
            else:
                action = (
                    f"Estimated room heat is ~{estimated_indoor:.1f} C: do NOT rely on an electric fan alone "
                    f"(above 40 C it blows hot air and increases heat strain). Use cool wet-cloth sponging, "
                    f"sip water, and seek a cooled space if possible.{lower_cue}"
                )
            reason = (
                f"Estimated indoor night temperature reaches ~{estimated_indoor:.1f} C "
                f"(outdoor ~{base_temp:.1f} C plus +{offset:.1f} C home heat retention)."
            )
        elif estimated_indoor > thresholds.warm_night_c:
            category = ActionCategory.NIGHT_COOL_SLEEP
            window_guidance = WindowGuidance.CLOSE if air_poor else WindowGuidance.OPEN
            lower_cue = (
                " Consider sleeping on a lower floor away from trapped roof heat."
                if (home.top_floor or home.metal_roof)
                else ""
            )
            if home.cooling == CoolingType.AC:
                action = (
                    f"Estimated room heat is ~{estimated_indoor:.1f} C: use AC at a steady 26-27 C setting "
                    f"and keep windows shut overnight.{lower_cue}"
                )
            elif home.cooling == CoolingType.EVAPORATIVE_COOLER:
                if avg_humidity is not None and avg_humidity >= thresholds.evap_high_humidity_pct:
                    action = (
                        f"Estimated room heat is ~{estimated_indoor:.1f} C with high humidity ({avg_humidity:.0f}%): "
                        f"evaporative cooling will feel muggy and less effective; add damp-cloth skin cooling and "
                        f"light cotton bedding.{lower_cue}"
                    )
                else:
                    action = (
                        f"Estimated room heat is ~{estimated_indoor:.1f} C: run evaporative cooler with fresh water "
                        f"and crack a leeward outlet unless outdoor air is smoky.{lower_cue}"
                    )
            elif home.cooling == CoolingType.FAN:
                vent_phrase = (
                    "keep windows shut and sponge neck/wrists before sleep"
                    if air_poor
                    else "pair fan with cross-ventilation"
                )
                action = (
                    f"Estimated room heat is ~{estimated_indoor:.1f} C: use electric fan and {vent_phrase}.{lower_cue}"
                )
            else:
                vent_phrase = (
                    "keep windows shut against poor air"
                    if air_poor
                    else "keep bedroom windows open for night breeze"
                )
                action = (
                    f"Estimated room heat is ~{estimated_indoor:.1f} C with no mechanical cooling: "
                    f"take a cool bath/wipe-down before bed, use cotton sheets, and {vent_phrase}.{lower_cue}"
                )
            reason = f"Warm overnight conditions (~{estimated_indoor:.1f} C estimated indoor) can disturb recovery sleep."
        else:
            category = ActionCategory.NIGHT_COOL_SLEEP
            window_guidance = WindowGuidance.CLOSE if air_poor else WindowGuidance.OPEN
            if air_poor:
                action = "Overnight temperature is comfortable (~{:.1f} C estimated), but keep windows closed due to high night PM2.5.".format(
                    estimated_indoor
                )
                reason = "Night air pollution remains elevated even though temperatures have cooled."
            else:
                action = f"Comfortable night (~{estimated_indoor:.1f} C estimated indoor): open windows for cool natural air before sleep."
                reason = "Night temperatures stay below 26 C indoors with acceptable outdoor air."

    power_cut_action: str | None = None
    if home.frequent_power_cuts:
        air_vent_clause = (
            "keep windows closed during smoke and vent only briefly if outdoor air clears."
            if air_poor
            else "cross-ventilate opposite windows when outdoor breeze cools."
        )
        power_cut_action = (
            "Power-cut backup: keep drinking water bedside, sponge neck/wrists with a cool wet cloth, "
            f"sleep on breathable cotton bedding in the coolest room, and {air_vent_clause}"
        )

    return PlanStep(
        step_id="step_night",
        block=TimeBlock.NIGHT,
        category=category,
        action=action,
        reason=reason,
        window_guidance=window_guidance,
        heat_level=heat_level,
        air_level=air_level,
        best_window_hours=None,
        power_cut_action=power_cut_action,
        confidence_note=" ".join(notes),
        fallback_available=True,
    )


def build_daily_plan_steps(
    hours: list[HourlyForecast],
    home: HomeProfile,
    thresholds: PlannerThresholds,
) -> tuple[list[PlanStep], str | None]:
    """Generate the 4 conflict-resolved blocks (Morning, Midday, Evening, Night) + best window."""
    partitioned = partition_hours(hours)
    best_hours, best_label = compute_best_outdoor_window(hours, thresholds)

    steps: list[PlanStep] = [
        _build_daytime_step(
            TimeBlock.MORNING,
            partitioned[TimeBlock.MORNING],
            thresholds,
            best_hours=best_hours,
            best_window_label=best_label,
        ),
        _build_daytime_step(
            TimeBlock.MIDDAY,
            partitioned[TimeBlock.MIDDAY],
            thresholds,
            best_hours=best_hours,
            best_window_label=best_label,
        ),
        _build_daytime_step(
            TimeBlock.EVENING,
            partitioned[TimeBlock.EVENING],
            thresholds,
            best_hours=best_hours,
            best_window_label=best_label,
        ),
        _build_night_step(
            partitioned[TimeBlock.NIGHT],
            home,
            thresholds,
        ),
    ]
    return steps, best_label
