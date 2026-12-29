"""Deterministic 'I Can't Do This' fallback engine with hard safety floor."""

from __future__ import annotations

from epihealth_probe.planner.models import (
    ActionCategory,
    BarrierReason,
    FallbackOutcome,
    FallbackRequest,
    HazardLevel,
)

SALT_FLUID_CAVEAT = "Follow your doctor's limits if you are on fluid or salt restrictions."

HEAT_DANGER_SIGNS: list[str] = [
    "Confusion, disorientation, or slurred speech -> stop immediately, cool the body, and contact local emergency services.",
    "Fainting, severe dizziness, or loss of consciousness -> move to shade/cool area, cool skin with wet cloths, and contact local emergency services.",
    "Hot flushed skin with nausea, vomiting, or rapid pulse -> stop work at once and get medical help quickly.",
]

AIR_DANGER_SIGNS: list[str] = [
    "Shortness of breath, persistent wheezing, or chest tightness not easing with rest -> move indoors immediately and contact local emergency services.",
    "Bluish lips/nails or severe coughing fits in someone with asthma/heart disease -> use prescribed reliever inhaler if available and seek urgent medical care.",
]


def _format_hours_hint(hours: list[int] | None) -> str:
    if not hours:
        return "the coolest, cleanest hours"
    if len(hours) >= 2:
        return f"{hours[0]:02d}:00-{hours[-1] + 1:02d}:00"
    return f"{hours[0]:02d}:00-{hours[0] + 1:02d}:00"


def evaluate_fallback(req: FallbackRequest) -> FallbackOutcome:
    """Return realistic next-best action, or hard safety floor with offline danger signs."""
    hours_hint = _format_hours_hint(req.best_window_hours)

    # Hard safety floor 1: Extreme daytime heat without ability to leave/shade/hydrate
    if (
        req.heat_level == HazardLevel.EXTREME
        and req.category in {ActionCategory.AVOID_MIDDAY_HEAT, ActionCategory.CONFLICT_HEAT_AND_AIR}
        and req.reason in {BarrierReason.WORK, BarrierReason.NO_SHADE, BarrierReason.NO_WATER}
    ):
        extra = (
            f" Check nearby public drinking-water points if available. {SALT_FLUID_CAVEAT}"
            if req.reason == BarrierReason.NO_WATER
            else f" Drink cool safe water or ORS every 20-30 minutes. {SALT_FLUID_CAVEAT}"
        )
        return FallbackOutcome(
            original_step_id=req.step_id,
            reason=req.reason,
            safe_option_available=False,
            next_best_action=(
                "There is no fully safe option to stay exposed in extreme heat. Take 10-15 minute breaks every hour "
                f"in any available shadow or indoors, wet your head, neck, and wrists with cloth.{extra}"
            ),
            explanation=(
                "Extreme heat exceeds what shade breaks or light hydration alone can neutralize during sustained exposure."
            ),
            show_danger_signs=True,
            danger_signs=list(HEAT_DANGER_SIGNS),
        )

    # Hard safety floor 2: Night indoor extreme heat >= 40 C without power/cost/room escape
    if (
        req.category == ActionCategory.NIGHT_EXTREME_HEAT
        and req.reason in {BarrierReason.NO_POWER, BarrierReason.COST, BarrierReason.CANNOT_LEAVE_ROOM}
    ):
        return FallbackOutcome(
            original_step_id=req.step_id,
            reason=req.reason,
            safe_option_available=False,
            next_best_action=(
                "Indoor heat above 40 C carries serious overnight heat-strain risk. Soak a towel or cloth in cool water "
                f"to drape over neck and chest, sleep on a dampened cotton sheet on the floor if safe, sip water slowly, "
                f"and move temporarily to any cooler ground-floor space if possible. {SALT_FLUID_CAVEAT}"
            ),
            explanation=(
                "Electric fans alone do not protect above 40 C indoor air; evaporative skin cooling and monitoring danger signs are essential."
            ),
            show_danger_signs=True,
            danger_signs=list(HEAT_DANGER_SIGNS),
        )

    # Hard safety floor 3: Extreme outdoor air pollution during unavoidable work/cost constraint
    if (
        req.air_level == HazardLevel.EXTREME
        and req.category in {ActionCategory.LIMIT_EXERTION_AIR, ActionCategory.CONFLICT_HEAT_AND_AIR}
        and req.reason in {BarrierReason.WORK, BarrierReason.COST}
    ):
        mask_alt = (
            "use a clean multi-layer tightly tied cloth or scarf if an N95/KN95 is unaffordable, and wash face/rinse mouth after breaks."
            if req.reason == BarrierReason.COST
            else "wear the tightest fitting N95/KN95 available, keep heavy lifting breaks in enclosed or low-traffic spots, and pace breathing."
        )
        return FallbackOutcome(
            original_step_id=req.step_id,
            reason=req.reason,
            safe_option_available=False,
            next_best_action=(
                f"Sustained outdoor exposure in extreme pollution has no risk-free workaround: {mask_alt} "
                f"Shift peak exertion to {hours_hint} wherever duties allow."
            ),
            explanation="Extreme PM2.5 penetrates deep airways during heavy breathing; pause immediately if chest tightness starts.",
            show_danger_signs=True,
            danger_signs=list(AIR_DANGER_SIGNS),
        )

    # Realistic backup rules across every (ActionCategory, BarrierReason) pair
    next_best, explanation = _lookup_realistic_backup(req, hours_hint)
    return FallbackOutcome(
        original_step_id=req.step_id,
        reason=req.reason,
        safe_option_available=True,
        next_best_action=next_best,
        explanation=explanation,
        show_danger_signs=False,
        danger_signs=[],
    )


