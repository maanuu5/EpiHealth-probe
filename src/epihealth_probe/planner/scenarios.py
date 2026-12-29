"""Built-in deterministic demo scenarios for offline testing and UI demos."""

from __future__ import annotations

from datetime import datetime, timezone

from epihealth_probe.city_config import CityConfig
from epihealth_probe.cpcb_aqi import calculate_cpcb_aqi
from epihealth_probe.models import (
    OfficialAlertItem,
    OfficialAlertStatus,
    PollutantInputs,
)
from epihealth_probe.planner.config import (
    DEFAULT_DISCLAIMER,
    DEFAULT_SOURCES,
    thresholds_for_city,
)
from epihealth_probe.planner.day_night import build_daily_plan_steps
from epihealth_probe.planner.models import (
    CurrentStatusBanner,
    DailyPlanResponse,
    DataStatus,
    HomeProfile,
    HourlyForecast,
)

DEMO_SCENARIO_NAMES = (
    "heat_smog_clash",
    "extreme_heat_power_cut",
    "missing_air_partial",
)


def _hourly_series(
    *,
    day_temps: dict[int, float],
    day_apparent: dict[int, float],
    day_humidity: dict[int, float],
    day_pm25: dict[int, float | None],
    tomorrow_night_temp: float,
    tomorrow_night_humidity: float,
    tomorrow_night_pm25: float | None,
) -> list[HourlyForecast]:
    hours: list[HourlyForecast] = []
    for hr in range(24):
        hours.append(
            HourlyForecast(
                hour=hr,
                day_offset=0,
                temp_c=day_temps[hr],
                apparent_temp_c=day_apparent[hr],
                humidity_pct=day_humidity[hr],
                pm25_ugm3=day_pm25[hr],
                temp_status=DataStatus.ESTIMATED,
                pm25_status=(
                    DataStatus.MISSING if day_pm25[hr] is None else DataStatus.ESTIMATED
                ),
            )
        )
    for hr in range(5):
        hours.append(
            HourlyForecast(
                hour=hr,
                day_offset=1,
                temp_c=tomorrow_night_temp,
                apparent_temp_c=tomorrow_night_temp + 1.0,
                humidity_pct=tomorrow_night_humidity,
                pm25_ugm3=tomorrow_night_pm25,
                temp_status=DataStatus.ESTIMATED,
                pm25_status=(
                    DataStatus.MISSING
                    if tomorrow_night_pm25 is None
                    else DataStatus.ESTIMATED
                ),
            )
        )
    return hours


