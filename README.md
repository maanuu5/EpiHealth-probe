# EpiHealth — Ahmedabad Public Health & Environmental PoC

A Python/FastAPI proof-of-concept backend for **Ahmedabad** built for the **EpiHealth** GSoC 2027 code challenge to power a future Android client, paired with a minimal monochrome browser test UI (`GET /`) for live verification.

Early live probing across Indian cities showed why a caching backend is essential rather than calling environmental APIs directly from mobile clients: OpenAQ v3 multi-station polling takes ~4–5 s per coordinate, active stations frequently contain stale individual sensor channels (`> 72h` old), single-nearest-station selection misrepresents local air quality (`65` vs `168` in Delhi), and global AQI scales diverge sharply from India's **CPCB National AQI** (`101` CPCB vs `69` European AQI in Ahmedabad).

---

## Screenshots

### 1. Ahmedabad Navrangpura Preset (`23.0369, 72.5542`)
![Ahmedabad Navrangpura preset showing CPCB AQI, AMC Heat Action Plan status, official alert status, matched synthetic hazard zone, and deduplicated preventive/dietary guidance](docs/demo_navrangpura.png)

### 2. Out-of-Coverage 35 km Guard (New Delhi `28.6139, 77.2090`)
![Out-of-coverage 35 km fallback guard tested with New Delhi (28.6139, 77.2090)](docs/demo_out_of_coverage.png)

### 3. Expanded Technical Details (Provenance, Cache & Raw JSON)
![Expanded Technical Details drawer showing station counts and cache telemetry](docs/demo_details.png)

---

## Implementation & Architecture

### Request Flow (`GET /advisory`)

```text
GET /advisory?lat=...&lon=...&city=ahmedabad
  │
  ├─► Load CityConfig (data/cities/ahmedabad.json)
  ├─► Advisory TTL Cache [(city, round(lat,3), round(lon,3)), 600s] ──HIT──► Return cached JSON
  │
  ├─► Distance Check vs. City Center (Haversine)
  │     ├─ > 35 km (outside coverage_radius_km) ──► Skip city pool & Ahmedabad SACHET keywords;
  │     │                                             use local Open-Meteo AQ + Weather fallback
  │     └─ <= 35 km (inside coverage):
  │           ├─► City OpenAQ Pool Cache [900s] -> /locations, /latest (top 10), /hours (top 4)
  │           ├─► Open-Meteo AQ & Weather (24h fallback, US/EU AQI, daily=temperature_2m_max)
  │           └─► NDMA SACHET / IMD CAP RSS [1200s cache, ETag/304, 4s timeout]
  │
  ├─► India CPCB National AQI (damped IDW / median across fresh <=6h readings)
  ├─► AMC Heat Action Plan (continuous daily max temp brackets)
  ├─► GeoJSON Ray-Casting Geofence Check (data/ahmedabad_sample_zones.geojson)
  └─► Deterministic Rule Engine + dietary_topic Deduplication (data/rules.json)
```

### HTTP Endpoints

| Endpoint | Description |
|---|---|
| `GET /` | Minimal monochrome browser test UI with GPS lookup and Ahmedabad presets |
| `GET /health` | Service status, loaded city IDs, and 3-tier cache hit/miss/entry telemetry |
| `GET /cities/{city_id}` | Configurable city profile, HAP brackets, and UI preset coordinates |
| `GET /advisory?lat=...&lon=...&city=ahmedabad` | Real-time CPCB AQI, HAP status, alerts, geofence, guidance, and provenance JSON |

### Core Modules (`src/epihealth_probe/`)

- `api.py` & `service.py`: FastAPI app (`epihealth_probe.api:app`) and `AdvisoryService` coordinating caches, data resolution, HAP/geofence evaluation, and out-of-coverage annotations.
- `clients.py`: OpenAQ v3 (`/locations`, `/latest`, bounded `/sensors/{id}/hours`) and Open-Meteo clients, unit normalization, damped IDW/median aggregation, and 35 km coverage guard.
- `cpcb_aqi.py`: Official 6-band India CPCB National AQI calculator, `CO` `µg/m³` → `mg/m³` conversion, `500` cap (`exceeds_scale`), and minimum-data criterion (`>= 3` pollutants including PM).
- `city_config.py`: Pydantic loader for `data/cities/*.json` profiles.
- `cache.py`: Thread-safe `TTLCache` with hit/miss tracking and injectable monotonic clock for testing.
- `alerts.py`: Best-effort NDMA SACHET / IMD CAP RSS client parsing both SACHET HTML and standard RSS 2.0 XML with `If-None-Match`/`ETag` support.
- `geofence.py`: Pure-Python ray-casting point-in-polygon checker supporting outer rings, interior holes, and boundary/vertex inclusion.
- `advisor.py`: Deterministic rule evaluator (`data/rules.json`), continuous AMC HAP evaluator, and `dietary_topic` deduplication.