def _lookup_realistic_backup(req: FallbackRequest, hours_hint: str) -> tuple[str, str]:
    cat = req.category
    reason = req.reason

    specific: dict[tuple[ActionCategory, BarrierReason], tuple[str, str]] = {
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.WORK): (
            "Outdoor heat and air risks are currently low. Carry out work duties at a normal comfortable pace and keep drinking water handy.",
            "Current conditions do not require shifting outdoor work hours.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.NO_SHADE): (
            "Temperatures are mild right now, so occasional sun exposure is manageable; take normal rest breaks as comfortable.",
            "Sun heat is within safe range for this window.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.NO_WATER): (
            "Carry a reusable water bottle when convenient or use nearby drinking-water points before exertion picks up later.",
            "Heat strain is low now, so simple regular hydration is enough.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.NO_POWER): (
            "Natural cross-ventilation works well right now since outdoor temperatures and air quality are mild.",
            "Open windows provide comfortable airflow without needing electricity.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.COST): (
            "No special gear or cooling is needed during this mild window; simple fresh air and regular drinking water are enough.",
            "Conditions stay comfortable with zero-cost everyday habits.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.CAREGIVING): (
            "Keep family members comfortable indoors or in light fresh air; short errands can wait or run whenever convenient.",
            "Weather and air remain mild across this block.",
        ),
        (ActionCategory.NORMAL_OUTDOOR, BarrierReason.CANNOT_LEAVE_ROOM): (
            "Open windows for fresh natural airflow while outdoor air and temperature are comfortable.",
            "Room ventilation gives fresh air without needing to step outside.",
        ),
        (ActionCategory.AVOID_MIDDAY_HEAT, BarrierReason.WORK): (
            f"Do heavier tasks before 11:00 or during {hours_hint}, rest 10 min in shade each hour, "
            f"and sip water or ORS/salted chaas every 30 min. {SALT_FLUID_CAVEAT}",
            "Shifting peak physical exertion even partially lowers core heat strain.",
        ),
        (ActionCategory.AVOID_MIDDAY_HEAT, BarrierReason.NO_SHADE): (
            "Wear a damp cotton scarf/cap over head and neck, face away from direct sun when stationary, "
            "and use brief indoor shelter (bus shelter/shop awning) every 30-45 minutes.",
            "Head/neck evaporative cooling slows heat buildup when permanent shade is absent.",
        ),
        (ActionCategory.AVOID_MIDDAY_HEAT, BarrierReason.NO_WATER): (
            "Locate the nearest public piyau/water point before stepping out, fill two reusable bottles beforehand, "
            f"or add oral rehydration / salted lemon water when water returns. {SALT_FLUID_CAVEAT}",
            "Pre-hydrating before leaving avoids dehydration gaps mid-shift.",
        ),
        (ActionCategory.AVOID_MIDDAY_HEAT, BarrierReason.CAREGIVING): (
            f"Keep infants and older relatives in the coolest shaded corner with wet-cloth wipe-downs; run errands during {hours_hint}.",
            "Dependable indoor/shade cooling protects vulnerable family members without leaving them unattended.",
        ),
        (ActionCategory.LIMIT_EXERTION_AIR, BarrierReason.WORK): (
            f"Step one street back from heavy vehicle exhaust lanes, pace walking speed, and run heavy errands during {hours_hint}.",
            "Moving even 15-30 meters off main arterial traffic cuts acute roadside particulate spikes.",
        ),
        (ActionCategory.LIMIT_EXERTION_AIR, BarrierReason.COST): (
            "Keep windows shut during rush-hour traffic peaks, cover nose/mouth with a clean folded cotton scarf near dust, and rinse throat/face indoors.",
            "Low-cost source avoidance and damp indoor dusting reduce particulate exposure without paid filters.",
        ),
        (ActionCategory.LIMIT_EXERTION_AIR, BarrierReason.CANNOT_LEAVE_ROOM): (
            "Seal large door gaps with a rolled damp towel during rush-hour spikes and avoid burning incense, mosquito coils, or smoke indoors.",
            "Stopping indoor smoke sources prevents particle levels from rising higher inside closed rooms.",
        ),
        (ActionCategory.CONFLICT_HEAT_AND_AIR, BarrierReason.WORK): (
            f"Work outside main traffic during {hours_hint}, rest in a shaded room away from busy roads, and hydrate frequently. {SALT_FLUID_CAVEAT}",
            "Separating physical exertion from combined peak heat and exhaust keeps strain lower.",
        ),
        (ActionCategory.CONFLICT_HEAT_AND_AIR, BarrierReason.NO_POWER): (
            f"Keep sunlit windows shaded closed at midday, sponge wrists/neck with cool water, and open windows briefly only during {hours_hint}.",
            "Blocking solar gain indoors avoids pulling hot polluted outdoor air inside.",
        ),
        (ActionCategory.NIGHT_COOL_SLEEP, BarrierReason.NO_POWER): (
            "Soak a cotton cloth in water to wipe neck and forehead before bed, sleep on cotton sheets near a cooler wall, and keep water within arm's reach.",
            "Evaporative skin cooling lowers body temperature steadily without electricity.",
        ),
        (ActionCategory.NIGHT_COOL_SLEEP, BarrierReason.COST): (
            "Take a cool water wash before sleeping, hang a damp cotton cloth near open airflow if outdoor air is safe, and drink cool water.",
            "Water-based cooling costs nothing extra and relieves trapped indoor warmth.",
        ),
        (ActionCategory.NIGHT_COOL_SLEEP, BarrierReason.CANNOT_LEAVE_ROOM): (
            "Clear bed clutter away from warm exterior walls, wipe floor tiles lightly before sleep if clean, and avoid heavy late meals.",
            "Small room airflow tweaks help dissipate retained heat when changing rooms is impossible.",
        ),
        (ActionCategory.NIGHT_EXTREME_HEAT, BarrierReason.NO_WATER): (
            "Prioritize remaining safe water for sipping small amounts regularly and seek a neighbor's or community water tap before nightfall.",
            "Hydration prevents heat exhaustion overnight even when cooling water is scarce.",
        ),
    }

    if (cat, reason) in specific:
        return specific[(cat, reason)]

    # Safe reason-based defaults ensuring complete (ActionCategory x BarrierReason) coverage
    reason_defaults: dict[BarrierReason, tuple[str, str]] = {
        BarrierReason.WORK: (
            f"Schedule the toughest tasks inside {hours_hint}, pace exertion in shorter intervals, and hydrate at breaks. {SALT_FLUID_CAVEAT}",
            "Adjusted timing reduces peak environmental load around fixed work duties.",
        ),
        BarrierReason.NO_SHADE: (
            "Use a light cap, umbrella, or wet cotton cloth on your neck and duck under nearby awnings/trees between steps.",
            "Portable head and neck shading lowers radiant heat exposure.",
        ),
        BarrierReason.COST: (
            "Rely on zero-cost measures: timing trips to cooler/cleaner hours, cool water cloth wipe-downs, and keeping curtains drawn.",
            "Timing and simple physical cooling work effectively without paid gear.",
        ),
        BarrierReason.NO_POWER: (
            "Use shade curtains, cool water sponging, and breathable cotton layers; open windows for 10 min only when outdoor air is safe.",
            "Passive cooling lowers indoor temperature safely without power.",
        ),
        BarrierReason.NO_WATER: (
            f"Carry filled water beforehand where possible, ask nearby community water points, and replenish fluids with ORS/salted water once available. {SALT_FLUID_CAVEAT}",
            "Planning water access prevents dehydration under heat stress.",
        ),
        BarrierReason.CAREGIVING: (
            f"Keep dependents in the coolest shaded room indoors with water nearby, and compress outside errands into {hours_hint}.",
            "Protects children and older adults while minimizing your outdoor time.",
        ),
        BarrierReason.CANNOT_LEAVE_ROOM: (
            "Draw curtains on sunny glass, stop indoor smoke sources, hydrate steadily, and wipe wrists/neck with cool water.",
            "Minimizes indoor heat gain and indoor air pollutants inside a single room.",
        ),
    }
    return reason_defaults[reason]
