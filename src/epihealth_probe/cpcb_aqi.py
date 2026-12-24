"""India CPCB National Air Quality Index (AQI) calculator.

Implements the official 6-band CPCB National AQI breakpoints and linear
interpolation formula:

    I_p = ((I_hi - I_lo) / (B_hi - B_lo)) * (C_p - B_lo) + I_lo

Continuous decimal boundary convention:
    Adjacent breakpoints share the exact boundary value (e.g., Band 1 ends at
    B_hi = 30 and Band 2 begins at B_lo = 30 for PM2.5). Band 1 covers
    [0, 30] inclusive, and each subsequent band k > 0 covers (B_lo, B_hi]
    so fractional concentrations like 30.6 ug/m3 map cleanly into Band 2
    without falling into an inter-integer gap. Concentrations exceeding the
    Severe band's upper bound are capped at 500 with `exceeds_scale=True`.
"""

from __future__ import annotations

from dataclasses import dataclass

from epihealth_probe.models import (
    CPCBAQIResult,
    CPCBSubIndex,
    DataSourceType,
    PollutantInputs,
)


@dataclass(frozen=True)
class BreakpointBand:
    b_lo: float
    b_hi: float
    i_lo: int
    i_hi: int
    category: str


AQI_CATEGORIES: list[tuple[int, int, str]] = [
    (0, 50, "Good"),
    (51, 100, "Satisfactory"),
    (101, 200, "Moderately Polluted"),
    (201, 300, "Poor"),
    (301, 400, "Very Poor"),
    (401, 500, "Severe"),
]

# Breakpoints: (B_lo, B_hi, I_lo, I_hi)
_RAW_BREAKPOINTS: dict[str, list[tuple[float, float, int, int]]] = {
    "pm25": [
        (0.0, 30.0, 0, 50),
        (30.0, 60.0, 51, 100),
        (60.0, 90.0, 101, 200),
        (90.0, 120.0, 201, 300),
        (120.0, 250.0, 301, 400),
        (250.0, 380.0, 401, 500),
    ],
    "pm10": [
        (0.0, 50.0, 0, 50),
        (50.0, 100.0, 51, 100),
        (100.0, 250.0, 101, 200),
        (250.0, 350.0, 201, 300),
        (350.0, 430.0, 301, 400),
        (430.0, 510.0, 401, 500),
    ],
    "no2": [
        (0.0, 40.0, 0, 50),
        (40.0, 80.0, 51, 100),
        (80.0, 180.0, 101, 200),
        (180.0, 280.0, 201, 300),
        (280.0, 400.0, 301, 400),
        (400.0, 520.0, 401, 500),
    ],
    "so2": [
        (0.0, 40.0, 0, 50),
        (40.0, 80.0, 51, 100),
        (80.0, 380.0, 101, 200),
        (380.0, 800.0, 201, 300),
        (800.0, 1600.0, 301, 400),
        (1600.0, 2400.0, 401, 500),
    ],
    "o3": [
        (0.0, 50.0, 0, 50),
        (50.0, 100.0, 51, 100),
        (100.0, 168.0, 101, 200),
        (168.0, 208.0, 201, 300),
        (208.0, 748.0, 301, 400),
        (748.0, 1000.0, 401, 500),
    ],
    "co": [
        (0.0, 1.0, 0, 50),
        (1.0, 2.0, 51, 100),
        (2.0, 10.0, 101, 200),
        (10.0, 17.0, 201, 300),
        (17.0, 34.0, 301, 400),
        (34.0, 50.0, 401, 500),
    ],
}

POLLUTANT_UNITS: dict[str, str] = {
    "pm25": "ug/m3",
    "pm10": "ug/m3",
    "no2": "ug/m3",
    "so2": "ug/m3",
    "o3": "ug/m3",
    "co": "mg/m3",
}

CPCB_BREAKPOINTS: dict[str, list[BreakpointBand]] = {
    param: [
        BreakpointBand(b_lo, b_hi, i_lo, i_hi, cat)
        for (b_lo, b_hi, i_lo, i_hi), (_, _, cat) in zip(bands, AQI_CATEGORIES)
    ]
    for param, bands in _RAW_BREAKPOINTS.items()
}


def co_ug_m3_to_mg_m3(co_ug_m3: float) -> float:
    """Convert carbon monoxide concentration from ug/m3 (Open-Meteo) to mg/m3 (CPCB)."""
    return co_ug_m3 / 1000.0


def category_for_aqi(aqi_value: int) -> str:
    """Return official CPCB category label for an integer AQI in [0, 500]."""
    clamped = max(0, min(500, aqi_value))
    for i_lo, i_hi, cat in AQI_CATEGORIES:
        if i_lo <= clamped <= i_hi:
            return cat
    return "Severe"