### Adding a New City

Supporting another city requires only adding `data/cities/<city_id>.json` (defining `center`, `station_pool`, `coverage_radius_km`, `heat_action_plan.levels`, `official_alerts.area_keywords`, `geofence_file`, optional `rules_file`, and `presets`)—no Python code changes are needed.

---

## Data Sources

| Source | Data Supplied | Auth & Rate-Limit Notes | Fallback Behavior |
|---|---|---|---|
| **OpenAQ v3** | Ground station discovery (`/v3/locations`), `/latest`, and 24h `/v3/sensors/{id}/hours` | Requires free `OPENAQ_API_KEY`; 15-min city pool cache + bounded `/hours` concurrency (`max_workers=3`) avoids 60 req/min limits | Falls back to fresh `/latest` on HTTP `429`/sparse hours, and to Open-Meteo AQ if `< 3` fresh pollutants or no PM |
| **Open-Meteo AQ & Forecast** | Current weather, `daily=temperature_2m_max` for HAP, UV, 24h/8h modeled AQ fallback, US/EU AQI | No API key required | Surfaces explicit warnings if unreachable |
| **NDMA SACHET / IMD CAP RSS** | Regional IMD/state disaster bulletins | Dual HTML + XML parser; 20-min cache with `ETag`/`304` and 4 s timeout | Degrades cleanly (`status: "UNAVAILABLE"`) to local HAP thresholds |
| **Synthetic GeoJSON** (`data/ahmedabad_sample_zones.geojson`) | 3 Ahmedabad demo polygons (PM corridor, heat island, monsoon/vector zone) | Local file, tagged `is_synthetic_demo: true` | Clearly labeled as synthetic demo polygons, not official AMC boundaries |

---

## Key Assumptions & Design Choices

- **Per-sensor freshness cutoffs:** `<= 6h` (`FRESH`), `6–72h` (`STALE`, excluded), and `> 72h` (`INACTIVE`) are enforced on every individual sensor reading rather than only at the station level.
- **Multi-station aggregation & 24h averaging:** Queries `/latest` for up to 10 fresh stations and `/v3/sensors/{id}/hours` for up to 4 fresh stations (CPCB pollutants only). Aggregates via damped inverse-distance weighting (`w = 1 / (distance_km + 1.0)`) by default (configurable to `median` in `ahmedabad.json`). Sets `is_provisional=false` only when all contributing sensors have `>= 16` hourly buckets; falls back cleanly to fresh `/latest` on `429` or sparse hourly coverage.
- **India CPCB AQI rules:** Enforces `>= 3` valid pollutants including `pm25` or `pm10`, converts Open-Meteo/OpenAQ `CO` from `µg/m³` to `mg/m³`, and caps sub-indices at `500` (`exceeds_scale=true`).
- **35 km coverage radius guard:** Coordinates `> coverage_radius_km` (`35.0 km`) from Ahmedabad's center bypass the cached Ahmedabad OpenAQ pool and Ahmedabad/Gujarat SACHET keywords, falling back to Open-Meteo AQ + Weather for the user's actual coordinates (`outside_city_coverage=true`).
- **3-tier TTL caching:** City OpenAQ pool (`900s`), coordinate advisory (`600s` keyed by `(city, round(lat, 3), round(lon, 3))`), and official SACHET feed (`1200s` with `ETag`).
- **Ahmedabad HAP continuous brackets:** Evaluated on `daily=temperature_2m_max` (`WHITE <= 41.0°C`, `YELLOW 41.0 < T <= 43.0°C`, `ORANGE 43.0 < T < 45.0°C`, `RED >= 45.0°C`).
- **Deterministic rule deduplication:** Groups dietary/hydration guidance by `dietary_topic` so co-firing ambient AQI + geofence or heat + HAP rules emit one consolidated recommendation per stressor.

---

## Setup, Running & Tests

```bash
python -m venv .venv
# Windows Command Prompt: .venv\Scripts\activate.bat
# Windows PowerShell:     .venv\Scripts\Activate.ps1
# Linux / macOS:          source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env   # optionally set OPENAQ_API_KEY
```

Start the FastAPI server and open `http://127.0.0.1:8000/`:
```bash
.venv\Scripts\python.exe -m uvicorn epihealth_probe.api:app --host 127.0.0.1 --port 8000 --reload
```

Run the test suite (**32 tests** across `tests/test_cpcb_aqi.py`, `test_geofence.py`, `test_advisor.py`, `test_clients.py`, and `test_api_and_cache.py`):
```bash
.venv\Scripts\python.exe -m pytest -v
```

Run the Stage 1 multi-city empirical probe CLI:
```bash
.venv\Scripts\python.exe -m epihealth_probe.cli run --output PROBE_REPORT.md
```

---

## Sample Output (`GET /advisory?lat=23.0369&lon=72.5542&city=ahmedabad`)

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
