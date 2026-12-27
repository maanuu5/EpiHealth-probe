"""FastAPI application exposing /health, /cities/{city_id}, /advisory, /api/v1/* planner, and demo UI."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from epihealth_probe.city_config import CityConfig, list_available_cities, load_city_config
from epihealth_probe.models import ProbeLocationReport
from epihealth_probe.planner.adapter import HourlyForecastClient, build_daily_plan_response
from epihealth_probe.planner.barriers import BarrierAggregator
from epihealth_probe.planner.fallbacks import evaluate_fallback
from epihealth_probe.planner.models import (
    BarrierEvent,
    BarrierSummaryResponse,
    DailyPlanResponse,
    FallbackOutcome,
    FallbackRequest,
    PlanRequest,
)
from epihealth_probe.service import AdvisoryService

STATIC_INDEX_PATH = Path(__file__).resolve().parent / "static" / "index.html"


def create_app(
    service: AdvisoryService | None = None,
    *,
    forecast_client: HourlyForecastClient | None = None,
    barrier_aggregator: BarrierAggregator | None = None,
) -> FastAPI:
    """Create and configure the EpiHealth FastAPI application."""
    load_dotenv()
    advisory_service = service or AdvisoryService()
    planner_forecast_client = forecast_client or HourlyForecastClient()
    barriers = barrier_aggregator or BarrierAggregator()

    fastapi_app = FastAPI(
        title="EpiHealth Ahmedabad PoC API",
        version="0.3.0",
        description=(
            "Caching FastAPI backend computing India CPCB AQI (multi-station IDW + 24h/8h), "
            "Ahmedabad Heat Action Plan alerts, conflict-resolved Day/Night Planner, and fallbacks."
        ),
    )
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    fastapi_app.state.service = advisory_service
    fastapi_app.state.forecast_client = planner_forecast_client
    fastapi_app.state.barrier_aggregator = barriers

    @fastapi_app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def demo_ui() -> HTMLResponse:
        if not STATIC_INDEX_PATH.exists():
            raise HTTPException(status_code=404, detail="Demo UI file not found.")
        return HTMLResponse(STATIC_INDEX_PATH.read_text(encoding="utf-8"))

    @fastapi_app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "cities": list_available_cities(advisory_service.cities_dir),
            "caches": advisory_service.cache_stats(),
        }

    @fastapi_app.get("/cities/{city_id}", response_model=CityConfig)
    def get_city(city_id: str) -> CityConfig:
        try:
            return load_city_config(city_id, cities_dir=advisory_service.cities_dir)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.get("/advisory", response_model=ProbeLocationReport)
    def get_advisory(
        lat: float = Query(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees"),
        lon: float = Query(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees"),
        city: str = Query("ahmedabad", description="Configured city profile identifier"),
    ) -> ProbeLocationReport:
        try:
            return advisory_service.get_advisory(lat, lon, city_id=city)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.get("/api/v1/cities")
    def list_cities_v1() -> dict[str, list[dict[str, object]]]:
        city_ids = list_available_cities(advisory_service.cities_dir)
        items: list[dict[str, object]] = []
        for cid in city_ids:
            cfg = load_city_config(cid, cities_dir=advisory_service.cities_dir)
            items.append(
                {
                    "city_id": cfg.city_id,
                    "display_name": cfg.display_name,
                    "state": cfg.state,
                    "country": cfg.country,
                    "threshold_profile": cfg.threshold_profile,
                    "center": cfg.center.model_dump(mode="json"),
                }
            )
        return {"cities": items}

    @fastapi_app.post("/api/v1/plan", response_model=DailyPlanResponse)
    def post_plan(
        req: PlanRequest,
        scenario: str = Query(
            "live",
            description="live | heat_smog_clash | extreme_heat_power_cut | missing_air_partial",
        ),
    ) -> DailyPlanResponse:
        try:
            return build_daily_plan_response(
                req,
                service=advisory_service,
                forecast_client=planner_forecast_client,
                scenario=scenario,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.post("/api/v1/plan/fallback", response_model=FallbackOutcome)
    def post_plan_fallback(req: FallbackRequest) -> FallbackOutcome:
        return evaluate_fallback(req)

    @fastapi_app.post("/api/v1/barriers")
    def post_barrier(event: BarrierEvent) -> dict[str, bool]:
        return {"recorded": barriers.record(event)}

    @fastapi_app.get("/api/v1/barriers/summary", response_model=BarrierSummaryResponse)
    def get_barriers_summary(
        window_days: int = Query(7, ge=1, le=90),
        min_group_size: int = Query(5, ge=1, le=100),
    ) -> BarrierSummaryResponse:
        return barriers.summarize(
            window_days=window_days,
            min_group_size=min_group_size,
        )

    return fastapi_app


app = create_app()