def build_demo_scenario_plan(
    scenario_name: str,
    city_cfg: CityConfig,
    home_profile: HomeProfile,
) -> DailyPlanResponse:
    """Build deterministic demo DailyPlanResponse clearly badged as DEMO SCENARIO."""
    key = scenario_name.strip().lower()
    if key not in DEMO_SCENARIO_NAMES:
        raise ValueError(
            f"Unknown scenario '{scenario_name}'. Expected 'live' or one of {DEMO_SCENARIO_NAMES}."
        )

    thresholds = thresholds_for_city(city_cfg)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if key == "heat_smog_clash":
        periods = {
            "pm25": "24h_mean",
            "pm10": "24h_mean",
            "no2": "24h_mean",
            "so2": "24h_mean",
            "o3": "8h_rolling_max",
            "co": "8h_rolling_max",
        }
        cpcb = calculate_cpcb_aqi(
            PollutantInputs(
                pm25=142.0, pm10=220.0, no2=58.0, so2=22.0, o3=78.0, co=1.6
            ),
            is_provisional=True,
            averaging_periods=periods,
        )
        day_temps: dict[int, float] = {}
        day_app: dict[int, float] = {}
        day_hum: dict[int, float] = {}
        day_pm: dict[int, float | None] = {}
        for hr in range(24):
            if 5 <= hr <= 10:
                t, app, pm, hum = (29.0, 30.0, 82.0, 48.0) if hr <= 7 else (33.5, 35.0, 105.0, 40.0)
            elif 11 <= hr <= 16:
                t, app, pm, hum = 41.8, 42.6, 165.0, 26.0
            elif 17 <= hr <= 20:
                t, app, pm, hum = 37.5, 40.5, 132.0, 34.0
            else:
                t, app, pm, hum = 31.0, 32.0, 118.0, 45.0
            day_temps[hr] = t
            day_app[hr] = app
            day_hum[hr] = hum
            day_pm[hr] = pm

        hours = _hourly_series(
            day_temps=day_temps,
            day_apparent=day_app,
            day_humidity=day_hum,
            day_pm25=day_pm,
            tomorrow_night_temp=29.5,
            tomorrow_night_humidity=50.0,
            tomorrow_night_pm25=112.0,
        )
        steps, best_win = build_daily_plan_steps(hours, home_profile, thresholds)
        banner = CurrentStatusBanner(
            city_id=city_cfg.city_id,
            city_name=city_cfg.display_name,
            is_demo_scenario=True,
            scenario_name="Heat + Smog Clash (Demo)",
            temp_c=41.8,
            daily_max_temperature_c=42.2,
            heat_alert_label="YELLOW: Hot Day Advisory (41.1-43.0 C)",
            overall_aqi=cpcb.overall_aqi,
            aqi_status_note=cpcb.status_note,
            averaging_periods=periods,
            dominant_pollutant=cpcb.prominent_pollutant,
            dominant_sub_index=(
                cpcb.sub_indices[cpcb.prominent_pollutant].sub_index
                if cpcb.prominent_pollutant
                else None
            ),
            sub_indices={k: s.sub_index for k, s in cpcb.sub_indices.items()},
            air_data_status=DataStatus.PROVISIONAL,
            air_assessment_label="Provisional Hybrid",
            is_hybrid=True,
            pollutant_sources={
                "pm25": "Ground",
                "pm10": "Ground",
                "no2": "Modeled",
                "so2": "Modeled",
                "o3": "Modeled",
                "co": "Modeled",
            },
            air_source="HYBRID_OPENAQ_OPEN_METEO",
            observed_at_iso=now_iso,
        )
        alerts = OfficialAlertStatus(
            source="NDMA SACHET / IMD CAP RSS (Demo)",
            feed_url=city_cfg.official_alerts.sachet_feed_url,
            status="ACTIVE_ALERTS",
            alerts=[
                OfficialAlertItem(
                    headline="Demo Advisory: Hot afternoon conditions expected across Ahmedabad region.",
                    matched_area=city_cfg.display_name,
                )
            ],
            fallback_used=False,
            note="Synthetic demo scenario simulating simultaneous heat and particulate spike.",
        )
        diet = [
            "Drink ORS, salted buttermilk (chaas), or nimbu-pani regularly; eat antioxidant-rich amla, citrus fruits, and home-cooked light meals."
        ]
        notes = [
            "DEMO SCENARIO active: values are synthetic test inputs to demonstrate heat + PM2.5 conflict resolution.",
            "Hybrid source: PM2.5 and PM10 retained from ground monitors; trace gases filled from Open-Meteo.",
        ]

    elif key == "extreme_heat_power_cut":
        periods = {"pm25": "24h_mean", "pm10": "24h_mean", "no2": "24h_mean"}
        cpcb = calculate_cpcb_aqi(
            PollutantInputs(pm25=52.0, pm10=95.0, no2=34.0),
            is_provisional=False,
            averaging_periods=periods,
        )
        day_temps = {}
        day_app = {}
        day_hum = {}
        day_pm: dict[int, float | None] = {}
        for hr in range(24):
            if 5 <= hr <= 10:
                t, app, pm, hum = 32.0, 33.0, 42.0, 36.0
            elif 11 <= hr <= 16:
                t, app, pm, hum = 44.5, 45.8, 52.0, 20.0
            elif 17 <= hr <= 20:
                t, app, pm, hum = 40.5, 41.2, 48.0, 26.0
            else:
                t, app, pm, hum = 37.2, 38.0, 44.0, 32.0
            day_temps[hr] = t
            day_app[hr] = app
            day_hum[hr] = hum
            day_pm[hr] = pm

        hours = _hourly_series(
            day_temps=day_temps,
            day_apparent=day_app,
            day_humidity=day_hum,
            day_pm25=day_pm,
            tomorrow_night_temp=36.8,
            tomorrow_night_humidity=34.0,
            tomorrow_night_pm25=42.0,
        )
        steps, best_win = build_daily_plan_steps(hours, home_profile, thresholds)
        banner = CurrentStatusBanner(
            city_id=city_cfg.city_id,
            city_name=city_cfg.display_name,
            is_demo_scenario=True,
            scenario_name="Extreme Heat + Night Power Cut (Demo)",
            temp_c=44.5,
            daily_max_temperature_c=44.6,
            heat_alert_label="ORANGE: Heat Alert Day (43.1-44.9 C)",
            overall_aqi=cpcb.overall_aqi,
            aqi_status_note=cpcb.status_note,
            averaging_periods=periods,
            dominant_pollutant=cpcb.prominent_pollutant,
            dominant_sub_index=(
                cpcb.sub_indices[cpcb.prominent_pollutant].sub_index
                if cpcb.prominent_pollutant
                else None
            ),
            sub_indices={k: s.sub_index for k, s in cpcb.sub_indices.items()},
            air_data_status=DataStatus.OFFICIAL,
            air_assessment_label="Valid 24h Ground",
            is_hybrid=False,
            pollutant_sources={"pm25": "Ground", "pm10": "Ground", "no2": "Ground"},
            air_source="OPENAQ_GROUND",
            observed_at_iso=now_iso,
        )
        alerts = OfficialAlertStatus(
            source="NDMA SACHET / IMD CAP RSS (Demo)",
            feed_url=city_cfg.official_alerts.sachet_feed_url,
            status="ACTIVE_ALERTS",
            alerts=[
                OfficialAlertItem(
                    headline="Demo Heat Alert: Avoid midday sun exposure and monitor overnight indoor heat.",
                    matched_area=city_cfg.display_name,
                )
            ],
            fallback_used=False,
            note="Synthetic demo scenario simulating warm night retention above 40 C on upper floors.",
        )
        diet = [
            "Maintain steady ORS, salted chaas, or raw mango panna hydration and light evening meals (curd rice, moong dal khichdi)."
        ]
        notes = [
            "DEMO SCENARIO active: simulates 44.5 C afternoon heat and 37 C overnight ambient temperature.",
            "With top floor + metal roof enabled, estimated indoor night temperature exceeds 40 C.",
        ]

    else:  # missing_air_partial
        periods = {"pm25": "24h_mean", "pm10": "24h_mean"}
        cpcb = calculate_cpcb_aqi(
            PollutantInputs(pm25=68.0, pm10=125.0),
            is_provisional=True,
            averaging_periods=periods,
        )
        dom_sub = max(cpcb.sub_indices.values(), key=lambda s: s.sub_index)
        day_temps = {}
        day_app = {}
        day_hum = {}
        day_pm = {}
        for hr in range(24):
            if 5 <= hr <= 10:
                t, app, hum = 28.0, 29.0, 46.0
            elif 11 <= hr <= 16:
                t, app, hum = 40.5, 41.2, 28.0
            elif 17 <= hr <= 20:
                t, app, hum = 35.0, 36.0, 36.0
            else:
                t, app, hum = 27.5, 28.0, 48.0
            day_temps[hr] = t
            day_app[hr] = app
            day_hum[hr] = hum
            day_pm[hr] = None

        hours = _hourly_series(
            day_temps=day_temps,
            day_apparent=day_app,
            day_humidity=day_hum,
            day_pm25=day_pm,
            tomorrow_night_temp=26.5,
            tomorrow_night_humidity=50.0,
            tomorrow_night_pm25=None,
        )
        steps, best_win = build_daily_plan_steps(hours, home_profile, thresholds)
        banner = CurrentStatusBanner(
            city_id=city_cfg.city_id,
            city_name=city_cfg.display_name,
            is_demo_scenario=True,
            scenario_name="Missing / Partial Air Data (Demo)",
            temp_c=38.2,
            daily_max_temperature_c=40.5,
            heat_alert_label="WHITE: No Heat Alert (<= 41.0 C)",
            overall_aqi=cpcb.overall_aqi,  # None!
            aqi_status_note=cpcb.status_note,
            averaging_periods=periods,
            dominant_pollutant=dom_sub.parameter,
            dominant_sub_index=dom_sub.sub_index,
            sub_indices={k: s.sub_index for k, s in cpcb.sub_indices.items()},
            air_data_status=DataStatus.PROVISIONAL,
            air_assessment_label="Partial Ground (AQI Withheld)",
            is_hybrid=False,
            pollutant_sources={"pm25": "Ground", "pm10": "Ground"},
            air_source="OPENAQ_GROUND",
            observed_at_iso=now_iso,
        )
        alerts = OfficialAlertStatus(
            source="NDMA SACHET / IMD CAP RSS (Demo)",
            feed_url=city_cfg.official_alerts.sachet_feed_url,
            status="NONE_ACTIVE",
            alerts=[],
            fallback_used=False,
            note="Synthetic demo scenario simulating incomplete CPCB pollutant coverage (<3 pollutants).",
        )
        diet = [
            "Stay hydrated with water or lemon water (nimbu-pani) and eat fresh fruits before afternoon outings."
        ]
        notes = [
            "DEMO SCENARIO active: simulates <3 available pollutants so overall CPCB AQI is withheld.",
            "Individual PM2.5 and PM10 sub-indices remain visible alongside temperature-based planning.",
        ]

    return DailyPlanResponse(
        status=banner,
        best_outdoor_window=best_win,
        steps=steps,
        official_alerts=alerts,
        dietary_hydration_guidance=diet,
        data_notes=notes,
        disclaimer=DEFAULT_DISCLAIMER,
        sources=list(DEFAULT_SOURCES),
    )