def compute_sub_index(
    parameter: str,
    concentration: float,
    *,
    averaging_period: str | None = None,
    source: str | None = None,
) -> CPCBSubIndex:
    """Compute the CPCB sub-index for a single pollutant concentration."""
    if parameter not in CPCB_BREAKPOINTS:
        raise ValueError(f"Unsupported CPCB parameter: {parameter}")
    if concentration < 0:
        raise ValueError(f"Concentration for {parameter} cannot be negative: {concentration}")

    bands = CPCB_BREAKPOINTS[parameter]
    unit = POLLUTANT_UNITS[parameter]

    for idx, band in enumerate(bands):
        in_band = (
            band.b_lo <= concentration <= band.b_hi
            if idx == 0
            else band.b_lo < concentration <= band.b_hi
        )
        if in_band:
            raw = ((band.i_hi - band.i_lo) / (band.b_hi - band.b_lo)) * (
                concentration - band.b_lo
            ) + band.i_lo
            sub_idx = min(500, int(round(raw)))
            return CPCBSubIndex(
                parameter=parameter,
                concentration=concentration,
                unit=unit,
                sub_index=sub_idx,
                category=category_for_aqi(sub_idx),
                averaging_period=averaging_period,
                source=source,
                exceeds_scale=False,
            )

    # Concentration exceeds the highest Severe upper bound: cap at 500.
    return CPCBSubIndex(
        parameter=parameter,
        concentration=concentration,
        unit=unit,
        sub_index=500,
        category="Severe",
        averaging_period=averaging_period,
        source=source,
        exceeds_scale=True,
    )


def calculate_cpcb_aqi(
    pollutants: PollutantInputs,
    *,
    is_provisional: bool = False,
    averaging_periods: dict[str, str] | None = None,
    pollutant_sources: dict[str, str] | None = None,
    assessment_type: str = "Estimated Location AQI",
) -> CPCBAQIResult:
    """Calculate India CPCB National AQI, reporting overall AQI only if minimum criteria are met.

    Per CPCB guidelines, an overall AQI requires >= 3 pollutants including PM2.5 or PM10.
    When criteria are not met, individual pollutant sub-indices are still returned while
    overall_aqi, category, and prominent_pollutant remain None.
    """
    periods = averaging_periods or {}
    sources = pollutant_sources or {}
    sub_indices: dict[str, CPCBSubIndex] = {}
    for param in CPCB_BREAKPOINTS:
        val = getattr(pollutants, param)
        if val is not None and val >= 0:
            sub_indices[param] = compute_sub_index(
                param,
                float(val),
                averaging_period=periods.get(param),
                source=sources.get(param),
            )

    if not sub_indices:
        return CPCBAQIResult(
            overall_aqi=None,
            category=None,
            prominent_pollutant=None,
            sub_indices={},
            meets_cpcb_min_criteria=False,
            is_provisional=is_provisional,
            exceeds_scale=False,
            assessment_type=assessment_type,
            status_note="Overall AQI cannot be calculated: no valid pollutant readings available.",
        )

    meets_min = len(sub_indices) >= 3 and ("pm25" in sub_indices or "pm10" in sub_indices)
    any_exceeds = any(s.exceeds_scale for s in sub_indices.values())

    if not meets_min:
        return CPCBAQIResult(
            overall_aqi=None,
            category=None,
            prominent_pollutant=None,
            sub_indices=sub_indices,
            meets_cpcb_min_criteria=False,
            is_provisional=is_provisional,
            exceeds_scale=any_exceeds,
            assessment_type=assessment_type,
            status_note=(
                "Overall AQI cannot be calculated: CPCB requires at least 3 pollutants "
                "including PM2.5 or PM10 (individual pollutant sub-indices shown)."
            ),
        )

    prominent = max(sub_indices.values(), key=lambda s: s.sub_index)

    return CPCBAQIResult(
        overall_aqi=prominent.sub_index,
        category=category_for_aqi(prominent.sub_index),
        prominent_pollutant=prominent.parameter,
        sub_indices=sub_indices,
        meets_cpcb_min_criteria=True,
        is_provisional=is_provisional,
        exceeds_scale=any_exceeds,
        assessment_type=assessment_type,
        status_note=None,
    )


def describe_aqi_assessment(
    source: DataSourceType,
    aggregation_method: str | None = None,
) -> str:
    """Return a plain-language distinction between estimated location AQI and official station AQI."""
    if source == DataSourceType.OPENAQ_GROUND:
        if aggregation_method and "median" in aggregation_method:
            return "Estimated Location AQI (Multi-station Median, OpenAQ)"
        return "Estimated Location AQI (Multi-station IDW, OpenAQ)"
    if source == DataSourceType.HYBRID_OPENAQ_OPEN_METEO:
        return "Estimated Location AQI (Hybrid: OpenAQ Ground + Open-Meteo Fill)"
    if source == DataSourceType.OPEN_METEO_FALLBACK:
        return "Estimated Location AQI (Modeled Open-Meteo Fallback)"
    return "Air Quality Assessment Unavailable"
