# Ahmedabad Public Health & Environmental PoC

This is a Python and FastAPI backend proof-of-concept for **Ahmedabad**, built for **EpiHealth**. It is designed to sit behind a future Android app and includes a simple browser page (`GET /`) so you can test GPS coordinates and presets live. Putting the API calls and caching on the backend keeps the phone app fast, avoids OpenAQ rate limits, and filters out stale station readings before computing health advice.

[Why a Backend](#why-a-backend) · [Demo](#demo) · [How Decisions Work](#how-decisions-work) · [Architecture & Data Sources](#architecture--data-sources) · [Limitations](#limitations) · [How to Run](#how-to-run) · [Sample Output](#sample-output) · [Refinements](#refinements) · [Android Prototype](#android-prototype)

---

## Why a Backend

Before building this service, I tested live OpenAQ v3 and Open-Meteo feeds across Ahmedabad, Delhi, and Mumbai. Four issues showed up right away:

| What Happened in Testing | Real Example Seen | How This PoC Handles It |
|---|---|---|
| OpenAQ queries were slow and rate-limited | Polling nearby stations took ~4-5 s per lookup under a 60 req/min limit | Caches station pools, advisories, and alert feeds in memory with TTLs |
| Active stations still had old sensor channels | Stations marked recent (`<= 6 h`) still returned legacy sensors `> 72 h` old | Checks freshness (`<= 6 h`) on every individual sensor reading |
| Nearest-station-only lookups skewed AQI | Using just the closest Delhi station gave CPCB `65` vs. `168` on the 24 h mean | Averages across multiple fresh stations (`1 / (d + 1.0)`) and 24 h `/hours` data |
| AQI scales disagreed on the same air | Ahmedabad showed `101` on India CPCB vs. `69` on European AQI | Uses India's CPCB National AQI by default and keeps US/EU AQI in provenance |

---

## Demo

### 1. Ahmedabad Navrangpura Preset (`23.0369, 72.5542`)
![Ahmedabad Navrangpura preset showing CPCB AQI, AMC Heat Action Plan status, official alert status, matched synthetic hazard zone, and deduplicated preventive/dietary guidance](docs/demo_navrangpura.png)

### 2. Out-of-Coverage 35 km Guard (New Delhi `28.6139, 77.2090`)
![Out-of-coverage 35 km fallback guard tested with New Delhi (28.6139, 77.2090)](docs/demo_out_of_coverage.png)

### 3. Expanded Technical Details (Provenance, Cache & Raw JSON)
![Expanded Technical Details drawer showing station counts and cache telemetry](docs/demo_details.png)

---

## How Decisions Work

- **India CPCB National AQI:** Computes sub-indices across `pm25`, `pm10`, `no2`, `so2`, `o3`, and `co` using CPCB's 6-band linear formula, converts `CO` from `µg/m³` to `mg/m³`, caps values at `500` (`exceeds_scale=true`), and checks CPCB's minimum requirement (`>= 3` pollutants including `pm25` or `pm10`).
- **Freshness & Multi-Station Aggregation:** Marks each sensor reading as `FRESH` (`<= 6 h`), `STALE` (`6-72 h`, skipped), or `INACTIVE` (`> 72 h`). Pulls 24 h history from `/v3/sensors/{id}/hours` for up to 4 fresh stations (`max_workers=3`) and marks `is_provisional=false` only when all used sensors have `>= 16` hourly readings. Combines stations with damped inverse-distance weighting (`w = 1 / (distance_km + 1.0)`), or `median` if configured in `data/cities/ahmedabad.json`.
- **35 km Coverage Check:** If coordinates are farther than `coverage_radius_km` (`35.0 km`) from Ahmedabad's center, the backend skips Ahmedabad's OpenAQ station pool and Gujarat/Ahmedabad alert keywords, falling back to local Open-Meteo air quality and weather (`outside_city_coverage=true`).
- **Ahmedabad Heat Action Plan (AMC):** Checks Open-Meteo's `daily=temperature_2m_max` against AMC's four levels: `WHITE <= 41.0 °C`, `YELLOW 41.0-43.0 °C`, `ORANGE 43.0-45.0 °C`, and `RED >= 45.0 °C`.
- **Rule Matching & Deduplication:** Evaluates rules in `data/rules.json` and groups dietary tips by `dietary_topic` so overlapping air-quality, heat, and geofence rules do not print duplicate advice.

---

## Architecture & Data Sources

```text
GET /advisory?lat=...&lon=...&city=ahmedabad
  │
  ├─► Load city config (data/cities/ahmedabad.json)
  ├─► Advisory cache [(city, round(lat,3), round(lon,3)), 600s] ──HIT──► Return cached JSON
  │
  ├─► Distance check from city center (coverage_radius_km = 35.0 km)
  │     ├─ > 35 km ──► Skip city pool & Ahmedabad SACHET keywords; use local Open-Meteo fallback
  │     └─ <= 35 km:
  │           ├─► City OpenAQ pool cache [900s] -> /locations, /latest (top 10), /hours (top 4)
  │           ├─► Open-Meteo AQ & Weather (24h fallback, US/EU AQI, daily=temperature_2m_max)
  │           └─► NDMA SACHET / IMD CAP RSS [1200s cache, ETag/304, 4s timeout]
  │
  └─► CPCB AQI + AMC HAP + GeoJSON geofence + deduplicated rules ─► JSON response
```

### API Endpoints & Modules

| Endpoint | What It Returns |
|---|---|
| `GET /` | Minimal monochrome test UI with browser GPS and Ahmedabad presets |
| `GET /health` | Server status, available city IDs, and cache hit/miss counts |
| `GET /cities/{city_id}` | City thresholds, alert settings, and preset coordinates |
| `GET /advisory?lat=...&lon=...&city=ahmedabad` | CPCB AQI, heat alert, SACHET status, matched hazard zone, guidance, and provenance |

Key files under `src/epihealth_probe/`: `api.py` (FastAPI routes), `service.py` (request pipeline), `clients.py` (OpenAQ v3, Open-Meteo, IDW/median, hybrid blend, 35 km guard), `cpcb_aqi.py` (CPCB math), `city_config.py` (JSON config loader), `cache.py` (`TTLCache`), `alerts.py` (SACHET/IMD feed client), `geofence.py` (pure-Python ray-casting), `advisor.py` (HAP + rule engine), `validation.py` (multi-day logger and summary), `planner/` (day/night planner, step fallbacks, `k >= 5` barriers, forecast adapter, demo scenarios), `models.py` (Pydantic models), and `cli.py` (multi-city probe and validation CLI).

### Data Sources

| Source | Data Provided | Auth & Rate Limits | Fallback Behavior |
|---|---|---|---|
| **OpenAQ v3** | Ground stations (`/v3/locations`, `/latest`, 24 h `/sensors/{id}/hours`) | Optional free `OPENAQ_API_KEY`; 15-min city cache + `max_workers=3` | Falls back to `/latest` on `429` or sparse hours, blends with Open-Meteo in hybrid mode when `< 3` fresh pollutants or no PM, or falls back fully to Open-Meteo if no fresh ground stations exist |
| **Open-Meteo** | Current weather, `daily=temperature_2m_max`, UV, 24 h modeled AQ, US/EU AQI | No API key needed | Adds warning to provenance if unreachable |
| **NDMA SACHET / IMD CAP RSS** | Official regional IMD and disaster bulletins | Handles SACHET HTML and IMD XML; 20-min `ETag` cache; 4 s timeout | Falls back cleanly (`status: "UNAVAILABLE"`) to local HAP thresholds |
| **Sample GeoJSON** | 3 demo zones in `data/ahmedabad_sample_zones.geojson` | Local file (`is_synthetic_demo: true`) | Marked as synthetic demo zones, not official AMC boundaries |

### Adding Another City

To add another city, create `data/cities/<city_id>.json` with its `center`, `station_pool`, `heat_action_plan.levels`, `official_alerts`, `geofence_file`, optional `rules_file`, and `presets`. No Python code changes are needed.

---

## Limitations

- **Cold-start caching:** All three caches (`900 s` city pool, `600 s` advisory, `1200 s` SACHET feed) live in memory. The first request after startup takes a few seconds to load Ahmedabad's station pool; follow-up and nearby requests return quickly from cache.
- **Synthetic geofence zones:** `data/ahmedabad_sample_zones.geojson` holds three sample demo polygons (`is_synthetic_demo: true`) for testing geofencing, not official municipal boundaries.
- **Provisional vs. 24 h AQI:** If OpenAQ hourly data is missing, rate-limited (`429`), or under 16 hours, the service falls back to fresh `/latest` readings (`is_provisional: true`) or Open-Meteo (`OPEN_METEO_FALLBACK`).
- **General guidance only:** Precautions and vegetarian-friendly Indian food and hydration tips are simple rule-based suggestions for demonstration, not medical advice.

---

## How to Run

```bash
python -m venv .venv
# Windows Command Prompt: .venv\Scripts\activate.bat
# Windows PowerShell:     .venv\Scripts\Activate.ps1
# Linux / macOS:          source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env   # optional: works without OPENAQ_API_KEY via the Open-Meteo fallback
```

Start the FastAPI server and open `http://127.0.0.1:8000/`:
```bash
uvicorn epihealth_probe.api:app --host 127.0.0.1 --port 8000 --reload
```

Query `/advisory` directly, run all **62** unit tests, run the Stage 1 multi-city probe CLI, or log and summarize multi-day validation checks:
```bash
curl "http://127.0.0.1:8000/advisory?lat=23.0369&lon=72.5542&city=ahmedabad"
pytest -v
python -m epihealth_probe.cli run --output PROBE_REPORT.md
python -m epihealth_probe.cli validate --log VALIDATION_LOG.jsonl --summary VALIDATION_REPORT.md
```

---

## Sample Output

Trimmed JSON response for Navrangpura (`23.0369, 72.5542`):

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


---

## Refinements

### 1. Minimum CPCB Data Requirement (at least 3 pollutants)
An overall AQI is now reported only when at least 3 pollutants are available and include PM2.5 or PM10. When fewer pollutants are available, the overall AQI is withheld and marked as unavailable with a short explanation, while the individual pollutant sub-indices are still shown.

![Partial pollutant view showing Overall AQI Unavailable with individual PM2.5 and PM10 sub-indices still listed](docs/demo_insufficient_cpcb.png)

### 2. Pollutant-Specific Averaging (24 hours vs. 8 hours)
Hourly readings are sorted in time order before calculating **24-hour averages** for PM2.5, PM10, NO2, and SO2, and **8-hour rolling averages** for CO and O3 (using the 1-hour maximum if O3 exceeds 208 µg/m³). Minimum-hour checks follow each pollutant's window (at least 16 hours for 24-hour pollutants and at least 6 hours for 8-hour pollutants), and each row now displays whether its reading is 24h or 8h.

![View showing 24h averaging for PM2.5, PM10, NO2, and SO2 alongside 8h rolling averages for O3 and CO](docs/demo_averaging_24h_8h.png)

### 3. Estimated Location AQI vs. Official Station AQI
Because the backend blends readings from multiple nearby stations (or falls back to Open-Meteo), the main Air Quality card now clearly states that the number is an **Estimated Location AQI** (either from multi-station OpenAQ averaging or modeled Open-Meteo fallback, not an official CPCB station bulletin), and shows the data source, observation timestamp, and provisional status right on the card.

![Navrangpura view highlighting Estimated Location AQI label, OpenAQ source, observation timestamp, and provisional status](docs/demo_estimated_aqi.png)

### 4. Hybrid Incomplete-Data Handling
When nearby ground stations measure fewer than 3 pollutants (or lack PM2.5/PM10), the service no longer throws away those live station readings to switch completely to Open-Meteo. Instead, it keeps every valid ground measurement and fills only the missing pollutants from Open-Meteo, tags the overall assessment as Provisional Hybrid, and labels each pollutant row as **Ground** or **Modeled** so the blend stays transparent.

![Navrangpura view highlighting Hybrid OpenAQ Ground plus Open-Meteo Fill assessment and per-pollutant Ground vs Modeled source tags](docs/demo_hybrid_aqi.png)

### 5. Multi-Day Validation Tracking
A single snapshot does not show how often ground stations drop out or drift over time. The probe tool now includes a longitudinal validation logger (`validate` command) that appends daily probe runs to a JSONL log and summarizes across days how often each city relied on full ground data, hybrid fill, or Open-Meteo fallback, how many stations stayed fresh, and how closely ground CPCB AQI tracked Open-Meteo modeled CPCB AQI on the same scale.

---

## Android Prototype

A minimal Kotlin and Jetpack Compose Android client (`android/`) connects to the FastAPI backend so the guidance can be tested end-to-end on a phone. Rather than building another screen of raw weather numbers, it translates environmental feeds into plain daily actions, realistic backups when advice cannot be followed, and offline emergency information.

### Screenshots

<table>
  <tr>
    <td align="center"><strong>Today Plan &amp; Best Window</strong></td>
    <td align="center"><strong>&ldquo;I Can&rsquo;t Do This&rdquo; Backup &amp; Consent</strong></td>
    <td align="center"><strong>Offline Danger Signs</strong></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/android_today.png" alt="Today plan screen showing Ahmedabad live temperature, CPCB AQI, best outdoor window, and Day/Night blocks" width="245" /></td>
    <td align="center"><img src="docs/android_fallback.png" alt="I can't do this sheet showing safety floor, danger signs, and unchecked anonymous area reporting" width="245" /></td>
    <td align="center"><img src="docs/android_danger_signs.png" alt="Offline Danger Signs screen showing Heat Emergency and Breathing Emergency symptoms and sources" width="245" /></td>
  </tr>
</table>

### What the App Includes

**Core Practical Guidance**

- **One Clear Day &amp; Night Plan (No Mixed Messages):** Checks heat and air pollution together so instructions never clash (such as telling you to open windows for heat while closing them for smoke or smog). Gives one plain step for **Morning, Midday, Evening, and Night**, seasonal food and water tips, and tailored night sleep and no-electricity cooling tips based on a quick one-time home setup (top floor, tin/metal roof, fan/cooler/AC, and power cuts). Notice: room heat is clearly marked as an estimate since the phone has no indoor thermometer.
- **&ldquo;I Can&rsquo;t Do This&rdquo; Backups &amp; Anonymous Area Feedback:** Health apps often give advice people cannot follow in daily life. If a user cannot follow a step due to work, lack of shade or water, cost, caregiving, or a power cut, tapping **&ldquo;I can&rsquo;t do this&rdquo;** gives the next safest realistic option. In extreme conditions with no safe workaround, it warns clearly and shows emergency danger signs (reminding users to follow doctor fluid or salt limits). Users can also choose (unchecked by default) to share what blocked them anonymously by area, shown only when 5 or more people report the same issue, with zero name or GPS saved.

**Everyday Essentials Built In**

- **Official Government Alerts:** Shows active NDMA SACHET and IMD weather or disaster alerts at the top when issued for the city.
- **Best Time to Go Outside:** Highlights the safest 2-hour outdoor window of the day (`Best Outside`).
- **Clear, Honest Data Labels:** Displays local time (`GMT+05:30`), labels whether air numbers come from local ground stations or estimates (with full source details under **Details**), and shows **`Overall N/A`** alongside available pollutant readings when `< 3` pollutants exist instead of guessing.
- **Works Offline + Danger Signs:** Saves the last live plan on the phone for Airplane Mode and keeps separate **Heat Emergency** and **Breathing / Air Emergency** warning signs bundled offline at all times.
- **Simple Visual Icons:** Pairs clean time-of-day, heat, air, and emergency icons with short plain sentences so advice can be scanned in seconds.

### Planner Endpoints &amp; Reproducibility

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/cities` | Lists configured city profiles (`data/cities/*.json`) |
| `POST /api/v1/plan` | Generates the 4-block Day/Night plan (`?scenario=live \| heat_smog_clash \| extreme_heat_power_cut \| missing_air_partial`) |
| `POST /api/v1/plan/fallback` | Returns realistic backup steps or extreme-exposure danger signs |
| `POST /api/v1/barriers` | Records consented coarse area barriers (rejects PII / `lat` / `lon` with HTTP `422`) |
| `GET /api/v1/barriers/summary` | Returns area barrier counts suppressed below `min_group_size=5` |

Built-in demo scenarios are accessible from the top-right menu (`⋮`) on the Today screen so reviewers can verify heat-and-smog clashes, power-cut warnings, and incomplete AQI states without waiting for extreme weather.

```powershell
# 1. Start the FastAPI backend reachable by phone/emulator
uvicorn epihealth_probe.api:app --host 0.0.0.0 --port 8000

# 2. Run all 62 backend pytest tests
python -m pytest -v

# 3. Run Android JVM unit tests (4 tests) and build the debug APK
cd android; .\gradlew.bat testDebugUnitTest assembleDebug

# 4. Install on a USB Android phone with USB Debugging enabled
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
& $adb reverse tcp:8000 tcp:8000
& $adb install -r "android\app\build\outputs\apk\debug\app-debug.apk"
```
