"""Unit tests for multi-day validation logging, summary metrics, and CLI."""

from datetime import datetime, timedelta, timezone

from epihealth_probe.cli import main as cli_main
from epihealth_probe.models import (
    AdvisoryResult,
    CPCBAQIResult,
    DataSourceType,
    PollutantInputs,
    ProbeCoordinate,
    ProbeLocationReport,
    ProvenanceRecord,
    SafetyStatus,
    WeatherObservation,
)
from epihealth_probe.validation import (
    append_validation_snapshots,
    load_validation_snapshots,
    render_validation_summary,
    summarize_validation_log,
)

DAY1 = datetime(2026, 12, 24, 9, 0, 0, tzinfo=timezone.utc)
DAY2 = DAY1 + timedelta(days=1)


def _make_report(
    ts: datetime,
    *,
    source: DataSourceType,
    is_provisional: bool,
    overall_aqi: int,
    open_meteo_cpcb_aqi: int,
    stations_used: int,
    fresh_stations: int,
    pollutant_sources: dict[str, str],
) -> ProbeLocationReport:
    return ProbeLocationReport(
        coordinate=ProbeCoordinate(
            name="ahmedabad_navrangpura",
            label="Ahmedabad (Navrangpura)",
            latitude=23.0369,
            longitude=72.5542,
        ),
        timestamp_utc=ts,
        pollutants_used=PollutantInputs(pm25=60.0, pm10=110.0, no2=30.0),
        cpcb_aqi=CPCBAQIResult(
            overall_aqi=overall_aqi,
            category="Moderately Polluted",
            prominent_pollutant="pm25",
            meets_cpcb_min_criteria=True,
            is_provisional=is_provisional,
        ),
        weather=WeatherObservation(temperature_c=27.0, daily_max_temperature_c=31.0),
        advisory=AdvisoryResult(zone_safety_status=SafetyStatus.UNHEALTHY),
        provenance=ProvenanceRecord(
            air_quality_source=source,
            openaq_stations_total=14,
            openaq_stations_fresh=fresh_stations,
            stations_used_count=stations_used,
            pollutant_sources=pollutant_sources,
            open_meteo_cpcb_aqi=open_meteo_cpcb_aqi,
            open_meteo_us_aqi=95,
        ),
    )


def test_multi_day_validation_append_summarize_and_cli(tmp_path):
    log_path = tmp_path / "validation_log.jsonl"
    summary_path = tmp_path / "VALIDATION_REPORT.md"

    r_day1 = _make_report(
        DAY1,
        source=DataSourceType.OPENAQ_GROUND,
        is_provisional=False,
        overall_aqi=135,
        open_meteo_cpcb_aqi=115,
        stations_used=8,
        fresh_stations=9,
        pollutant_sources={"pm25": "OPENAQ_GROUND", "pm10": "OPENAQ_GROUND", "no2": "OPENAQ_GROUND"},
    )
    r_day2 = _make_report(
        DAY2,
        source=DataSourceType.HYBRID_OPENAQ_OPEN_METEO,
        is_provisional=True,
        overall_aqi=150,
        open_meteo_cpcb_aqi=140,
        stations_used=3,
        fresh_stations=4,
        pollutant_sources={"pm25": "OPENAQ_GROUND", "pm10": "OPENAQ_GROUND", "no2": "OPEN_METEO_MODELED"},
    )

    append_validation_snapshots([r_day1], log_path)
    append_validation_snapshots([r_day2], log_path)

    loaded = load_validation_snapshots(log_path)
    assert len(loaded) == 2
    assert loaded[1].ground_pollutants == ["pm10", "pm25"]
    assert loaded[1].modeled_pollutants == ["no2"]
    assert loaded[1].aqi_delta_vs_open_meteo_cpcb == 10

    stats_map = summarize_validation_log(loaded)
    st = stats_map["ahmedabad_navrangpura"]
    assert st.observations == 2
    assert st.distinct_utc_days == 2
    assert st.valid_24h_ground_count == 1
    assert st.provisional_count == 1
    assert st.source_counts == {
        "OPENAQ_GROUND": 1,
        "HYBRID_OPENAQ_OPEN_METEO": 1,
    }
    assert st.cpcb_aqi_min == 135
    assert st.cpcb_aqi_max == 150
    # |135 - 115| = 20, |150 - 140| = 10 -> mean 15.0, max 20
    assert st.mean_abs_delta_vs_open_meteo_cpcb == 15.0
    assert st.max_abs_delta_vs_open_meteo_cpcb == 20

    md = render_validation_summary(loaded, log_path=log_path)
    assert "2 distinct UTC day(s)" in md
    assert "`ahmedabad_navrangpura`" in md
    assert "15.0 (max 20)" in md

    exit_code = cli_main(
        ["validate", "--log", str(log_path), "--summary", str(summary_path), "--summary-only"]
    )
    assert exit_code == 0
    assert summary_path.exists()
    assert "Multi-Day Environmental Validation Summary" in summary_path.read_text(encoding="utf-8")
