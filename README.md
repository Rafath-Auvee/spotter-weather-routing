# Weather-Aware Truck Routing (React + Django)

A full-stack **React + Django** web application that helps truck drivers evaluate up to 3 route options using real-time hourly weather forecasts along each route's estimated arrival time (ETA), cargo load-weight wind rules, and an interactive 0–48 hour corridor weather heatmap.

---

## Features

- **Trip Inputs**: Origin & destination autocomplete (Photon), departure date/time (with explicit timezone display), cargo load weight (`lb`, with `20,000 / 35,000 / 45,000 lb` presets), and weather sampling interval (`10 / 25 / 50 miles`).
- **Up to 3 Distinct Routes**: Queries OSRM with alternatives and a quality-gated perpendicular via-point fallback (junction spur trimming, road snap validation, retraced-distance checks, detour duration cap, and distance-sampled segment overlap deduplication).
- **ETA-Aligned Weather Sampling**: Computes exact geodesic checkpoints every 10 / 25 / 50 miles along full route geometry, scales edge durations to match total route duration (including turn penalties), and looks up Open-Meteo hourly forecasts at each checkpoint's ETA:
  - **Instantaneous wind (`wind_speed_10m`, `wind_gusts_10m`)**: linearly interpolated between floor and ceiling UTC hours.
  - **Accumulated precipitation (`rain + showers`, `snowfall`)**: matched to ceiling UTC hour (Open-Meteo reports preceding-hour totals).
  - **Unit integrity**: asserts `mp/h` and `inch` units on every Open-Meteo response (`precipitation_unit=inch` already returns `snowfall` in inches).
- **Risk & Load Rules**: Exact threshold classification and load-weight wind escalation computed exclusively in pure Python (`backend/routing/domain/risk.py`).
- **Safety-First Route Recommendation**: Lexicographic ranking prioritizing fewest No Travel miles, fewest Severe miles, fewest High miles, lowest distance-weighted average risk, and shortest travel time, with plain-English decision rationales.
- **60fps Web Mercator Corridor Heatmap & Moving Truck Marker**:
  - Precomputes a Web Mercator Inverse-Distance Weighting (IDW) pixel table on an offscreen canvas rendered via a MapLibre `canvas` source below route lines and map labels (avoiding kernel-density accumulation bugs where two Moderate points sum to Severe).
  - Scrub or animate hours `+0h` to `+48h` with zero network calls and switch between **Combined Risk (Load-Adjusted)**, **Wind**, **Rain**, and **Snow** layers.
  - A moving truck marker travels along the active route synced to the slider hour so drivers can visually reconcile the single-timestamp heatmap with ETA-colored route checkpoints.

---

## Risk & Load Rules

| Condition | Low (0) | Moderate (1) | High (2) | Severe (3) | No Travel (4) |
|---|---|---|---|---|---|
| **Sustained Wind (mph)** | `< 25` | `25 – <35` | `35 – <45` | `45 – <55` | `>= 55` |
| **Rain (`rain + showers`, in/hr)** | `< 0.10` | `0.10 – 0.25` | `> 0.25 – 0.50` | `> 0.50 – 1.00` | `> 1.00` |
| **Snow (in/hr)** | `< 0.5` | `0.5 – 1.0` | `> 1.0 – 2.0` | `> 2.0 – 3.0` | `> 3.0` |

**Load Weight Wind Escalation**:
- `>= 55 mph` → **No Travel** for any load.
- `45 – <55 mph` and `> 30,000 lb` → escalated to **No Travel**.
- `35 – <45 mph` and `> 40,000 lb` → escalated to **Severe**.

**Route Ranking Hierarchy**:
0. Fewest **No Travel** miles *(safety invariant ranked strictly above Severe; if all routes have No Travel miles, none is labeled Recommended)*
1. Fewest **Severe** miles *(if the winning route has Severe miles, it is labeled "Recommended — Use Caution")*
2. Fewest **High** miles
3. Lowest distance-weighted **average risk** (`0.00 – 4.00`)
4. Shortest **travel time**

---

## Architecture

```
spotter-weather-routing/
├── api/index.py                 # Vercel Python WSGI entrypoint -> backend/config/wsgi.py
├── backend/
│   ├── config/                  # Django settings, URLs, WSGI (stateless + per-cell cache)
│   └── routing/
│       ├── domain/              # Pure Python: types, geometry, risk, recommendation
│       ├── services/            # Photon geocoding, OSRM routing, Open-Meteo weather, trip planner
│       ├── api/                 # DRF serializers, views, URLs
│       └── tests/               # pytest unit & API integration tests
├── frontend/
│   └── src/
│       ├── api/                 # Typed REST client
│       ├── components/          # TripForm, PlaceAutocomplete, RouteSummaryList, CheckpointList, RouteMap, ForecastSliderBar
│       ├── utils/               # Web Mercator IDW heatmap renderer, truck interpolator, formatters, risk colors
│       └── types/               # Strict TypeScript contracts
├── vercel.json                  # Single-origin Vercel deployment (React SPA + Django /api/*)
└── render.yaml                  # Optional Render backend fallback config
```

### API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health/` | Readiness check |
| `GET` | `/api/geocode/?q=...` | Cached Photon place autocomplete |
| `POST` | `/api/routes/analyze/` | Generates routes, checkpoints, ETAs, risk scores, recommendation, and 0–48h corridor heatmap |

---

## Key Engineering Trade-offs & Assumptions

- **Nonstop Driving ETAs**: Checkpoint ETAs reflect continuous highway driving time from OSRM without rest, fuel, or Hours-of-Service breaks (disclosed in the UI).
- **Road Profile**: Public OSRM uses a standard car profile and does not check truck height clearances, bridge weight limits, or hazmat restrictions (disclosed in the UI).
- **Sustained Wind vs. Gusts**: Rules evaluate sustained 10m wind (`wind_speed_10m`); wind gusts (`wind_gusts_10m`) are shown beside sustained wind and flagged when `>= 55 mph`.
- **Open-Meteo Quota Budgeting**: Open-Meteo counts each coordinate in a batched request toward its 600/min free cap. Checkpoint coordinates and ETAs stay exact while weather lookups snap to a route-first adaptive spatial grid (`0.1° → 0.3°`, capped at `<= 400` unique cells shared between routes and heatmap) with fixed-window per-cell caching. Missing or rate-limited weather fails cleanly and is never defaulted to `Low`.

---

## Running Locally

### Prerequisites
- Python 3.12+
- Node.js 20+

### 1. Backend (Django + DRF)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# Run tests
pytest backend

# Start API server (port 8000)
python backend/manage.py runserver 127.0.0.1:8000
```

### 2. Frontend (React + Vite)
```bash
cd frontend
npm install
npm run dev
```
Open `http://127.0.0.1:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000` (override with `VITE_DEV_API_TARGET` if running Django on another port).

---

## Data Providers
- **Weather Forecasts**: [Open-Meteo](https://open-meteo.com/)
- **Routing**: [OSRM](https://project-osrm.org/) / OpenStreetMap contributors
- **Geocoding**: [Photon](https://photon.komoot.io/)
- **Map Tiles**: MapLibre GL JS & CARTO Dark Matter
