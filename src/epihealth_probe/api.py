"""FastAPI application exposing /health, /cities/{city_id}, /advisory, and demo UI."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from epihealth_probe.city_config import CityConfig, list_available_cities, load_city_config
from epihealth_probe.models import ProbeLocationReport
from epihealth_probe.service import AdvisoryService

STATIC_INDEX_PATH = Path(__file__).resolve().parent / "static" / "index.html"


def create_app(service: AdvisoryService | None = None) -> FastAPI:
    """Create and configure the EpiHealth FastAPI application."""
    load_dotenv()
    advisory_service = service or AdvisoryService()

    fastapi_app = FastAPI(
        title="EpiHealth Ahmedabad PoC API",
        version="0.2.0",
        description=(
            "Caching FastAPI backend computing India CPCB AQI (multi-station IDW + 24h), "
            "Ahmedabad Heat Action Plan alerts, GeoJSON geofencing, and preventive guidance."
        ),
    )
    fastapi_app.state.service = advisory_service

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

    return fastapi_app


app = create_app()
