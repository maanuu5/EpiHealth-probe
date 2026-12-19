# EpiHealth — Ahmedabad Public Health & Environmental PoC

A Python/FastAPI proof-of-concept backend for **Ahmedabad** built for the **EpiHealth** GSoC 2027 code challenge to serve a future Android client, paired with a minimal monochrome test UI (`GET /`). Moving environmental ingestion behind a caching backend eliminates multi-second mobile polling, per-sensor staleness hazards, and OpenAQ rate-limit failures while keeping alert thresholds configurable per city.

[Motivation](#empirical-motivation) · [Demo](#demo) · [Methodology & Domain Rules](#methodology--domain-rules) · [Architecture & Data Sources](#architecture--data-sources) · [Limitations & Scope](#limitations--scope) · [Reproducibility](#reproducibility) · [Sample Output](#sample-output)

---

## Empirical Motivation

Live probing across Ahmedabad, Delhi, and Mumbai revealed four data-quality constraints that directly shaped this backend:

| Observed Field Issue | Empirical Evidence | Design Response in This PoC |
|---|---|---|
| High OpenAQ latency & rate limits | Multi-station polling took ~4–5 s/coordinate under a 60 req/min API limit | 3-tier in-memory TTL caching (city pool, coordinate advisory, SACHET feed) |
| Stale channels inside active stations | Stations active within `<= 6 h` still returned legacy sensors `> 72 h` old | Per-reading freshness filtering (`<= 6 h` fresh) applied to every sensor |
| Single-nearest-station bias | Using only the closest Delhi station yielded CPCB `65` vs. `168` on 24 h mean | Multi-station damped IDW (`1 / (d + 1.0)`) + 24 h `/sensors/{id}/hours` averaging |
| Regional AQI scale divergence | Ahmedabad read `101` on India CPCB vs. `69` on European AQI for identical air | India CPCB National AQI as default; US/EU AQI logged in provenance |

---

## Demo

![Ahmedabad Navrangpura preset showing CPCB AQI, AMC Heat Action Plan status, official alert status, matched synthetic hazard zone, and deduplicated preventive/dietary guidance](docs/demo_navrangpura.png)

<details>
<summary>Additional screenshots: 35 km coverage guard &amp; provenance drawer</summary>

![Out-of-coverage 35 km fallback guard tested with New Delhi (28.6139, 77.2090)](docs/demo_out_of_coverage.png)

![Expanded Technical Details drawer showing station counts and cache telemetry](docs/demo_details.png)

</details>

---

## Methodology & Domain Rules

- **India CPCB National AQI:** Evaluates official 6-band linear interpolation across `pm25`, `pm10`, `no2`, `so2`, `o3`, and `co`, converts `CO` from `µg/m³` to `mg/m³`, caps sub-indices at `500` (`exceeds_scale=true`), and enforces CPCB's minimum-data rule (`>= 3` pollutants including `pm25` or `pm10`).
- **Spatial Aggregation & Freshness:** Classifies every individual sensor reading as `FRESH` (`<= 6 h`), `STALE` (`6–72 h`, excluded), or `INACTIVE` (`> 72 h`). Fetches `/v3/sensors/{id}/hours` for up to 4 fresh stations (`max_workers=3`); sets `is_provisional=false` only when all contributing sensors have `>= 16` hourly buckets. Aggregates fresh stations using damped inverse-distance weighting (`w = 1 / (distance_km + 1.0)`), configurable to `median` in `data/cities/ahmedabad.json`.
- **Spatial Coverage Guard (35 km):** Coordinates beyond `coverage_radius_km` (`35.0 km`) from Ahmedabad's center bypass Ahmedabad's cached station pool and Gujarat/Ahmedabad SACHET keywords, falling back to Open-Meteo AQ/Weather and generic heat thresholds (`outside_city_coverage=true`).
- **Ahmedabad Heat Action Plan (AMC):** Evaluates Open-Meteo `daily=temperature_2m_max` against continuous AMC brackets: `WHITE <= 41.0 °C`, `YELLOW 41.0–43.0 °C`, `ORANGE 43.0–45.0 °C`, `RED >= 45.0 °C`.
- **Rule Engine & Deduplication:** Evaluates declarative thresholds in `data/rules.json` and groups guidance by `dietary_topic` so co-firing ambient AQI, HAP, and geofence rules emit one consolidated recommendation per stressor.

---

## Architecture & Data Sources

```text
GET /advisory?lat=...&lon=...&city=ahmedabad
  │
  ├─► Load CityConfig (data/cities/ahmedabad.json)
  ├─► Advisory TTL Cache [(city, round(lat,3), round(lon,3)), 600s] ──HIT──► Return cached JSON
  │
  ├─► Haversine Distance vs. City Center (coverage_radius_km = 35.0 km)
  │     ├─ > 35 km ──► Skip city pool & Ahmedabad SACHET keywords; use local Open-Meteo fallback
  │     └─ <= 35 km:
  │           ├─► City OpenAQ Pool Cache [900s] -> /locations, /latest (top 10), /hours (top 4)
  │           ├─► Open-Meteo AQ & Weather (24h fallback, US/EU AQI, daily=temperature_2m_max)
  │           └─► NDMA SACHET / IMD CAP RSS [1200s cache, ETag/304, 4s timeout]
  │
  └─► CPCB AQI + AMC HAP + GeoJSON Ray-Casting + Topic-Deduplicated Rules ─► JSON Response
```

### HTTP Endpoints & Core Modules

| Endpoint | Purpose |
|---|---|
| `GET /` | Monochrome test UI with browser GPS and Ahmedabad preset locations |
| `GET /health` | Service health, configured city IDs, and 3-tier cache hit/miss/entry stats |
| `GET /cities/{city_id}` | City profile configuration, HAP brackets, and UI presets |
| `GET /advisory?lat=...&lon=...&city=ahmedabad` | Real-time CPCB AQI, HAP alert, SACHET status, geofence, guidance, and provenance |

Core modules under `src/epihealth_probe/`: `api.py` (FastAPI routes), `service.py` (`AdvisoryService` orchestration), `clients.py` (OpenAQ v3, Open-Meteo, IDW/median, 35 km guard), `cpcb_aqi.py` (CPCB calculator), `city_config.py` (JSON profile loader), `cache.py` (thread-safe `TTLCache`), `alerts.py` (SACHET/IMD CAP parser), `geofence.py` (pure-Python ray-casting), `advisor.py` (HAP + rule evaluator), `models.py` (Pydantic schemas), and `cli.py` (multi-city probe runner).

### Data Sources

| Source | Data Supplied | Auth & Rate Limits | Fallback Behavior |
|---|---|---|---|
| **OpenAQ v3** | Ground stations (`/v3/locations`, `/latest`, 24 h `/sensors/{id}/hours`) | Optional free `OPENAQ_API_KEY`; 15-min city cache + `max_workers=3` | Falls back to `/latest` on `429`/sparse hours, or Open-Meteo if `< 3` fresh pollutants / no PM |
| **Open-Meteo** | Current weather, `daily=temperature_2m_max`, UV, 24 h modeled AQ, US/EU AQI | No API key required | Surfaces explicit warning if unreachable |
| **NDMA SACHET / IMD CAP RSS** | Official regional IMD/state disaster bulletins | Dual HTML + XML parser; 20-min `ETag`/`304` cache; 4 s timeout | Degrades cleanly (`status: "UNAVAILABLE"`) to local HAP thresholds |
| **Synthetic GeoJSON** | 3 demo polygons in `data/ahmedabad_sample_zones.geojson` | Local file (`is_synthetic_demo: true`) | Labeled synthetic demo boundaries, not official AMC wards |

### Adding a New City

Add `data/cities/<city_id>.json` with `center`, `station_pool` (`coverage_radius_km`, `aggregation_method`, freshness cutoffs), `heat_action_plan.levels`, `official_alerts`, `geofence_file`, optional `rules_file`, and `presets`—no Python edits required.

---

## Limitations & Scope

- **Cold-start caching behavior:** All three TTL caches (`900 s` city pool, `600 s` coordinate advisory, `1200 s` SACHET feed) reside in memory; the initial cold request takes a few seconds to warm Ahmedabad's 10-station pool, after which repeated and nearby requests serve from cache.
- **Synthetic geofence polygons:** `data/ahmedabad_sample_zones.geojson` contains three illustrative polygons (`is_synthetic_demo: true`) for prototype verification, not official municipal or epidemiological boundaries.
- **Provisional vs. 24 h AQI:** When OpenAQ hourly endpoints are rate-limited (`429`) or cover `< 16 h`, the backend transparently falls back to fresh `/latest` readings (`is_provisional: true`) or Open-Meteo (`OPEN_METEO_FALLBACK`).
- **Non-clinical scope:** Preventive precautions and vegetarian-friendly Indian dietary/hydration guidance are deterministic general informational rules for demonstration, not clinical or medical advice.

---

## Reproducibility

```bash
python -m venv .venv
# Windows Command Prompt: .venv\Scripts\activate.bat
# Windows PowerShell:     .venv\Scripts\Activate.ps1
# Linux / macOS:          source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env   # optional: omitting OPENAQ_API_KEY still works cleanly via Open-Meteo fallback
```

Start the FastAPI server and open `http://127.0.0.1:8000/`:
```bash
uvicorn epihealth_probe.api:app --host 127.0.0.1 --port 8000 --reload
```

Query `/advisory` directly, run the **32-test** `pytest` suite, or run the Stage 1 multi-city probe CLI:
```bash
curl "http://127.0.0.1:8000/advisory?lat=23.0369&lon=72.5542&city=ahmedabad"
pytest -v
python -m epihealth_probe.cli run --output PROBE_REPORT.md
```

---

## Sample Output

<details>
<summary>Trimmed JSON response for Navrangpura (<code>23.0369, 72.5542</code>)</summary>

```json
{
  "coordinate": {
    "name": "ahmedabad_23.0369_72.5542",
    "label": "Ahmedabad (23.0369, 72.5542)",
    "latitude": 23.0369,
    "longitude": 72.5542
  },
  "cpcb_aqi": {
    "overall_aqi": 144,
    "category": "Moderately Polluted",
    "prominent_pollutant": "pm10",
    "meets_cpcb_min_criteria": true,
    "is_provisional": true,
    "exceeds_scale": false
  },
  "weather": {
    "temperature_c": 23.1,
    "relative_humidity_pct": 34.0,
    "apparent_temperature_c": 21.2,
    "daily_max_temperature_c": 28.5,
    "precipitation_mm": 0.0,
    "uv_index": 0.0
  },
  "heat_alert": {
    "level": "WHITE",
    "label": "No Heat Alert",
    "severity": "SAFE",
    "daily_max_temperature_c": 28.5,
    "plan_name": "Ahmedabad Municipal Corporation (AMC) Heat Action Plan",
    "threshold_description": "<= 41.0 C"
  },
  "official_alerts": {
    "source": "NDMA SACHET / IMD CAP RSS",
    "status": "NONE_ACTIVE",
    "alerts": [],
    "fallback_used": false
  },
  "advisory": {
    "zone_safety_status": "UNHEALTHY",
    "precautions": [
      "Reduce prolonged or heavy outdoor exertion near busy roads; wear a well-fitted N95/KN95 mask in traffic.",
      "People with asthma, heart disease, children, and older adults should prefer indoor or low-traffic hours.",
      "You are inside a flagged high-traffic particulate corridor: minimize dwell time and keep vehicle windows closed on recirculate air."
    ],
    "dietary_hydration_guidance": [
      "Prioritize antioxidant-rich vegetarian foods: amla (Indian gooseberry), citrus fruits, turmeric milk (haldi doodh) or warm turmeric-pepper infusion, and a small portion of jaggery with ginger to soothe airway irritation."
    ],
    "matched_rule_ids": ["AQI_MODERATE_UNHEALTHY", "GEOFENCE_PM_CORRIDOR"]
  },
  "provenance": {
    "air_quality_source": "OPENAQ_GROUND",
    "aggregation_method": "idw_mixed_24h_latest",
    "openaq_stations_total": 14,
    "stations_used_count": 10,
    "stations_skipped_stale_count": 1,
    "stations_skipped_inactive_count": 2,
    "readings_used_count": 54,
    "readings_skipped_stale_count": 1,
    "hours_endpoints_queried": 19,
    "open_meteo_us_aqi": 97,
    "cache_hit": false,
    "city_pool_cache_hit": false,
    "outside_city_coverage": false
  }
}
```

</details>
