# AgriPilot

AgriPilot is an explainable, local-first agricultural decision-support prototype for Syrian crop planning. It combines transparent agronomic calculations, source-labelled data, and bounded machine-learning experiments. It is a capstone prototype, not a certified advisory service or a field-validated ML product.

## Scope and phases

**Phase 1 (core):** five governorates—Hama, Aleppo, Tartus, Hasakah, and As-Suwayda—and four field crops—wheat, barley, maize, and cotton. Features include farm and season management, rule-based crop suitability, dry/average/wet historical rainfall scenarios, indicative yield, growth-stage water/heat/frost risk, advisory FAO-56 irrigation, and seeding-rate inputs.

**Phase 2 (optional):** stored-data monitoring and the Tajikistan CAWa research demonstration. Sentinel refresh is available through the existing optional workflow, but live satellite retrieval is not certified by the local tests. CAWa data are from Uzbekistan and Tajikistan, not Syria.

Yield and irrigation advice are estimates, not prescriptions. Field yield and stress use agronomic or rule-based fallbacks where field-level ML evidence is unavailable. Administrative yield results are governorate aggregates. ERA5-Land moisture is a regional reanalysis product. NDVI/NDMI are satellite indicators; NDMI is not a direct soil-moisture measurement.

## Technology

- Python 3.11/3.12, FastAPI, SQLAlchemy, Alembic, SQLite by default.
- React 18 and Vite 6 frontend; Arabic/English with RTL/LTR layout.
- Local-first Data Hub, YAML crop/region configuration, optional ML and geospatial pipelines.
- PostgreSQL/PostGIS is an optional Docker Compose configuration.

## Windows setup

Use PowerShell from the repository root. Python 3.11 or 3.12 and Node.js 22 are supported.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements\dev.txt
$dbPath = Join-Path $env:TEMP "agripilot-local.db"
$env:DATABASE_URL = "sqlite:///$($dbPath.Replace('\','/'))"
python -m uvicorn app.main:app --reload --port 8000
```

The API starts Alembic migrations against `DATABASE_URL`; the example uses a temporary database, not the repository's local `agripilot.db`. Keep the environment variable in that PowerShell session. Open `http://127.0.0.1:8000/docs` for the API.

In a second PowerShell window, run the web client:

```powershell
Set-Location web
npm ci
npm run dev
```

Vite runs at `http://localhost:5173` and proxies API requests to `http://localhost:8000`. To build the frontend bundle, run `npm run build` in `web/`; the API serves `web/dist/` when present.

## Local data and configuration

Copy `.env.example` to `.env` only if you need local configuration, then enter secrets locally; never paste or commit `.env`. Settings include `DATABASE_URL`, `DEVICE_API_KEY`, `ADMIN_API_KEY`, `CORS_ORIGINS`, and `APP_ENV`.

Historical season plans need at least eight complete local weather years for the selected governorate. Required external source files, materialized Data Hub tables, local model binaries, and the CAWa archive are intentionally not included in the standard Git checkout. Data-dependent outputs may be unavailable in a clean checkout until the required, authorized data and artifacts are supplied locally. Do not treat demo records as scientific observations.

## Model status and Phase 2

Inspect model status at `GET /ml/models` and the administrative evaluation at `GET /ml/yield-report`. Model status distinguishes evaluation, artifact availability, loading and inference. Available experimental endpoints are documented through the FastAPI OpenAPI page at `http://127.0.0.1:8000/docs`.

The Phase 2 demonstration uses local CAWa data and an existing candidate artifact; it does not train a model:

```powershell
python -m notebooks.phase2_tajikistan.run_phase2_demo
```

The script writes figures, tables and a run summary under `notebooks/phase2_tajikistan/outputs/`. Keep these outputs distinct from Syrian farm evidence. The CAWa archive's redistribution terms must be confirmed before redistributing its original data.

## Checks

Run Python quality checks and tests from the repository root:

```powershell
python -m ruff check app ml data_hub scripts tests pipeline
python scripts/check_repo.py
python -m pytest -q
```

Build and validate the frontend from `web/`:

```powershell
npm ci
npm run build
```

The frontend package currently has no dedicated test script. Refer to the test command output from the current release rather than assuming an old test count.

## Docker

Docker Compose is optional. Its configuration is provided in `docker-compose.yml`; Docker build and runtime have not been certified by the local acceptance checks described for this release. Review the Compose configuration and configure a separate database before starting containers. The API applies Alembic migrations at startup, so do not point it at a production database without a separate migration plan.
