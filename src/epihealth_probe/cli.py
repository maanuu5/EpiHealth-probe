"""CLI entry point for running the Stage 1 empirical environmental probe."""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from epihealth_probe.advisor import AdvisoryRule, evaluate_advisory, load_rules
from epihealth_probe.clients import (
    OpenAQClient,
    OpenMeteoClient,
    resolve_environmental_data,
)
from epihealth_probe.cpcb_aqi import calculate_cpcb_aqi, describe_aqi_assessment
from epihealth_probe.geofence import GeoZone, check_point, load_geojson_zones
from epihealth_probe.models import (
    DataSourceType,
    FreshnessStatus,
    ProbeCoordinate,
    ProbeLocationReport,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GEOJSON_PATH = REPO_ROOT / "data" / "ahmedabad_sample_zones.geojson"
DEFAULT_RULES_PATH = REPO_ROOT / "data" / "rules.json"

TARGET_COORDINATES: list[ProbeCoordinate] = [
    ProbeCoordinate(
        name="ahmedabad_navrangpura",
        label="Ahmedabad (Navrangpura / Ahmedabad University)",
        latitude=23.0369,
        longitude=72.5542,
    ),
    ProbeCoordinate(
        name="ahmedabad_center",
        label="Ahmedabad (Center)",
        latitude=23.0225,
        longitude=72.5714,
    ),
    ProbeCoordinate(
        name="delhi_central",
        label="Delhi (Central)",
        latitude=28.6139,
        longitude=77.2090,
    ),
    ProbeCoordinate(
        name="mumbai_bandra",
        label="Mumbai (Bandra)",
        latitude=19.0596,
        longitude=72.8295,
    ),
]


def probe_coordinate(
    coord: ProbeCoordinate,
    *,
    openaq_client: OpenAQClient,
    open_meteo_client: OpenMeteoClient,
    zones: list[GeoZone],
    rules: list[AdvisoryRule],
    now_utc: datetime | None = None,
) -> ProbeLocationReport:
    """Run the full Stage 1 pipeline for a single coordinate."""
    ref_now = now_utc or datetime.now(timezone.utc)
    pollutants, is_provisional, weather, provenance, stations = resolve_environmental_data(
        coord.latitude,
        coord.longitude,
        openaq_client=openaq_client,
        open_meteo_client=open_meteo_client,
        now_utc=ref_now,
    )
    cpcb_result = calculate_cpcb_aqi(
        pollutants,
        is_provisional=is_provisional,
        averaging_periods=provenance.averaging_periods,
        assessment_type=describe_aqi_assessment(
            provenance.air_quality_source,
            provenance.aggregation_method,
        ),
    )
    matched_zones = check_point(coord.latitude, coord.longitude, zones)
    advisory = evaluate_advisory(cpcb_result, weather, matched_zones, rules=rules)

    return ProbeLocationReport(
        coordinate=coord,
        timestamp_utc=ref_now,
        pollutants_used=pollutants,
        cpcb_aqi=cpcb_result,
        weather=weather,
        advisory=advisory,
        provenance=provenance,
        openaq_stations=stations,
    )


def _format_latency(prov) -> str:
    parts = []
    if prov.openaq_latency_ms is not None:
        parts.append(f"OAQ:{prov.openaq_latency_ms:.0f}")
    if prov.open_meteo_aq_latency_ms is not None:
        parts.append(f"OMAQ:{prov.open_meteo_aq_latency_ms:.0f}")
    if prov.open_meteo_weather_latency_ms is not None:
        parts.append(f"OMW:{prov.open_meteo_weather_latency_ms:.0f}")
    return " / ".join(parts) if parts else "n/a"


def render_probe_report(reports: list[ProbeLocationReport]) -> str:
    """Render empirical findings and sample provenance JSON into PROBE_REPORT.md."""
    run_ts = reports[0].timestamp_utc.isoformat() if reports else datetime.now(timezone.utc).isoformat()
    lines: list[str] = [
        "# EpiHealth Stage 1: Empirical Environmental Data Probe Report",
        "",
        f"- **Generated (UTC):** `{run_ts}`",
        "- **Scope:** OpenAQ v3 (<= 25 km radius, up to 5 closest recent stations) + Open-Meteo Air Quality (24h mean / 8h rolling max) + Open-Meteo Weather + Pure-Python GeoJSON Geofencing + Deterministic CPCB/IMD/ICMR-NIN Advisory Engine.",
        "",
        "## 1. Summary Comparison Table",
        "",
        "| Location | Coordinates | OpenAQ Stations (Total / Fresh / Stale / Inactive) | Latency ms (OAQ / OMAQ / OMW) | CPCB AQI (Category) | Open-Meteo US AQI | Prominent Pollutant | Source / Fallback | Safety Status |",
        "|---|---|---:|---:|---|---:|---|---|---|",
    ]

    for r in reports:
        p = r.provenance
        station_counts = (
            f"{p.openaq_stations_total} / {p.openaq_stations_fresh} / "
            f"{p.openaq_stations_stale} / {p.openaq_stations_inactive}"
        )
        cpcb_str = (
            f"{r.cpcb_aqi.overall_aqi} ({r.cpcb_aqi.category})"
            if r.cpcb_aqi.overall_aqi is not None
            else "unavailable (insufficient CPCB pollutants)"
        )
        if r.cpcb_aqi.is_provisional and r.cpcb_aqi.overall_aqi is not None:
            cpcb_str += " [provisional]"
        us_aqi_str = str(p.open_meteo_us_aqi) if p.open_meteo_us_aqi is not None else "n/a"
        prom = r.cpcb_aqi.prominent_pollutant or "n/a"
        source_str = p.air_quality_source.value
        if p.fallback_reason:
            source_str += f" ({p.fallback_reason})"

        lines.append(
            f"| {r.coordinate.name} | `{r.coordinate.latitude:.4f}, {r.coordinate.longitude:.4f}` | "
            f"{station_counts} | {_format_latency(p)} | {cpcb_str} | {us_aqi_str} | "
            f"`{prom}` | {source_str} | **{r.advisory.zone_safety_status.value}** |"
        )

    # 2. Empirical Data-Quality Findings
    total_locs = len(reports)
    fallback_locs = sum(
        1 for r in reports if r.provenance.air_quality_source == DataSourceType.OPEN_METEO_FALLBACK
    )
    fallback_pct = (fallback_locs / total_locs * 100.0) if total_locs else 0.0

    lines.extend(
        [
            "",
            "## 2. Empirical Data-Quality Findings",
            "",
            f"- **Fallback Rate:** {fallback_locs}/{total_locs} ({fallback_pct:.0f}%) probed coordinates fell back to Open-Meteo Air Quality.",
        ]
    )

    for r in reports:
        p = r.provenance
        queried = [s for s in r.openaq_stations if s.readings]
        fresh_params: set[str] = set()
        stale_params: set[str] = set()
        inactive_params: set[str] = set()
        max_age: float | None = None
        min_age: float | None = None

        for st in queried:
            for rd in st.readings:
                if rd.age_hours is not None:
                    max_age = rd.age_hours if max_age is None else max(max_age, rd.age_hours)
                    min_age = rd.age_hours if min_age is None else min(min_age, rd.age_hours)
                if rd.freshness == FreshnessStatus.FRESH:
                    fresh_params.add(rd.parameter)
                elif rd.freshness == FreshnessStatus.STALE:
                    stale_params.add(rd.parameter)
                else:
                    inactive_params.add(rd.parameter)

        cpcb_us_diff = (
            f"CPCB={r.cpcb_aqi.overall_aqi} vs. US_AQI={p.open_meteo_us_aqi}"
            if r.cpcb_aqi.overall_aqi is not None and p.open_meteo_us_aqi is not None
            else "n/a"
        )
        age_span = (
            f"min={min_age:.2f}h, max={max_age:.2f}h"
            if min_age is not None and max_age is not None
            else "no reading timestamps"
        )

        lines.extend(
            [
                f"### `{r.coordinate.name}` ({r.coordinate.label})",
                f"- **Weather Snapshot:** Temp `{r.weather.temperature_c}°C` (Apparent `{r.weather.apparent_temperature_c}°C`), Humidity `{r.weather.relative_humidity_pct}%`, Precip `{r.weather.precipitation_mm} mm`, UV `{r.weather.uv_index}`.",
                f"- **CPCB vs. US AQI:** {cpcb_us_diff} | Meets CPCB >=3 pollutant + PM rule: `{r.cpcb_aqi.meets_cpcb_min_criteria}` | Sub-indices: `{ {k: v.sub_index for k, v in r.cpcb_aqi.sub_indices.items()} }`.",
                f"- **OpenAQ Sensor Quality:** Queried `{len(queried)}` stations; fresh (`<=6h`) params={sorted(fresh_params)}, stale (`6-72h`) params={sorted(stale_params)}, inactive (`>72h`) params={sorted(inactive_params)}; reading age span: {age_span}.",
            ]
        )
        if p.fallback_reason:
            lines.append(f"- **Fallback Trigger:** {p.fallback_reason}")
        if p.warnings:
            lines.append(f"- **API / Normalization Warnings:** {'; '.join(p.warnings)}")
        if r.advisory.matched_hazard_zones:
            zone_list = ", ".join(
                f"{z.zone_id} ({z.hazard_type}, synthetic_demo={z.is_synthetic_demo})"
                for z in r.advisory.matched_hazard_zones
            )
            lines.append(f"- **Matched Geofence Zones:** {zone_list}")
        lines.append("")

    # 3. Sample Advisory & Provenance JSON for ahmedabad_navrangpura
    sample = next(
        (r for r in reports if r.coordinate.name == "ahmedabad_navrangpura"),
        reports[0] if reports else None,
    )
    if sample is not None:
        sample_payload = {
            "coordinate": sample.coordinate.model_dump(mode="json"),
            "timestamp_utc": sample.timestamp_utc.isoformat(),
            "pollutants_used": sample.pollutants_used.model_dump(mode="json"),
            "cpcb_aqi": sample.cpcb_aqi.model_dump(mode="json"),
            "weather": sample.weather.model_dump(mode="json"),
            "advisory": sample.advisory.model_dump(mode="json"),
            "provenance": sample.provenance.model_dump(mode="json"),
        }
        lines.extend(
            [
                "## 3. Sample Advisory & Provenance JSON (`ahmedabad_navrangpura`)",
                "",
                "```json",
                json.dumps(sample_payload, indent=2),
                "```",
                "",
            ]
        )

    return "\n".join(lines)


def run_probe(output_path: Path) -> list[ProbeLocationReport]:
    """Execute the empirical probe across all 4 target coordinates and write Markdown report."""
    load_dotenv()
    zones = load_geojson_zones(DEFAULT_GEOJSON_PATH)
    rules = load_rules(DEFAULT_RULES_PATH)
    openaq_client = OpenAQClient()
    open_meteo_client = OpenMeteoClient()

    reports: list[ProbeLocationReport] = []
    for coord in TARGET_COORDINATES:
        reports.append(
            probe_coordinate(
                coord,
                openaq_client=openaq_client,
                open_meteo_client=open_meteo_client,
                zones=zones,
                rules=rules,
            )
        )

    markdown = render_probe_report(reports)
    output_path.write_text(markdown, encoding="utf-8")
    return reports


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description="EpiHealth Stage 1 Empirical Probe CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Probe live environmental feeds and write report.")
    run_parser.add_argument(
        "--output",
        type=Path,
        default=Path("PROBE_REPORT.md"),
        help="Path to write the Markdown probe report.",
    )

    args = parser.parse_args(argv)
    if args.command == "run":
        reports = run_probe(args.output)
        print(f"Wrote {args.output} covering {len(reports)} coordinates.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
