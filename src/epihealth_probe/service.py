"""Orchestration service combining city config, caches, environmental feeds, and advisory."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from epihealth_probe.advisor import (
    AdvisoryRule,
    evaluate_advisory,
    evaluate_heat_action_plan,
    load_rules,
)
from epihealth_probe.alerts import SachetAlertClient
from epihealth_probe.cache import TTLCache
from epihealth_probe.city_config import DEFAULT_CITIES_DIR, CityConfig, load_city_config
from epihealth_probe.clients import (
    OpenAQClient,
    OpenMeteoClient,
    resolve_environmental_data,
)
from epihealth_probe.cpcb_aqi import calculate_cpcb_aqi, describe_aqi_assessment
from epihealth_probe.geofence import GeoZone, check_point, load_geojson_zones
from epihealth_probe.models import (
    OfficialAlertStatus,
    ProbeCoordinate,
    ProbeLocationReport,
)


class AdvisoryService:
    """Stateful service layer with city-level OpenAQ pool caching and coordinate advisory caching."""

    def __init__(
        self,
        *,
        openaq_client: OpenAQClient | None = None,
        open_meteo_client: OpenMeteoClient | None = None,
        sachet_client: SachetAlertClient | None = None,
        city_pool_cache: TTLCache[str, dict[str, Any]] | None = None,
        advisory_cache: TTLCache[tuple[str, float, float], ProbeLocationReport] | None = None,
        rules: list[AdvisoryRule] | None = None,
        cities_dir: Path = DEFAULT_CITIES_DIR,
    ) -> None:
        self.openaq_client = openaq_client or OpenAQClient(enable_hours=True)
        self.open_meteo_client = open_meteo_client or OpenMeteoClient()
        self.sachet_client = sachet_client or SachetAlertClient()
        self.city_pool_cache = city_pool_cache or TTLCache[str, dict[str, Any]](
            default_ttl_seconds=900
        )
        self.advisory_cache = advisory_cache or TTLCache[
            tuple[str, float, float], ProbeLocationReport
        ](default_ttl_seconds=600)
        self.rules = rules
        self.cities_dir = cities_dir
        self._zone_cache: dict[str, list[GeoZone]] = {}
        self._rule_cache: dict[str, list[AdvisoryRule]] = {}

    def _get_zones(self, city_cfg: CityConfig) -> list[GeoZone]:
        if city_cfg.city_id not in self._zone_cache:
            path = city_cfg.resolve_geofence_path()
            self._zone_cache[city_cfg.city_id] = (
                load_geojson_zones(path) if path.exists() else []
            )
        return self._zone_cache[city_cfg.city_id]

    def _get_rules(self, city_cfg: CityConfig) -> list[AdvisoryRule]:
        if self.rules is not None:
            return self.rules
        if city_cfg.city_id not in self._rule_cache:
            path = city_cfg.resolve_rules_path()
            self._rule_cache[city_cfg.city_id] = (
                load_rules(path) if path.exists() else load_rules()
            )
        return self._rule_cache[city_cfg.city_id]

    def get_advisory(
        self,
        lat: float,
        lon: float,
        *,
        city_id: str = "ahmedabad",
        now_utc: datetime | None = None,
    ) -> ProbeLocationReport:
        """Compute or return cached advisory report for (lat, lon) within a configured city."""
        city_cfg = load_city_config(city_id, cities_dir=self.cities_dir)
        cache_key = (city_cfg.city_id, round(lat, 3), round(lon, 3))
        cached_entry = self.advisory_cache.get_entry(cache_key)
        if cached_entry is not None:
            cached_report = cached_entry.value
            prov_copy = cached_report.provenance.model_copy(
                update={
                    "cache_hit": True,
                    "cached_at_utc": cached_entry.cached_at_utc,
                    "cache_ttl_seconds": cached_entry.ttl_seconds,
                }
            )
            return cached_report.model_copy(update={"provenance": prov_copy})

        ref_now = now_utc or datetime.now(timezone.utc)
        pollutants, is_provisional, weather, provenance, stations = resolve_environmental_data(
            lat,
            lon,
            openaq_client=self.openaq_client,
            open_meteo_client=self.open_meteo_client,
            city_config=city_cfg,
            city_pool_cache=self.city_pool_cache,
            now_utc=ref_now,
        )
        cpcb_result = calculate_cpcb_aqi(
            pollutants,
            is_provisional=is_provisional,
            averaging_periods=provenance.averaging_periods,
            pollutant_sources=provenance.pollutant_sources,
            assessment_type=describe_aqi_assessment(
                provenance.air_quality_source,
                provenance.aggregation_method,
            ),
        )
        heat_alert, heat_level_cfg = evaluate_heat_action_plan(weather, city_cfg)

        if provenance.outside_city_coverage:
            dist_str = (
                f"{provenance.distance_from_city_center_km:.1f} km"
                if provenance.distance_from_city_center_km is not None
                else "outside coverage"
            )
            heat_alert = heat_alert.model_copy(
                update={
                    "plan_name": (
                        f"Generic Heat Threshold Fallback (outside {city_cfg.display_name} "
                        f"{city_cfg.station_pool.coverage_radius_km:.0f} km coverage)"
                    )
                }
            )
            official_alerts = OfficialAlertStatus(
                source="NDMA SACHET / IMD CAP RSS",
                feed_url=city_cfg.official_alerts.sachet_feed_url,
                status="OUTSIDE_COVERAGE",
                alerts=[],
                fallback_used=True,
                note=(
                    f"Coordinates are {dist_str} from {city_cfg.display_name} center; "
                    f"{city_cfg.display_name} regional alerts and OpenAQ pool were skipped."
                ),
                cached=False,
            )
            coord_label = (
                f"Outside {city_cfg.display_name} coverage ({dist_str} away) "
                f"at ({lat:.4f}, {lon:.4f})"
            )
        else:
            official_alerts = self.sachet_client.fetch_city_alerts(city_cfg.official_alerts)
            coord_label = f"{city_cfg.display_name} ({lat:.4f}, {lon:.4f})"

        zones = self._get_zones(city_cfg)
        matched_zones = check_point(lat, lon, zones)

        advisory = evaluate_advisory(
            cpcb_result,
            weather,
            matched_zones,
            rules=self._get_rules(city_cfg),
            heat_alert=heat_alert,
            heat_level_cfg=heat_level_cfg,
            official_alerts=official_alerts,
        )

        coord = ProbeCoordinate(
            name=f"{city_cfg.city_id}_{lat:.4f}_{lon:.4f}",
            label=coord_label,
            latitude=lat,
            longitude=lon,
        )
        ttl = city_cfg.station_pool.advisory_cache_ttl_seconds
        provenance.cache_hit = False
        provenance.cached_at_utc = ref_now
        provenance.cache_ttl_seconds = ttl

        report = ProbeLocationReport(
            coordinate=coord,
            timestamp_utc=ref_now,
            pollutants_used=pollutants,
            cpcb_aqi=cpcb_result,
            weather=weather,
            heat_alert=heat_alert,
            official_alerts=official_alerts,
            advisory=advisory,
            provenance=provenance,
            openaq_stations=stations,
        )
        self.advisory_cache.set(cache_key, report, ttl_seconds=ttl)
        return report

    def cache_stats(self) -> dict[str, Any]:
        return {
            "advisory": self.advisory_cache.stats(),
            "city_pool": self.city_pool_cache.stats(),
            "official_alerts": self.sachet_client._feed_cache.stats(),  # noqa: SLF001
        }
