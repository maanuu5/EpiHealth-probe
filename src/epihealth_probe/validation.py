"""Longitudinal multi-day validation logging and summary generation."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from epihealth_probe.models import (
    DataSourceType,
    ProbeLocationReport,
    SafetyStatus,
)


class ValidationSnapshot(BaseModel):
    """Compact JSONL record capturing one probe observation for longitudinal checks."""

    recorded_at_utc: datetime
    coordinate_name: str
    coordinate_label: str
    latitude: float
    longitude: float
    air_quality_source: DataSourceType
    aggregation_method: str | None = None
    is_provisional: bool
    meets_cpcb_min_criteria: bool
    cpcb_overall_aqi: int | None = None
    cpcb_category: str | None = None
    prominent_pollutant: str | None = None
    openaq_stations_total: int = 0
    openaq_stations_fresh: int = 0
    openaq_stations_stale: int = 0
    stations_used_count: int = 0
    ground_pollutants: list[str] = Field(default_factory=list)
    modeled_pollutants: list[str] = Field(default_factory=list)
    open_meteo_cpcb_aqi: int | None = None
    open_meteo_us_aqi: int | None = None
    aqi_delta_vs_open_meteo_cpcb: int | None = None
    heat_alert_level: str | None = None
    daily_max_temperature_c: float | None = None
    zone_safety_status: SafetyStatus


class LocationValidationStats(BaseModel):
    """Aggregated multi-day metrics for one monitored coordinate."""

    coordinate_name: str
    observations: int
    distinct_utc_days: int
    first_recorded_utc: datetime
    last_recorded_utc: datetime
    source_counts: dict[str, int] = Field(default_factory=dict)
    provisional_count: int = 0
    valid_24h_ground_count: int = 0
    avg_stations_used: float = 0.0
    avg_fresh_stations: float = 0.0
    cpcb_aqi_min: int | None = None
    cpcb_aqi_max: int | None = None
    mean_abs_delta_vs_open_meteo_cpcb: float | None = None
    max_abs_delta_vs_open_meteo_cpcb: int | None = None


def snapshot_from_report(report: ProbeLocationReport) -> ValidationSnapshot:
    """Convert a ProbeLocationReport into a compact ValidationSnapshot."""
    prov = report.provenance
    aqi = report.cpcb_aqi
    ground_pollutants = sorted(
        p for p, src in prov.pollutant_sources.items() if src == "OPENAQ_GROUND"
    )
    modeled_pollutants = sorted(
        p for p, src in prov.pollutant_sources.items() if src == "OPEN_METEO_MODELED"
    )
    delta: int | None = None
    if aqi.overall_aqi is not None and prov.open_meteo_cpcb_aqi is not None:
        delta = aqi.overall_aqi - prov.open_meteo_cpcb_aqi

    return ValidationSnapshot(
        recorded_at_utc=report.timestamp_utc,
        coordinate_name=report.coordinate.name,
        coordinate_label=report.coordinate.label,
        latitude=report.coordinate.latitude,
        longitude=report.coordinate.longitude,
        air_quality_source=prov.air_quality_source,
        aggregation_method=prov.aggregation_method,
        is_provisional=aqi.is_provisional,
        meets_cpcb_min_criteria=aqi.meets_cpcb_min_criteria,
        cpcb_overall_aqi=aqi.overall_aqi,
        cpcb_category=aqi.category,
        prominent_pollutant=aqi.prominent_pollutant,
        openaq_stations_total=prov.openaq_stations_total,
        openaq_stations_fresh=prov.openaq_stations_fresh,
        openaq_stations_stale=prov.openaq_stations_stale,
        stations_used_count=prov.stations_used_count,
        ground_pollutants=ground_pollutants,
        modeled_pollutants=modeled_pollutants,
        open_meteo_cpcb_aqi=prov.open_meteo_cpcb_aqi,
        open_meteo_us_aqi=prov.open_meteo_us_aqi,
        aqi_delta_vs_open_meteo_cpcb=delta,
        heat_alert_level=report.heat_alert.level.value if report.heat_alert else None,
        daily_max_temperature_c=report.weather.daily_max_temperature_c,
        zone_safety_status=report.advisory.zone_safety_status,
    )


def append_validation_snapshots(
    reports: list[ProbeLocationReport],
    log_path: Path,
) -> list[ValidationSnapshot]:
    """Append validation snapshots for a probe cycle as JSON lines."""
    snapshots = [snapshot_from_report(r) for r in reports]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        for snap in snapshots:
            fh.write(snap.model_dump_json() + "\n")
    return snapshots


def load_validation_snapshots(log_path: Path) -> list[ValidationSnapshot]:
    """Load ValidationSnapshot records from a JSONL validation log."""
    if not log_path.exists():
        return []
    snapshots: list[ValidationSnapshot] = []
    for raw_line in log_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        snapshots.append(ValidationSnapshot.model_validate_json(line))
    return snapshots


def summarize_validation_log(
    snapshots: list[ValidationSnapshot],
) -> dict[str, LocationValidationStats]:
    """Aggregate longitudinal reliability metrics grouped by coordinate_name."""
    grouped: dict[str, list[ValidationSnapshot]] = defaultdict(list)
    for snap in snapshots:
        grouped[snap.coordinate_name].append(snap)

    summary: dict[str, LocationValidationStats] = {}
    for coord_name, rows in grouped.items():
        rows_sorted = sorted(rows, key=lambda r: r.recorded_at_utc)
        distinct_days = len({r.recorded_at_utc.date() for r in rows_sorted})
        source_counts: dict[str, int] = defaultdict(int)
        for r in rows_sorted:
            source_counts[r.air_quality_source.value] += 1

        provisional_count = sum(1 for r in rows_sorted if r.is_provisional)
        valid_24h_ground = sum(
            1
            for r in rows_sorted
            if r.air_quality_source == DataSourceType.OPENAQ_GROUND and not r.is_provisional
        )
        n = len(rows_sorted)
        avg_used = round(sum(r.stations_used_count for r in rows_sorted) / n, 2)
        avg_fresh = round(sum(r.openaq_stations_fresh for r in rows_sorted) / n, 2)

        aqi_vals = [r.cpcb_overall_aqi for r in rows_sorted if r.cpcb_overall_aqi is not None]
        abs_deltas = [
            abs(r.aqi_delta_vs_open_meteo_cpcb)
            for r in rows_sorted
            if r.aqi_delta_vs_open_meteo_cpcb is not None
        ]

        summary[coord_name] = LocationValidationStats(
            coordinate_name=coord_name,
            observations=n,
            distinct_utc_days=distinct_days,
            first_recorded_utc=rows_sorted[0].recorded_at_utc,
            last_recorded_utc=rows_sorted[-1].recorded_at_utc,
            source_counts=dict(source_counts),
            provisional_count=provisional_count,
            valid_24h_ground_count=valid_24h_ground,
            avg_stations_used=avg_used,
            avg_fresh_stations=avg_fresh,
            cpcb_aqi_min=min(aqi_vals) if aqi_vals else None,
            cpcb_aqi_max=max(aqi_vals) if aqi_vals else None,
            mean_abs_delta_vs_open_meteo_cpcb=(
                round(sum(abs_deltas) / len(abs_deltas), 1) if abs_deltas else None
            ),
            max_abs_delta_vs_open_meteo_cpcb=max(abs_deltas) if abs_deltas else None,
        )
    return summary


def render_validation_summary(
    snapshots: list[ValidationSnapshot],
    *,
    log_path: Path | None = None,
) -> str:
    """Render a multi-day Markdown validation summary table."""
    if not snapshots:
        return "# Multi-Day Validation Summary\n\nNo validation snapshots recorded yet.\n"

    stats = summarize_validation_log(snapshots)
    first_ts = min(s.recorded_at_utc for s in snapshots).isoformat()
    last_ts = max(s.recorded_at_utc for s in snapshots).isoformat()
    total_days = len({s.recorded_at_utc.date() for s in snapshots})

    lines = [
        "# Multi-Day Environmental Validation Summary",
        "",
        f"- **Total Snapshots:** {len(snapshots)} across {total_days} distinct UTC day(s)",
        f"- **Window (UTC):** `{first_ts}` to `{last_ts}`",
    ]
    if log_path is not None:
        lines.append(f"- **Log File:** `{log_path}`")

    lines.extend(
        [
            "",
            "| Coordinate | Obs (Days) | Ground / Hybrid / Open-Meteo | Valid 24h/8h Ground | Avg Fresh / Used Stations | CPCB AQI Range | Mean |Delta| vs. Open-Meteo CPCB |",
            "|---|---:|---|---:|---:|---|---:|",
        ]
    )

    for name, st in stats.items():
        g_cnt = st.source_counts.get(DataSourceType.OPENAQ_GROUND.value, 0)
        h_cnt = st.source_counts.get(DataSourceType.HYBRID_OPENAQ_OPEN_METEO.value, 0)
        om_cnt = st.source_counts.get(DataSourceType.OPEN_METEO_FALLBACK.value, 0)
        aqi_range = (
            f"{st.cpcb_aqi_min}-{st.cpcb_aqi_max}"
            if st.cpcb_aqi_min is not None and st.cpcb_aqi_max is not None
            else "n/a"
        )
        delta_str = (
            f"{st.mean_abs_delta_vs_open_meteo_cpcb:.1f} (max {st.max_abs_delta_vs_open_meteo_cpcb})"
            if st.mean_abs_delta_vs_open_meteo_cpcb is not None
            else "n/a"
        )
        lines.append(
            f"| `{name}` | {st.observations} ({st.distinct_utc_days}d) | "
            f"{g_cnt} / {h_cnt} / {om_cnt} | {st.valid_24h_ground_count}/{st.observations} | "
            f"{st.avg_fresh_stations:.1f} / {st.avg_stations_used:.1f} | "
            f"{aqi_range} | {delta_str} |"
        )

    lines.append("")
    return "\n".join(lines)
