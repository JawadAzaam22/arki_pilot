# 🌾 AgriPilot — Explainable Agricultural Decision Support

[![CI](https://github.com/<organization>/agripilot/actions/workflows/ci.yml/badge.svg)](https://github.com/<organization>/agripilot/actions/workflows/ci.yml)

AgriPilot combines weather, Sentinel-2 imagery, soil properties, and sensor readings into **one recommendation with its rationale, sources, evidence strength, and limitations**. The farmer makes the final decision.

> ⚠️ **Project status: exploratory prototype (v0.2).** The project currently runs on **synthetic data**. Crop catalog values, thresholds, and climate values are **drafts** that have not been reviewed by an agronomist. Do not use any value for a real agricultural decision before phases 1–2 of the [roadmap](docs/ROADMAP.md).

## Honest status

| Status | Items |
|---|---|
| ✅ **Complete and automatically tested** | FAO-56 water balance · ET0 · geometry and area validation · mandatory recommendation schema (`explain`) · irrigation/stress/crop-consistency/suitability/yield/validation services · 20 validated API routes · synthetic data and seeding · edge cases and year boundaries · Arabic UI (automated smoke check) · CI and repository hygiene checks |
| ⚠️ **Working but draft/advisory** | Crop catalog and governorate climate · stress weights and thresholds · evidence strength (not calibrated probability) · crop consistency (curve heuristic, not a classifier) · yield estimation (wide FAO-33 range) · sensor integration v0 |
| 🔬 **Written but not tested live** | Open-Meteo weather fetching (mock-tested request format only) · Sentinel-2 through Google Earth Engine · **Docker Compose** · PostgreSQL (tests use SQLite) · ESP32 firmware · classifier training script (no real labels) |
| ❌ **Not implemented yet** | Farmer authentication and per-device keys · Alembic migrations · trained ML model · SoilGrids · WhatsApp/SMS channel · rate limiting |

See [ROADMAP.md](docs/ROADMAP.md), [DATA_PLAN.md](docs/DATA_PLAN.md), and [BACKLOG.md](docs/BACKLOG.md) for details.

## Quick start (synthetic data, no internet or external database)

Requirement: Python 3.11 or newer. **On Windows always use `python -m …`** (do not invoke tools such as Streamlit by putting their executable name after `python`).

**Windows (PowerShell):**

```powershell
python -m pip install -r requirements/api.txt -r requirements/ui.txt
python -m scripts.seed_demo --reset                    # creates agripilot.db and five demo farms
python -m uvicorn app.main:app --port 8000             # terminal 1: API → http://localhost:8000/docs
python -m streamlit run frontend/app.py                # terminal 2: UI → http://localhost:8501
```

**Linux/macOS:**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements/api.txt -r requirements/ui.txt
python -m scripts.seed_demo --reset
python -m uvicorn app.main:app --port 8000 &
python -m streamlit run frontend/app.py
```

SQLite is created automatically inside the project directory. **Do not click “Refresh weather data” for demo farms**; that mixes synthetic data with real data.

## Development

```powershell
python -m pip install -r requirements/dev.txt
python -m ruff check .
python scripts/check_repo.py
python -m pytest -q
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) for contribution rules. See [TEAM_PLAN.md](docs/TEAM_PLAN.md) for work allocation and [GITHUB_SETUP.md](docs/GITHUB_SETUP.md) for repository launch instructions.

## Docker

Docker support is not tested yet (task P0-04):

```bash
docker compose up --build
docker compose exec api python -m scripts.seed_demo
```

The UI is available on port 8501 and the API on port 8000. Optionally create `.env` from `.env.example` to configure `DEVICE_API_KEY`.

## Project layout

```text
app/        FastAPI: routers (farms, analysis, sensors) and calculation services
pipeline/   weather.py · sentinel_gee.py · synthetic.py · climatology.py · run.py
ml/         train_classifier.py (leave-one-governorate-out)
frontend/   Streamlit RTL UI communicating with the API over HTTP only
data/       crop_catalog/*.yaml · regions.yaml (knowledge base)
scripts/    seed_demo.py · check_repo.py
tests/      pytest (pure calculations, API, and edge cases)
docs/       roadmap · data plan · team plan · backlog · GitHub setup · code notes
```

## Send a sensor reading

```powershell
$h = @{ "X-Device-Key" = "dev-device-key-change-me" }
$b = @{ device_id="kit-01"; farm_id=1; ts=(Get-Date).ToUniversalTime().ToString("o"); soil_moisture=0.24 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/sensors/ingest -Headers $h -ContentType "application/json" -Body $b
```

`soil_moisture` is volumetric water content (0–0.7 m³/m³) **after calibration**. Change `DEVICE_API_KEY` in `.env` before any deployment.

## Security and privacy

Farm boundaries and locations are sensitive data: **never commit real farmer data to the repository**. Farmer authentication is not implemented, so do not expose the server to the internet before phase 3.

## License

Not decided yet (see [GITHUB_SETUP.md](docs/GITHUB_SETUP.md)). Until then, all rights reserved.
